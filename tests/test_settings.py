"""Тесты раздела «Настройки»: наследственные дела — путь к базе и копия файла.

Каждый тест работает на своей базе (tests/conftest.py), а файлы наследственных
дел складываются во временную папку теста (фикстура export_dir): рабочая
папка портала (config/inheritance_cases) при прогоне не затрагивается.
"""
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.modules.inheritance_export import reader as inheritance_reader
from app.modules.inheritance_export import service as inheritance_export

SETTINGS_URL = "/settings/inheritance-cases"
EXPORT_URL = f"{SETTINGS_URL}/export"
DELETE_URL = f"{EXPORT_URL}/delete"
SOURCE_URL = f"{SETTINGS_URL}/source"
COPY_URL = f"{SOURCE_URL}/copy"
FORGET_URL = f"{SOURCE_URL}/delete"

# Начало файла базы Access 97–2003: служебные байты и сигнатура Standard Jet DB
MDB_HEADER = b"\x00\x01\x00\x00Standard Jet DB\x00" + b"\x00" * 64


def make_database(tmp_path: Path, name: str = "Inheritance2024.mdb") -> Path:
    """Файл базы Access для проверки пути: сигнатура есть, таблиц нет.

    Разбор таблицы в тестах маршрутов подменяется: настоящей базы в наборе нет.
    """
    path = tmp_path / name
    path.write_bytes(MDB_HEADER)
    return path


async def test_settings_menu_has_inheritance_cases(client: AsyncClient) -> None:
    """В меню настроек есть пункт «Наследственные дела» со своим адресом."""
    response = await client.get("/settings/google-calendar")
    assert response.status_code == 200
    html = response.text
    assert "/settings/inheritance-cases" in html
    assert "Наследственные дела" in html


async def test_inheritance_cases_panel_has_export_field(
    client: AsyncClient, export_dir: Path
) -> None:
    """Раздел показывает поле «Данные для экспорта» с выбором файла .mdb."""
    response = await client.get(SETTINGS_URL)
    assert response.status_code == 200
    html = response.text
    # Пункт меню подсвечен, панель раздела открыта
    assert "menu__item is-active" in html
    assert "Данные для экспорта" in html
    assert 'id="inheritance_export"' in html
    assert 'accept=".mdb' in html
    # Форма может отправить файл: без enctype файл не дойдёт до сервера
    assert 'enctype="multipart/form-data"' in html
    # Файла ещё нет — раздел сообщает об этом
    assert "Файл не загружен" in html
    assert "Данные для экспорта не загружены" in html


async def test_inheritance_cases_upload_and_delete(
    client: AsyncClient, export_dir: Path
) -> None:
    """Выбранный файл .mdb сохраняется, а затем удаляется вместе со сведениями."""
    response = await client.post(
        EXPORT_URL,
        files={"export": ("nasledstvo.mdb", MDB_HEADER, "application/msaccess")},
    )
    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?uploaded=1"

    # Копия получила фиксированное имя: разбор не зависит от имени файла
    copy_path = export_dir / inheritance_export.EXPORT_FILE_NAME
    assert copy_path.read_bytes() == MDB_HEADER

    response = await client.get(f"{SETTINGS_URL}?uploaded=1")
    assert response.status_code == 200
    html = response.text
    assert "Файл данных для экспорта сохранён" in html
    assert "nasledstvo.mdb" in html
    assert "Файл загружен" in html
    assert "Удалить файл" in html

    response = await client.post(DELETE_URL)
    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?deleted=1"
    assert not copy_path.exists()
    assert not (export_dir / inheritance_export.META_FILE_NAME).exists()

    response = await client.get(f"{SETTINGS_URL}?deleted=1")
    assert response.status_code == 200
    html = response.text
    assert "Файл данных для экспорта удалён" in html
    assert "Данные для экспорта не загружены" in html


async def test_inheritance_cases_rejects_not_mdb(
    client: AsyncClient, export_dir: Path
) -> None:
    """Файл другого формата не сохраняется: раздел объясняет причину отказа."""
    response = await client.post(
        EXPORT_URL,
        files={"export": ("spisok.txt", b"not an access database", "text/plain")},
    )
    assert response.status_code == 400, response.text
    html = response.text
    assert "Выберите файл базы данных Access с расширением .mdb" in html
    assert "Данные для экспорта" in html
    assert not export_dir.exists()


async def test_inheritance_cases_rejects_fake_mdb(
    client: AsyncClient, export_dir: Path
) -> None:
    """Файл с расширением .mdb, но без сигнатуры Access, не принимается."""
    response = await client.post(
        EXPORT_URL,
        files={"export": ("nasledstvo.mdb", b"plain text", "application/msaccess")},
    )
    assert response.status_code == 400, response.text
    assert "Файл не похож на базу данных Access" in response.text
    assert not export_dir.exists()


