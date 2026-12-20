"""Тесты раздела «Настройки»: наследственные дела и связь с Google Календарём.

Каждый тест работает на своей базе (tests/conftest.py), а файлы наследственных
дел складываются во временную папку теста (фикстура export_dir): рабочая
папка портала (config/inheritance_cases) при прогоне не затрагивается.
Окно выбора папки и файла Windows в тестах не открывается:
`folder_dialog.pick_folder` и `folder_dialog.pick_file` подменяются — они
показали бы диалог на машине, где идёт прогон.
Секреты Google Календаря тоже пишутся во временную папку теста
(``isolate_google_config``): рабочая папка config/google_calendar не нужна.
"""
import base64
import json
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.core import folder_dialog
from app.modules.google_calendar import service as google_calendar
from app.modules.inheritance_export import reader as inheritance_reader
from app.modules.inheritance_export import service as inheritance_export

SETTINGS_URL = "/settings/inheritance-cases"
EXPORT_URL = f"{SETTINGS_URL}/export"
DELETE_URL = f"{EXPORT_URL}/delete"
SOURCE_URL = f"{SETTINGS_URL}/source"
SOURCE_PICK_URL = f"{SOURCE_URL}/pick"
COPY_URL = f"{SOURCE_URL}/copy"
FORGET_URL = f"{SOURCE_URL}/delete"
PICK_URL = f"{SETTINGS_URL}/directory/pick"
CLEAR_DIRECTORY_URL = f"{SETTINGS_URL}/directory/delete"
GOOGLE_URL = "/settings/google-calendar"
GOOGLE_CREDENTIALS_URL = f"{GOOGLE_URL}/credentials"
GOOGLE_PICK_URL = f"{GOOGLE_CREDENTIALS_URL}/pick"
GOOGLE_CLEAR_URL = f"{GOOGLE_CREDENTIALS_URL}/delete"

# Минимальный ключ OAuth-клиента Desktop: то, что проверяет save_credentials
CLIENT_SECRET = {
    "installed": {
        "client_id": "1234567890.apps.googleusercontent.com",
        "client_secret": "GOCSPX-secret",
    }
}

# Начало файла базы Access 97–2003: служебные байты и сигнатура Standard Jet DB
MDB_HEADER = b"\x00\x01\x00\x00Standard Jet DB\x00" + b"\x00" * 64


def make_database(tmp_path: Path, name: str = "Inheritance2024.mdb") -> Path:
    """Файл базы Access для проверки пути: сигнатура есть, таблиц нет.

    Разбор таблицы в тестах маршрутов подменяется: настоящей базы в наборе нет.
    """
    path = tmp_path / name
    path.write_bytes(MDB_HEADER)
    return path


def make_client_secret(tmp_path: Path, name: str = "client_secret_123.json") -> Path:
    """Файл ключа OAuth-клиента, как его скачивает Google Cloud Console."""
    path = tmp_path / name
    path.write_text(json.dumps(CLIENT_SECRET), encoding="utf-8")
    return path


