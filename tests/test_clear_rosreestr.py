"""Тесты скрипта очистки раздела «Ответы из Росреестра» (scripts/clear_rosreestr.py).

Скрипт запускается на тестовой базе и временных папках: проверяется показ
счётчиков без удаления (dry-run), удаление всех ответов вместе с отпечатками,
архивами и историей проверки почты, сохранение дел и их объектов
недвижимости (у объекта очищается только ссылка на ответ) и резервная копия
удаляемых записей. Режим ``--hashes-only`` проверяется отдельно: он чистит
только отпечатки и историю проверки почты, оставляя ответы и архивы.
"""
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.models.case import Case
from app.models.rosreestr import (
    Property,
    RosreestrResponse,
    RosreestrResponseHash,
)
from app.schemas.case import CaseCreate
from app.services import case_service, mail_settings, rosreestr_files

# Скрипт лежит в папке scripts, которая не пакет: грузим его по пути
SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "clear_rosreestr.py"
# Отпечаток ответа в тестовой базе
HASH = "a" * 64


def _load_script() -> ModuleType:
    """Загружает модуль скрипта по пути файла."""
    spec = importlib.util.spec_from_file_location("clear_rosreestr_script", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def script(
    session_maker: async_sessionmaker,
    db_engine: AsyncEngine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> ModuleType:
    """Скрипт, подключённый к тестовой базе и временной папке копий."""
    module = _load_script()
    monkeypatch.setattr(module, "async_session_maker", session_maker)
    monkeypatch.setattr(module, "engine", db_engine)
    # Схема тестовой базы уже создана из моделей: alembic ей не нужен
    monkeypatch.setattr(module, "upgrade_postgres_schema", lambda: None)
    monkeypatch.setattr(module, "BACKUP_DIR", tmp_path / "backups")
    return module


async def _seed(session_maker: async_sessionmaker) -> tuple[int, Path]:
    """Дело, ответ с отпечатком и архивом, объект недвижимости из ответа."""
    archive = rosreestr_files.save_archive(b"PK\x03\x04archive", "response.zip")
    async with session_maker() as db:
        case = await case_service.create_case(
            db,
            CaseCreate(
                case_number="01/2026",
                deceased_last_name="Иванов",
                deceased_first_name="Иван",
            ),
        )
        response = RosreestrResponse(
            message_id="mail-1",
            received_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
            file_name="response.zip",
            stored_path=str(archive),
            doc_type="extract",
        )
        db.add(response)
        await db.flush()
        db.add(RosreestrResponseHash(sha256=HASH, response_id=response.id))
        db.add(
            Property(
                case_id=case.id,
                source_response_id=response.id,
                cadastral_number="02:59:000000:1",
                source="auto_fio",
            )
        )
        await db.commit()
        return response.id, archive


def _write_mail_history() -> None:
    """Настройки почты и история проверки рядом: ссылки и отпечатки файлов."""
    mail_settings.SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    mail_settings.config_path().write_text('{"accounts": []}', encoding="utf-8")
    mail_settings.links_path().write_text(
        json.dumps({"links": ["https://rosreestr.ru/doc"]}), encoding="utf-8"
    )
    mail_settings.files_path().write_text(
        json.dumps({"files": [{"sha256": "b" * 64}]}), encoding="utf-8"
    )


async def test_clear_rosreestr_dry_run_keeps_everything(
    script: ModuleType,
    session_maker: async_sessionmaker,
    storage: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Без --delete скрипт показывает счётчики и ничего не трогает."""
    await _seed(session_maker)
    _write_mail_history()

    assert await script.clear(delete_rows=False, keep_files=False) == 0

    out = capsys.readouterr().out
    assert "Всего ответов в разделе: 1" in out
    assert "Отпечатков содержимого: 1" in out
    assert "Режим проверки" in out
    async with session_maker() as db:
        count = await db.scalar(select(func.count()).select_from(RosreestrResponse))
    assert count == 1
    assert list(storage.glob("*.zip"))
    assert mail_settings.links_path().is_file()
    assert mail_settings.files_path().is_file()
    assert not script.BACKUP_DIR.exists()


async def test_clear_rosreestr_delete_removes_answers_only(
    script: ModuleType,
    session_maker: async_sessionmaker,
    storage: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """--delete убирает ответы, отпечатки, архивы и историю проверки почты.

    Дело и созданный ответом объект недвижимости остаются: у объекта
    очищается только ссылка на ответ. Настройки почты не трогаются,
    удаляемые записи сохранены в резервной копии.
    """
    response_id, archive = await _seed(session_maker)
    _write_mail_history()

    assert await script.clear(delete_rows=True, keep_files=False) == 0

    out = capsys.readouterr().out
    assert "Удалено ответов: 1." in out
    assert "Удалено архивов с диска: 1." in out
    async with session_maker() as db:
        responses = await db.scalar(
            select(func.count()).select_from(RosreestrResponse)
        )
        hashes = await db.scalar(
            select(func.count()).select_from(RosreestrResponseHash)
        )
        cases = await db.scalar(select(func.count()).select_from(Case))
        prop = await db.scalar(select(Property))
    assert (responses, hashes, cases) == (0, 0, 1)
    assert prop is not None
    assert prop.cadastral_number == "02:59:000000:1"
    assert prop.source_response_id is None

    assert not archive.exists()
    assert not mail_settings.links_path().exists()
    assert not mail_settings.files_path().exists()
    assert mail_settings.config_path().is_file()

    backups = list(script.BACKUP_DIR.glob("rosreestr-all-*.json"))
    assert len(backups) == 1
    data = json.loads(backups[0].read_text(encoding="utf-8"))
    assert [row["file_name"] for row in data["responses"]] == ["response.zip"]
    assert data["hashes"] == [{"sha256": HASH, "response_id": response_id}]


async def test_clear_rosreestr_keep_files_leaves_archives(
    script: ModuleType,
    session_maker: async_sessionmaker,
    storage: Path,
) -> None:
    """С ключом --keep-files записи удаляются, а архивы остаются на диске."""
    _, archive = await _seed(session_maker)

    assert await script.clear(delete_rows=True, keep_files=True) == 0

    assert archive.is_file()
    async with session_maker() as db:
        count = await db.scalar(select(func.count()).select_from(RosreestrResponse))
    assert count == 0


async def test_clear_hashes_only_dry_run_keeps_uniqueness_list(
    script: ModuleType,
    session_maker: async_sessionmaker,
    storage: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Режим --hashes-only без --delete показывает счётчики и ничего не трогает."""
    await _seed(session_maker)
    _write_mail_history()

    assert await script.clear_hashes(delete_rows=False) == 0

    out = capsys.readouterr().out
    assert "Ответов в разделе (останутся): 1" in out
    assert "Отпечатков содержимого: 1" in out
    assert "История ссылок: 1" in out
    assert "История файлов: 1" in out
    assert "Режим проверки" in out
    async with session_maker() as db:
        hashes = await db.scalar(
            select(func.count()).select_from(RosreestrResponseHash)
        )
    assert hashes == 1
    assert mail_settings.links_path().is_file()
    assert mail_settings.files_path().is_file()
    assert not script.BACKUP_DIR.exists()


async def test_clear_hashes_only_removes_hashes_and_history_keeps_answers(
    script: ModuleType,
    session_maker: async_sessionmaker,
    storage: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """--hashes-only убирает отпечатки и историю почты; ответы и архивы остаются.

    Отпечатки сохраняются в резервной копии backups/rosreestr-hashes-*.json;
    настройки почты (mail.json) не трогаются.
    """
    response_id, archive = await _seed(session_maker)
    _write_mail_history()

    assert await script.clear_hashes(delete_rows=True) == 0

    out = capsys.readouterr().out
    assert "Удалено отпечатков: 1." in out
    async with session_maker() as db:
        responses = await db.scalar(
            select(func.count()).select_from(RosreestrResponse)
        )
        hashes = await db.scalar(
            select(func.count()).select_from(RosreestrResponseHash)
        )
        responses_ids = list(await db.scalars(select(RosreestrResponse.id)))
    assert (responses, hashes) == (1, 0)
    assert responses_ids == [response_id]
    assert archive.is_file()
    assert not mail_settings.links_path().exists()
    assert not mail_settings.files_path().exists()
    assert mail_settings.config_path().is_file()

    backups = list(script.BACKUP_DIR.glob("rosreestr-hashes-*.json"))
    assert len(backups) == 1
    data = json.loads(backups[0].read_text(encoding="utf-8"))
    assert [item["sha256"] for item in data["hashes"]] == [HASH]
    assert data["hashes"][0]["response_id"] == response_id


async def test_clear_hashes_only_reports_empty_list(
    script: ModuleType,
    session_maker: async_sessionmaker,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Когда отпечатков и истории уже нет, режим ничего не удаляет."""
    assert await script.clear_hashes(delete_rows=True) == 0

    out = capsys.readouterr().out
    assert "Список уникальности уже пуст" in out
    assert not script.BACKUP_DIR.exists()
