"""Настройки настольной сборки: пароль PostgreSQL и ``.env`` (desktop/launcher.py).

Проверяется то, из-за чего портал на чистой Windows не запускался: установщик
не смог создать кластер (не хватало библиотек Visual C++ для ``initdb``), в
``.env`` осталась заглушка ``CHANGE-ME``, а пароль роли ``portal`` при этом уже
лежал в ``credentials.txt``. Лаунчер берёт пароль оттуда сам, и файл настроек
становится рабочим без правки руками.

Заодно проверяется, что ``alembic.ini`` — чистый ASCII: alembic читает его в
кодировке локали (``encoding="locale"``), и русские комментарии валили старт с
``UnicodeDecodeError`` на компьютере с нерусской локалью.
"""
import configparser
import sys
from pathlib import Path

import pytest

DESKTOP_DIR = Path(__file__).resolve().parent.parent / "desktop"
if str(DESKTOP_DIR) not in sys.path:
    sys.path.insert(0, str(DESKTOP_DIR))

import launcher  # noqa: E402 — модуль сборки лежит вне пакета app

INI_PATH = Path(__file__).resolve().parent.parent / "alembic.ini"


@pytest.fixture
def pg_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Временная папка кластера вместо ``%LOCALAPPDATA%\\PortalPostgreSQL``."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("PORTAL_DATABASE_URL", raising=False)
    return tmp_path / launcher.POSTGRES_ROOT_NAME


@pytest.fixture
def env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Временный ``.env`` вместо файла рядом с программой или корнем проекта."""
    path = tmp_path / "app" / ".env"
    path.parent.mkdir()
    monkeypatch.setattr(launcher, "env_path", lambda: path)
    return path


def test_password_missing_without_credentials(pg_root: Path) -> None:
    """Кластера ещё нет — пароля нет, в строке подключения заглушка."""
    assert launcher.postgres_password_from_credentials() is None
    assert launcher.default_database_url() == launcher.DEFAULT_DATABASE_URL
    assert "CHANGE-ME" in launcher.default_database_url()


def test_password_from_installer_credentials(pg_root: Path) -> None:
    """Формат установщика: строки ``portal=…`` и ``postgres=…``."""
    pg_root.mkdir()
    (pg_root / "credentials.txt").write_text(
        "# Portal PostgreSQL\npostgres=Sup3rSecret\nportal=pG7xQ2ab\n",
        encoding="utf-8",
    )
    assert launcher.postgres_password_from_credentials() == "pG7xQ2ab"
    assert launcher.default_database_url() == (
        "postgresql+asyncpg://portal:pG7xQ2ab@127.0.0.1:5432/portal"
    )


def test_password_from_manual_credentials(pg_root: Path) -> None:
    """Ручная настройка по README: ``portal: …`` и пустая строка portal=."""
    pg_root.mkdir()
    (pg_root / "credentials.txt").write_text(
        "portal=\nportal: manualPass\n", encoding="utf-8"
    )
    assert launcher.postgres_password_from_credentials() == "manualPass"


def test_external_database_wins(pg_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """База на другом компьютере (PORTAL_DATABASE_URL) важнее credentials.txt."""
    pg_root.mkdir()
    (pg_root / "credentials.txt").write_text("portal=local\n", encoding="utf-8")
    remote = "postgresql+asyncpg://portal:x@10.0.0.5:5432/portal"
    monkeypatch.setenv("PORTAL_DATABASE_URL", remote)
    assert launcher.default_database_url() == remote


def test_new_env_gets_password(pg_root: Path, env_file: Path) -> None:
    """Первый запуск: ``.env`` создаётся сразу с паролем роли portal."""
    pg_root.mkdir()
    (pg_root / "credentials.txt").write_text("portal=fromInstall\n", encoding="utf-8")
    launcher.ensure_env_file()
    text = env_file.read_text(encoding="utf-8")
    assert "DATABASE_URL=postgresql+asyncpg://portal:fromInstall@" in text
    assert "CHANGE-ME" not in text


def test_stub_in_existing_env_is_replaced(pg_root: Path, env_file: Path) -> None:
    """``.env`` от неудачной установки правится: заглушка и ключ заменяются."""
    pg_root.mkdir()
    (pg_root / "credentials.txt").write_text("portal=fromInstall\n", encoding="utf-8")
    env_file.write_text(
        "SECRET_KEY=replace-me-with-a-long-random-string\n"
        "DATABASE_URL=postgresql+asyncpg://portal:CHANGE-ME@127.0.0.1:5432/portal\n"
        "PORTAL_PORT=8000\n",
        encoding="utf-8",
    )
    launcher.ensure_env_file()
    text = env_file.read_text(encoding="utf-8")
    assert "DATABASE_URL=postgresql+asyncpg://portal:fromInstall@" in text
    assert "replace-me-with-a-long-random-string" not in text
    assert "PORTAL_PORT=8000" in text


def test_stub_stays_without_credentials(pg_root: Path, env_file: Path) -> None:
    """Пароля нет и в credentials.txt — файл не портится, заглушка остаётся."""
    env_file.write_text(
        "SECRET_KEY=abc\n"
        "DATABASE_URL=postgresql+asyncpg://portal:CHANGE-ME@127.0.0.1:5432/portal\n",
        encoding="utf-8",
    )
    launcher.ensure_env_file()
    assert "CHANGE-ME" in env_file.read_text(encoding="utf-8")


def test_alembic_ini_is_ascii() -> None:
    """``alembic.ini`` читается в любой кодировке локали, включая cp1252."""
    data = INI_PATH.read_bytes()
    assert all(byte < 128 for byte in data), "в alembic.ini есть не-ASCII символы"
    for encoding in ("cp1252", "cp1251", "ascii", "utf-8"):
        parser = configparser.ConfigParser()
        parser.read(INI_PATH, encoding=encoding)
        assert parser.get("alembic", "script_location") == "alembic"