async def test_inheritance_cases_panel_has_source_field(
    client: AsyncClient, export_dir: Path
) -> None:
    """Раздел показывает поле полного пути к файлу базы на компьютере портала."""
    response = await client.get(SETTINGS_URL)

    assert response.status_code == 200
    html = response.text
    assert "Файл на компьютере портала" in html
    assert 'id="inheritance_source_path"' in html
    assert 'name="source_path"' in html
    assert "Проверить и сохранить" in html
    # Пока путь не задан, импорт берёт резервную копию — раздел говорит об этом
    assert "Путь к файлу не задан" in html


async def test_inheritance_cases_saves_source_path(
    client: AsyncClient,
    export_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Проверенный путь сохраняется в настройках и виден на странице раздела."""
    database = make_database(tmp_path)
    monkeypatch.setattr(inheritance_reader, "probe_cases", lambda path: 23184)

    response = await client.post(SOURCE_URL, data={"source_path": str(database)})

    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?source_saved=1"
    assert inheritance_export.get_source_path() == str(database)

    page = await client.get(f"{SETTINGS_URL}?source_saved=1")
    assert page.status_code == 200
    html = page.text
    assert "Путь к файлу базы сохранён и проверен" in html
    assert str(database) in html
    assert "23184" in html
    # Файл доступен — импорт читает его, а не копию
    assert "Файл доступен" in html


async def test_inheritance_cases_rejects_missing_source(
    client: AsyncClient, export_dir: Path, tmp_path: Path
) -> None:
    """Несуществующий файл не сохраняется: раздел объясняет причину отказа."""
    response = await client.post(
        SOURCE_URL, data={"source_path": str(tmp_path / "net-takogo.mdb")}
    )

    assert response.status_code == 400, response.text
    assert "Файл не найден" in response.text
    assert inheritance_export.get_source_path() is None


async def test_inheritance_cases_rejects_source_without_table(
    client: AsyncClient,
    export_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """База без таблицы Inheritance не сохраняется: путь не проходит проверку."""

    def fail_probe(path: Path) -> int:
        raise inheritance_reader.MdbReadError(
            "В таблице «Inheritance» нет колонок: Fio"
        )

    database = make_database(tmp_path)
    monkeypatch.setattr(inheritance_reader, "probe_cases", fail_probe)

    response = await client.post(SOURCE_URL, data={"source_path": str(database)})

    assert response.status_code == 400, response.text
    assert "нет колонок" in response.text
    assert inheritance_export.get_source_path() is None


async def test_inheritance_cases_copies_from_source(
    client: AsyncClient,
    export_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Кнопка «Обновить копию из файла» копирует базу без загрузки через браузер."""
    database = make_database(tmp_path)
    monkeypatch.setattr(inheritance_reader, "probe_cases", lambda path: 3)
    await client.post(SOURCE_URL, data={"source_path": str(database)})

    response = await client.post(COPY_URL)

    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?uploaded=1"
    copy_path = export_dir / inheritance_export.EXPORT_FILE_NAME
    assert copy_path.read_bytes() == MDB_HEADER

    page = await client.get(f"{SETTINGS_URL}?uploaded=1")
    assert "Файл данных для экспорта сохранён" in page.text
    assert "Inheritance2024.mdb" in page.text


async def test_inheritance_cases_forgets_source(
    client: AsyncClient,
    export_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """«Забыть файл» убирает путь к базе, оставляя резервную копию."""
    database = make_database(tmp_path)
    monkeypatch.setattr(inheritance_reader, "probe_cases", lambda path: 3)
    await client.post(SOURCE_URL, data={"source_path": str(database)})

    response = await client.post(FORGET_URL)

    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?source_deleted=1"
    assert inheritance_export.get_source_path() is None

    page = await client.get(f"{SETTINGS_URL}?source_deleted=1")
    assert "Путь к файлу забыт" in page.text
    assert "Путь к файлу не задан" in page.text


async def test_inheritance_cases_requires_login(anon_client: AsyncClient) -> None:
    """Без сессии портала раздел и его действия ведут на форму входа."""
    for method, url in (
        ("GET", SETTINGS_URL),
        ("POST", EXPORT_URL),
        ("POST", SOURCE_URL),
        ("POST", COPY_URL),
        ("POST", FORGET_URL),
    ):
        response = await anon_client.request(method, url)
        assert response.status_code == 303, (method, url, response.text)
        assert response.headers["location"] == "/auth/login", (method, url)