def isolate_google_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Секреты Google Календаря пишутся во временную папку теста, не в config."""
    folder = tmp_path / "google_calendar"
    monkeypatch.setattr(google_calendar, "CONFIG_DIR", folder)
    monkeypatch.setattr(google_calendar, "CREDENTIALS_PATH", folder / "credentials.json")
    monkeypatch.setattr(google_calendar, "TOKEN_PATH", folder / "token.json")
    monkeypatch.setattr(google_calendar, "ACCOUNT_PATH", folder / "account.txt")
    return folder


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
    assert "Путь к файлу не задан" in html

    response = await client.post(DELETE_URL)
    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?deleted=1"
    assert not copy_path.exists()
    assert not (export_dir / inheritance_export.META_FILE_NAME).exists()

    response = await client.get(f"{SETTINGS_URL}?deleted=1")
    assert response.status_code == 200
    html = response.text
    assert "Файл данных для экспорта удалён" in html
    assert "Путь к файлу не задан" in html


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
    assert "Путь к файлу не задан" in html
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
    assert "Полный путь к файлу базы АРМ Экспресс (файл Inheritance2024.mdb)" in html
    assert "Проверить и сохранить" in html
    assert "Выбрать файл" in html
    # Кнопка выбора файла стоит первой, проверка и сохранение — второй
    assert html.index("Выбрать файл") < html.index("Проверить и сохранить")
    # Оформление кнопок — как в блоке «Директорий по умолчанию»:
    # «Выбрать файл» — основная (primary), «Проверить и сохранить» — вторичная (ghost)
    assert (
        f'<button class="btn btn--primary" type="submit" formaction="{SOURCE_PICK_URL}">'
        "Выбрать файл</button>"
    ) in html
    assert '<button class="btn btn--ghost" type="submit">Проверить и сохранить</button>' in html
    # Первый блок и кнопки копии/забытья из раздела убраны
    assert "Данные дел для импорта в реестр портала" not in html
    assert "Источник данных" not in html
    assert "Обновить копию из файла" not in html
    assert "Забыть файл" not in html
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


async def test_inheritance_cases_picks_source_file(
    client: AsyncClient,
    export_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Кнопка «Выбрать файл» сохраняет полный путь из окна Windows."""
    database = make_database(tmp_path)
    monkeypatch.setattr(inheritance_reader, "probe_cases", lambda path: 23184)
    seen: dict[str, object] = {}

    def pick(**kwargs: object) -> str | None:
        seen.update(kwargs)
        return str(database)

    monkeypatch.setattr(folder_dialog, "pick_file", pick)

    response = await client.post(SOURCE_PICK_URL)

    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?source_saved=1"
    assert inheritance_export.get_source_path() == str(database)
    # Пока путь не был задан, окно открывается без стартовой папки
    assert seen["start_dir"] is None
    assert "*.mdb" in str(seen["file_filter"])

    page = await client.get(f"{SETTINGS_URL}?source_saved=1")
    assert "Путь к файлу базы сохранён и проверен" in page.text

    # Когда путь уже сохранён, окно открывается в папке файла базы
    seen.clear()
    response = await client.post(SOURCE_PICK_URL)
    assert response.status_code == 303, response.text
    assert seen["start_dir"] == str(tmp_path)


async def test_inheritance_cases_pick_source_cancel_keeps_path(
    client: AsyncClient,
    export_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Отмена в окне выбора файла не меняет путь: раздел говорит об этом."""
    database = make_database(tmp_path)
    monkeypatch.setattr(inheritance_reader, "probe_cases", lambda path: 3)
    await client.post(SOURCE_URL, data={"source_path": str(database)})
    monkeypatch.setattr(folder_dialog, "pick_file", lambda **kwargs: None)

    response = await client.post(SOURCE_PICK_URL)

    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?source_cancelled=1"
    assert inheritance_export.get_source_path() == str(database)

    page = await client.get(f"{SETTINGS_URL}?source_cancelled=1")
    assert "Выбор файла отменён" in page.text


async def test_inheritance_cases_pick_source_failure_is_reported(
    client: AsyncClient,
    export_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Если окно выбора файла не открылось, раздел объясняет причину."""

    def fail(**kwargs: object) -> str | None:
        raise folder_dialog.FolderDialogError("PowerShell не найден")

    monkeypatch.setattr(folder_dialog, "pick_file", fail)

    response = await client.post(SOURCE_PICK_URL)

    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?source_failed=1"
    assert inheritance_export.get_source_path() is None

    page = await client.get(f"{SETTINGS_URL}?source_failed=1")
    assert "Не удалось открыть окно выбора файла" in page.text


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


def test_folder_dialog_opens_modern_window() -> None:
    """Окно выбора папки — то же современное окно проводника, что у файла."""
    assert "IFileOpenDialog" in folder_dialog._SCRIPT
    assert "FOS_PICKFOLDERS" in folder_dialog._SCRIPT
    # Старое дерево каталогов WinForms больше не используется
    assert "FolderBrowserDialog" not in folder_dialog._SCRIPT
    # Окно выбора файла остаётся на OpenFileDialog того же типа
    assert "OpenFileDialog" in folder_dialog._FILE_SCRIPT


def test_folder_dialog_has_foreground_owner() -> None:
    """Оба окна открываются с владельцем — окном переднего плана (браузером).

    Без владельца фоновый процесс сервера Windows показывает диалог под
    активным окном: окно выбора файла уходило под окно браузера, а окно
    выбора папки (у него владелец — ``Show(GetForegroundWindow())``) было
    видно.
    """
    assert "GetForegroundWindow" in folder_dialog._SCRIPT
    assert "Show(GetForegroundWindow())" in folder_dialog._SCRIPT
    assert "GetForegroundWindow" in folder_dialog._FILE_SCRIPT
    # Владелец окна выбора файла — тот же hwnd переднего плана
    assert "ShowDialog($owner)" in folder_dialog._FILE_SCRIPT
    # Без переднего окна окно открывается как раньше, без владельца
    assert "ShowDialog()" in folder_dialog._FILE_SCRIPT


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
        ("POST", SOURCE_PICK_URL),
        ("POST", COPY_URL),
        ("POST", FORGET_URL),
        ("POST", PICK_URL),
        ("POST", CLEAR_DIRECTORY_URL),
    ):
        response = await anon_client.request(method, url)
        assert response.status_code == 303, (method, url, response.text)
        assert response.headers["location"] == "/auth/login", (method, url)


