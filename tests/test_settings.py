"""Тесты раздела «Настройки»: наследственные дела — путь к базе и копия файла.

Каждый тест работает на своей базе (tests/conftest.py), а файлы наследственных
дел складываются во временную папку теста (фикстура export_dir): рабочая
папка портала (config/inheritance_cases) при прогоне не затрагивается.
Окно выбора папки Windows в тестах не открывается: `folder_dialog.pick_folder`
подменяется — оно показало бы диалог на машине, где идёт прогон.
"""
import base64
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.core import folder_dialog
from app.modules.inheritance_export import reader as inheritance_reader
from app.modules.inheritance_export import service as inheritance_export

SETTINGS_URL = "/settings/inheritance-cases"
EXPORT_URL = f"{SETTINGS_URL}/export"
DELETE_URL = f"{EXPORT_URL}/delete"
SOURCE_URL = f"{SETTINGS_URL}/source"
COPY_URL = f"{SOURCE_URL}/copy"
FORGET_URL = f"{SOURCE_URL}/delete"
PICK_URL = f"{SETTINGS_URL}/directory/pick"
CLEAR_DIRECTORY_URL = f"{SETTINGS_URL}/directory/delete"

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


async def test_inheritance_cases_panel_has_directory_section(
    client: AsyncClient, export_dir: Path
) -> None:
    """Раздел показывает «Директорий по умолчанию» вместо блока «Данные для экспорта»."""
    response = await client.get(SETTINGS_URL)
    assert response.status_code == 200
    html = response.text
    # Пункт меню подсвечен, панель раздела открыта
    assert "menu__item is-active" in html
    assert "Директорий по умолчанию" in html
    assert "Выбор папки" in html
    assert 'id="inheritance_default_directory"' in html
    # Путь выбирается окном Windows и приходит целиком — поле только для чтения
    assert "readonly" in html
    assert "Выбрать папку" in html
    # Папки ещё нет — раздел сообщает об этом
    assert "Папка не выбрана" in html
    # Блока загрузки файла через браузер больше нет
    assert 'id="inheritance_export"' not in html
    assert 'enctype="multipart/form-data"' not in html
    assert 'type="file"' not in html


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

    response = await client.post(DELETE_URL)
    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?deleted=1"
    assert not copy_path.exists()
    assert not (export_dir / inheritance_export.META_FILE_NAME).exists()

    response = await client.get(f"{SETTINGS_URL}?deleted=1")
    assert response.status_code == 200
    html = response.text
    assert "Файл данных для экспорта удалён" in html
    assert "Источник данных не задан" in html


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
    assert "Источник данных" in html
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


async def test_inheritance_cases_saves_picked_directory(
    client: AsyncClient,
    export_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Кнопка «Выбрать папку» сохраняет полный путь из окна Windows."""
    chosen = tmp_path / "Наследственные дела"
    chosen.mkdir()
    monkeypatch.setattr(folder_dialog, "pick_folder", lambda **kwargs: str(chosen))

    response = await client.post(PICK_URL)

    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?directory_saved=1"
    assert inheritance_export.get_default_directory() == str(chosen)

    page = await client.get(f"{SETTINGS_URL}?directory_saved=1")
    assert page.status_code == 200
    html = page.text
    assert "Папка по умолчанию сохранена" in html
    assert "Папка выбрана" in html
    # Полный путь стоит в поле «Выбор папки»
    assert f'value="{chosen}"' in html


async def test_inheritance_cases_directory_starts_where_saved(
    client: AsyncClient,
    export_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Окно выбора открывается в сохранённой папке: она приходит в pick_folder."""
    chosen = tmp_path / "Наследственные дела"
    chosen.mkdir()
    inheritance_export.remember_default_directory(chosen)
    seen: dict[str, object] = {}

    def pick(**kwargs: object) -> str | None:
        seen.update(kwargs)
        return None

    monkeypatch.setattr(folder_dialog, "pick_folder", pick)

    response = await client.post(PICK_URL)

    assert response.status_code == 303, response.text
    assert seen["start_dir"] == str(chosen)


async def test_inheritance_cases_directory_cancel_keeps_setting(
    client: AsyncClient,
    export_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Отмена в окне Windows не меняет настройку: раздел говорит об этом."""
    chosen = tmp_path / "Наследственные дела"
    chosen.mkdir()
    inheritance_export.remember_default_directory(chosen)
    monkeypatch.setattr(folder_dialog, "pick_folder", lambda **kwargs: None)

    response = await client.post(PICK_URL)

    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?directory_cancelled=1"
    assert inheritance_export.get_default_directory() == str(chosen)

    page = await client.get(f"{SETTINGS_URL}?directory_cancelled=1")
    assert "Выбор папки отменён" in page.text


async def test_inheritance_cases_directory_failure_is_reported(
    client: AsyncClient,
    export_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Если окно не открылось, раздел объясняет причину, а не падает."""

    def fail(**kwargs: object) -> str | None:
        raise folder_dialog.FolderDialogError("PowerShell не найден")

    monkeypatch.setattr(folder_dialog, "pick_folder", fail)

    response = await client.post(PICK_URL)

    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?directory_failed=1"
    assert inheritance_export.get_default_directory() is None

    page = await client.get(f"{SETTINGS_URL}?directory_failed=1")
    assert "Не удалось открыть окно выбора папки" in page.text


async def test_inheritance_cases_clears_directory(
    client: AsyncClient, export_dir: Path, tmp_path: Path
) -> None:
    """«Очистить поле» убирает папку по умолчанию, путь к базе остаётся."""
    chosen = tmp_path / "Наследственные дела"
    chosen.mkdir()
    inheritance_export.remember_default_directory(chosen)

    response = await client.post(CLEAR_DIRECTORY_URL)

    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?directory_deleted=1"
    assert inheritance_export.get_default_directory() is None

    page = await client.get(f"{SETTINGS_URL}?directory_deleted=1")
    assert "Папка по умолчанию не задана" in page.text
    assert "Папка не выбрана" in page.text


def test_folder_dialog_decodes_windows_path() -> None:
    """Путь из дочернего процесса читается из base64 как UTF-8."""
    path = "C:\\Notary\\Наследственные дела"
    encoded = base64.b64encode(path.encode("utf-8")).decode("ascii")

    assert folder_dialog.decode_result(encoded + "\r\n") == path
    # Пустой вывод — нажали «Отмена» или закрыли окно крестиком
    assert folder_dialog.decode_result("  \r\n") is None


def test_folder_dialog_unavailable_outside_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Вне Windows окно выбора не открывается: функция объясняет причину."""
    monkeypatch.setattr(folder_dialog.sys, "platform", "linux")

    with pytest.raises(folder_dialog.FolderDialogError):
        folder_dialog.pick_folder()


async def test_inheritance_cases_requires_login(anon_client: AsyncClient) -> None:
    """Без сессии портала раздел и его действия ведут на форму входа."""
    for method, url in (
        ("GET", SETTINGS_URL),
        ("POST", EXPORT_URL),
        ("POST", SOURCE_URL),
        ("POST", COPY_URL),
        ("POST", FORGET_URL),
        ("POST", PICK_URL),
        ("POST", CLEAR_DIRECTORY_URL),
    ):
        response = await anon_client.request(method, url)
        assert response.status_code == 303, (method, url, response.text)
        assert response.headers["location"] == "/auth/login", (method, url)