async def test_google_calendar_panel_has_pick_file_button(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """В разделе Google Календаря — поле пути и кнопка «Выбрать файл»."""
    isolate_google_config(monkeypatch, tmp_path)

    response = await client.get(GOOGLE_URL)

    assert response.status_code == 200
    html = response.text
    assert "Файл client_secret_*.json" in html
    assert 'id="google_credentials_path"' in html
    assert 'name="credentials_path"' in html
    assert "Выбрать файл" in html
    assert "Загрузить ключ" in html
    # Кнопка выбора файла стоит первой, загрузка по пути — второй
    assert html.index("Выбрать файл") < html.index("Загрузить ключ")
    # Оформление — как в разделе «Наследственные дела»:
    # «Выбрать файл» — основная (primary), «Загрузить ключ» — вторичная (ghost)
    assert (
        f'<button class="btn btn--primary" type="submit" formaction="{GOOGLE_PICK_URL}">'
        "Выбрать файл</button>"
    ) in html
    assert (
        '<button class="btn btn--ghost" type="submit">Загрузить ключ</button>' in html
    )
    # Встроенной кнопки браузера и загрузки файла через браузер больше нет
    assert 'type="file"' not in html
    assert 'enctype="multipart/form-data"' not in html
    assert 'name="credentials"' not in html
    # Ключа ещё нет — раздел сообщает об этом
    assert "Файл не загружен" in html


async def test_google_calendar_picks_credentials_file(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Кнопка «Выбрать файл» берёт путь из окна Windows и сохраняет ключ."""
    folder = isolate_google_config(monkeypatch, tmp_path)
    secret = make_client_secret(tmp_path)
    seen: dict[str, object] = {}

    def pick(**kwargs: object) -> str | None:
        seen.update(kwargs)
        return str(secret)

    monkeypatch.setattr(folder_dialog, "pick_file", pick)

    response = await client.post(GOOGLE_PICK_URL)

    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{GOOGLE_URL}?uploaded=1"
    assert (folder / "credentials.json").read_bytes() == secret.read_bytes()
    assert "*.json" in str(seen["file_filter"])

    page = await client.get(f"{GOOGLE_URL}?uploaded=1")
    assert page.status_code == 200
    html = page.text
    assert "Ключ OAuth-клиента сохранён" in html
    assert "Файл загружен" in html


async def test_google_calendar_pick_window_starts_in_field_folder(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Путь в поле задаёт стартовую папку окна выбора ключа."""
    isolate_google_config(monkeypatch, tmp_path)
    secret = make_client_secret(tmp_path)
    seen: dict[str, object] = {}

    def pick(**kwargs: object) -> str | None:
        seen.update(kwargs)
        return str(secret)

    monkeypatch.setattr(folder_dialog, "pick_file", pick)

    response = await client.post(
        GOOGLE_PICK_URL, data={"credentials_path": str(secret)}
    )

    assert response.status_code == 303, response.text
    assert seen["start_dir"] == str(tmp_path)


async def test_google_calendar_pick_cancel_keeps_key(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Отмена в окне выбора не меняет сохранённый ключ: раздел говорит об этом."""
    folder = isolate_google_config(monkeypatch, tmp_path)
    secret = make_client_secret(tmp_path)
    await client.post(GOOGLE_CREDENTIALS_URL, data={"credentials_path": str(secret)})
    saved = (folder / "credentials.json").read_bytes()
    monkeypatch.setattr(folder_dialog, "pick_file", lambda **kwargs: None)

    response = await client.post(GOOGLE_PICK_URL)

    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{GOOGLE_URL}?cancelled=1"
    assert (folder / "credentials.json").read_bytes() == saved

    page = await client.get(f"{GOOGLE_URL}?cancelled=1")
    assert "Выбор файла отменён" in page.text


async def test_google_calendar_pick_failure_is_reported(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Если окно выбора ключа не открылось, раздел объясняет причину."""
    folder = isolate_google_config(monkeypatch, tmp_path)

    def fail(**kwargs: object) -> str | None:
        raise folder_dialog.FolderDialogError("PowerShell не найден")

    monkeypatch.setattr(folder_dialog, "pick_file", fail)

    response = await client.post(GOOGLE_PICK_URL)

    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{GOOGLE_URL}?failed=1"
    assert not (folder / "credentials.json").exists()

    page = await client.get(f"{GOOGLE_URL}?failed=1")
    assert "Не удалось открыть окно выбора файла" in page.text


async def test_google_calendar_saves_credentials_by_path(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Кнопка «Загрузить ключ» сохраняет ключ по пути из поля формы."""
    folder = isolate_google_config(monkeypatch, tmp_path)
    secret = make_client_secret(tmp_path)

    response = await client.post(
        GOOGLE_CREDENTIALS_URL, data={"credentials_path": str(secret)}
    )

    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{GOOGLE_URL}?uploaded=1"
    assert (folder / "credentials.json").read_bytes() == secret.read_bytes()


async def test_google_calendar_rejects_bad_credentials_path(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Пустое поле, папка, несуществующий файл и не JSON ключ не сохраняются."""
    folder = isolate_google_config(monkeypatch, tmp_path)

    response = await client.post(GOOGLE_CREDENTIALS_URL, data={"credentials_path": ""})
    assert response.status_code == 400, response.text
    assert "Укажите полный путь к файлу ключа OAuth-клиента" in response.text

    response = await client.post(
        GOOGLE_CREDENTIALS_URL, data={"credentials_path": str(tmp_path)}
    )
    assert response.status_code == 400, response.text
    assert "По пути указана папка, а не файл" in response.text

    missing = tmp_path / "client_secret_net.json"
    response = await client.post(
        GOOGLE_CREDENTIALS_URL, data={"credentials_path": str(missing)}
    )
    assert response.status_code == 400, response.text
    assert "Файл не найден" in response.text

    bad = tmp_path / "client_secret_bad.json"
    bad.write_text("не json", encoding="utf-8")
    response = await client.post(
        GOOGLE_CREDENTIALS_URL, data={"credentials_path": str(bad)}
    )
    assert response.status_code == 400, response.text
    assert "Файл не похож на JSON-ключ OAuth-клиента" in response.text
    assert not (folder / "credentials.json").exists()


async def test_google_calendar_credentials_require_login(
    anon_client: AsyncClient,
) -> None:
    """Без сессии портала ключ и окно выбора ведут на форму входа."""
    for method, url in (
        ("GET", GOOGLE_URL),
        ("POST", GOOGLE_CREDENTIALS_URL),
        ("POST", GOOGLE_PICK_URL),
        ("POST", GOOGLE_CLEAR_URL),
    ):
        response = await anon_client.request(method, url)
        assert response.status_code == 303, (method, url, response.text)
        assert response.headers["location"] == "/auth/login", (method, url)
