"""Тесты настроек почты раздела «Ответы из Росреестра».

Проверяются файл настроек (``services/mail_settings.py``): ящики и общие
настройки обработки ответов (``MailProcessingSettings``, раздел ``settings``
файла), схемы форм (``MailAccountInput`` и ``MailProcessingInput``), страница
«Настройки → Ответы из Росреестра» и то, что галки блока «Обработка ответов»
действительно управляют обработкой:

* «Привязывать ответ к наследственному делу автоматически» — без неё импорт
  оставляет ответ несвязанным;
* «Скачивать файл ответа в папку наследственного дела» — без неё архив не
  копируется в папку дела, хотя привязка состоялась;
* «Проверять почту автоматически» и поле «минут» — их читает планировщик
  (``rosreestr_scheduler.start_scheduler``).

Файл настроек в тестах лежит во временной папке (tests/conftest.py,
фикстура mail_settings_dir), архивы — во временной папке ``storage``.
"""
import io
import json
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

from app.adapters import mail_receiver
from app.adapters.mail_receiver import MailAttachment
from app.adapters.rosreestr_fingerprint import describe_archive
from app.core.config import get_settings
from app.modules.settings.schemas import MailAccountInput, MailProcessingInput
from app.services import (
    mail_settings,
    rosreestr_response_service,
    rosreestr_scheduler,
)

SETTINGS_URL = "/settings/rosreestr-mail"

# Синтетическая справка о правах: ФИО строкой и один объект с долей
SPRAVKA_XML = """<?xml version="1.0" encoding="utf-8"?>
<extract_rights_individ_available_real_estate_objects>
  <details_request>
    <right_holder>Иванов Иван Иванович; дата рождения: 01.02.1980</right_holder>
  </details_request>
  <base_data>
    <room_records>
      <room_record>
        <object><common_data>
          <type><value>Помещение</value></type>
          <cad_number>02:59:000000:1</cad_number>
        </common_data></object>
        <right_record><right_data>
          <share_description>1/2</share_description>
        </right_data></right_record>
      </room_record>
    </room_records>
  </base_data>
</extract_rights_individ_available_real_estate_objects>
"""


@pytest.fixture
def env_settings(monkeypatch: pytest.MonkeyPatch) -> Any:
    """mail.env с заполненным ящиком: подменяет get_settings модуля настроек."""
    settings = get_settings().model_copy(
        update={
            "MAIL_HOST": "imap.yandex.ru",
            "MAIL_PORT": 993,
            "MAIL_USER": "rosreestr@example.ru",
            "MAIL_PASSWORD": "env-secret",
            "MAIL_FOLDER": "INBOX",
            "MAIL_POLL_INTERVAL_MINUTES": 30,
        }
    )
    monkeypatch.setattr(mail_settings, "get_settings", lambda: settings)
    return settings


@pytest.fixture
def no_env_settings(monkeypatch: pytest.MonkeyPatch) -> Any:
    """mail.env без почтовых настроек: действует только файл портала.

    Нужен тестам страницы: в рабочей папке нотариуса mail.env заполнен,
    и без подмены раздел показывал бы действующий ящик из окружения.
    """
    settings = get_settings().model_copy(
        update={
            "MAIL_HOST": "",
            "MAIL_PORT": 993,
            "MAIL_USER": "",
            "MAIL_PASSWORD": "",
            "MAIL_FOLDER": "INBOX",
            "MAIL_POLL_INTERVAL_MINUTES": 30,
        }
    )
    monkeypatch.setattr(mail_settings, "get_settings", lambda: settings)
    return settings


@pytest.fixture
def mail_check_ok(monkeypatch: pytest.MonkeyPatch) -> list[mail_receiver.Mailbox]:
    """Доступ к папке проверен: формам настроек реальный IMAP не нужен.

    Возвращает ящики, которые пришли на проверку: по ним тесты видят, с каким
    паролем и папкой портал собирался подключаться при сохранении.
    """
    checked: list[mail_receiver.Mailbox] = []

    def fake_check(box: mail_receiver.Mailbox) -> mail_receiver.MailFolderStatus:
        checked.append(box)
        return mail_receiver.MailFolderStatus(folder=box.folder, messages=3)

    monkeypatch.setattr(mail_receiver, "check_mailbox", fake_check)
    return checked


def _fail_check(monkeypatch: pytest.MonkeyPatch, message: str) -> None:
    """Проверка доступа не проходит: причина — как её вернул бы IMAP."""

    def unavailable(_box: mail_receiver.Mailbox) -> mail_receiver.MailFolderStatus:
        raise mail_receiver.MailError(message)

    monkeypatch.setattr(mail_receiver, "check_mailbox", unavailable)


def zip_bytes(files: dict[str, bytes]) -> bytes:
    """ZIP с указанными элементами — конверт выгрузки Росреестра."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


async def import_xml(
    db: AsyncSession,
    message_id: str = "mail-settings-message-1",
) -> tuple[Any, bool]:
    """Импортирует синтетический XML (в ZIP, как приходит из почты)."""
    attachment = MailAttachment(
        message_id=message_id,
        subject="Ответ Росреестра",
        sender="rosreestr@example.test",
        received_at=datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc),
        file_name="Справка о правах_2026-01-15_Иванов Иван Иванович.zip",
        data=zip_bytes({"report.xml": SPRAVKA_XML.encode("utf-8")}),
    )
    return await rosreestr_response_service.import_attachment(db, attachment)


async def create_case(client: AsyncClient, **overrides: Any) -> dict[str, Any]:
    """Создаёт дело через API и возвращает тело ответа."""
    payload = {
        "case_number": "12/2026",
        "deceased_last_name": "Иванов",
        "deceased_first_name": "Иван",
        "deceased_middle_name": "Иванович",
        "deceased_birth_date": "1980-02-01",
    }
    payload.update(overrides)
    response = await client.post("/api/v1/cases", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# ------------------------------------------------- Файл настроек ящиков ---


def test_first_account_becomes_active_and_is_stored(
    mail_settings_dir: Path,
) -> None:
    """Первый ящик сохраняется основным; файл настроек создаётся."""
    account_id = mail_settings.add_account(
        host="imap.example.ru",
        port="993",
        login="box@example.ru",
        password="secret",
    )
    account = mail_settings.get_account(account_id)
    assert account is not None
    assert account.is_active is True
    assert account.folder == mail_settings.INBOX_FOLDER
    assert mail_settings.config_path().is_file()


def test_custom_folder_and_active_switch(mail_settings_dir: Path) -> None:
    """Своя папка и порт сохраняются; основным можно сделать другой ящик."""
    first = mail_settings.add_account(
        host="imap.one",
        port=993,
        login="one@test",
        password="one",
    )
    second = mail_settings.add_account(
        host="imap.two",
        port="995",
        login="two@test",
        password="two",
        folder_kind=mail_settings.FOLDER_CUSTOM,
        folder="Rosreestr",
    )
    accounts = mail_settings.list_accounts()
    assert [item.login for item in accounts] == ["one@test", "two@test"]
    assert accounts[0].is_active and not accounts[1].is_active
    assert accounts[1].folder == "Rosreestr"
    assert accounts[1].port == 995
    # Список для страницы настроек приходит без паролей
    assert not hasattr(accounts[0], "password")

    assert mail_settings.set_active(second) is True
    active = mail_settings.active_account()
    assert active is not None and active.id == second
    assert mail_settings.set_active(first) is True
    assert mail_settings.active_account().id == first


def test_update_keeps_password(mail_settings_dir: Path) -> None:
    """Пустой пароль при правке оставляет сохранённый."""
    account_id = mail_settings.add_account(
        host="imap.example.ru",
        port=993,
        login="box@example.ru",
        password="secret",
    )
    assert mail_settings.update_account(
        account_id,
        host="imap.example.ru",
        port=993,
        login="box@example.ru",
        password="",
    )
    account = mail_settings.get_account(account_id)
    assert account is not None
    assert account.password == "secret"
    assert (
        mail_settings.update_account(
            "нет-такого", host="imap", port=1, login="box", password="p"
        )
        is False
    )


def test_processing_settings_defaults_and_legacy_flags(
    mail_settings_dir: Path, env_settings: Any
) -> None:
    """Общие настройки обработки: значения по умолчанию и чтение старого файла.

    Пока раздела ``settings`` в mail.json нет, галки берутся из основного
    ящика (старый файл), а автопроверка — из MAIL_POLL_INTERVAL_MINUTES.
    """
    # Файла ещё нет: обе галки включены, переименование выключено,
    # автопроверка идёт с интервалом из mail.env
    processing = mail_settings.processing_settings()
    assert processing.auto_link is True
    assert processing.auto_copy_to_case is True
    assert processing.rename_archive_members is False
    assert processing.auto_check is True
    assert processing.auto_check_minutes == mail_settings.DEFAULT_POLL_MINUTES

    # Старый файл: ящик с выключенной автопривязкой, раздела settings нет
    add = mail_settings.add_account(
        host="imap.example.ru", port=993, login="box@example.ru", password="s"
    )
    data = json.loads(mail_settings.config_path().read_text(encoding="utf-8"))
    data["accounts"][0].update({"auto_link": False, "auto_copy_to_case": True})
    mail_settings.config_path().write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8"
    )
    processing = mail_settings.processing_settings()
    assert processing.auto_link is False
    assert processing.auto_copy_to_case is False
    assert mail_settings.autolink_enabled() is False
    assert mail_settings.get_account(add) is not None

    # Сохранение общих настроек пишет раздел settings и сохраняет ящики
    saved = mail_settings.save_processing_settings(
        auto_link=True,
        auto_copy_to_case=False,
        rename_archive_members=True,
        auto_check=False,
        auto_check_minutes=15,
    )
    assert saved.auto_link is True
    assert saved.auto_copy_to_case is False
    assert saved.rename_archive_members is True
    assert saved.auto_check is False
    assert saved.auto_check_minutes == 15
    assert mail_settings.processing_settings() == saved
    data = json.loads(mail_settings.config_path().read_text(encoding="utf-8"))
    assert data["settings"]["auto_check_minutes"] == 15
    assert len(data["accounts"]) == 1

    # Правка ящика не затирает раздел settings
    assert mail_settings.update_account(
        add,
        host="imap.example.ru",
        port=993,
        login="box@example.ru",
        password="",
    )
    assert mail_settings.processing_settings() == saved

    # Вторая галка без первой не сохраняется; минуты вне пределов — 30
    normalized = mail_settings.save_processing_settings(
        auto_link=False,
        auto_copy_to_case=True,
        rename_archive_members=False,
        auto_check=True,
        auto_check_minutes="99999",
    )
    assert normalized.auto_link is False
    assert normalized.auto_copy_to_case is False
    assert normalized.auto_check_minutes == mail_settings.DEFAULT_POLL_MINUTES


def test_sender_filter_saved_and_defaults_for_old_records(
    mail_settings_dir: Path,
) -> None:
    """«Проверять письма от адресата»: значение по умолчанию, пустое и старое.

    Новый ящик получает адрес Росреестра; пустая строка означает «читать все
    письма», а запись файла без этого поля (сделанная до его появления)
    читается со значением по умолчанию.
    """
    account_id = mail_settings.add_account(
        host="imap.example.ru",
        port=993,
        login="box@example.ru",
        password="secret",
    )
    account = mail_settings.get_account(account_id)
    assert account is not None
    assert account.sender_filter == mail_settings.DEFAULT_SENDER_FILTER
    assert account.sender_filter == "noreply-site@rosreestr.ru"
    assert mail_settings.list_accounts()[0].sender_filter == (
        mail_settings.DEFAULT_SENDER_FILTER
    )

    assert mail_settings.update_account(
        account_id,
        host="imap.example.ru",
        port=993,
        login="box@example.ru",
        password="",
        sender_filter="",
    )
    account = mail_settings.get_account(account_id)
    assert account is not None and account.sender_filter == ""

    # Запись без поля — как файл, сохранённый до появления настройки
    data = json.loads(mail_settings.config_path().read_text(encoding="utf-8"))
    data["accounts"][0].pop("sender_filter")
    mail_settings.config_path().write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8"
    )
    account = mail_settings.get_account(account_id)
    assert account is not None
    assert account.sender_filter == mail_settings.DEFAULT_SENDER_FILTER


def test_sender_filter_custom_address_is_kept(mail_settings_dir: Path) -> None:
    """Свой адрес отправителя сохраняется и виден в списке для страницы."""
    account_id = mail_settings.add_account(
        host="imap.example.ru",
        port=993,
        login="box@example.ru",
        password="secret",
        sender_filter="answers@example.ru",
    )
    account = mail_settings.get_account(account_id)
    assert account is not None
    assert account.sender_filter == "answers@example.ru"
    assert mail_settings.list_accounts()[0].sender_filter == "answers@example.ru"


def test_delete_account_moves_active_flag(mail_settings_dir: Path) -> None:
    """После удаления основного ящика основным становится оставшийся."""
    first = mail_settings.add_account(
        host="imap.one", port=993, login="one@test", password="one"
    )
    second = mail_settings.add_account(
        host="imap.two", port=993, login="two@test", password="two"
    )
    assert mail_settings.delete_account(first) is True
    remaining = mail_settings.list_accounts()
    assert [item.id for item in remaining] == [second]
    assert remaining[0].is_active is True
    assert mail_settings.delete_account(first) is False


def test_effective_account_prefers_saved_and_falls_back_to_env(
    mail_settings_dir: Path, env_settings: Any
) -> None:
    """Пока ящик не сохранён, действует mail.env; сохранённый важнее."""
    account = mail_settings.effective_account()
    assert account.id == mail_settings.ENV_ACCOUNT_ID
    assert account.configured is True
    # Ящик из mail.env тоже читает письма Росреестра по адресу по умолчанию
    assert account.sender_filter == mail_settings.DEFAULT_SENDER_FILTER

    saved = mail_settings.add_account(
        host="imap.portal",
        port=993,
        login="portal@test",
        password="portal-secret",
    )
    account = mail_settings.effective_account()
    assert account.id == saved
    # Настройки обработки — общие для раздела, а не у ящика
    assert mail_settings.autolink_enabled() is True


def test_seed_from_env_copies_account_once(
    mail_settings_dir: Path, env_settings: Any
) -> None:
    """Кнопка «Взять ящик из mail.env» переносит ящик и не создаёт дубль."""
    account_id = mail_settings.seed_from_env()
    assert account_id is not None
    account = mail_settings.get_account(account_id)
    assert account is not None
    assert account.host == "imap.yandex.ru"
    assert account.login == "rosreestr@example.ru"
    assert account.password == "env-secret"

    assert mail_settings.seed_from_env() == account_id
    assert len(mail_settings.list_accounts()) == 1


def test_seed_from_env_without_values_returns_none(
    mail_settings_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Без MAIL_* в mail.env переносить нечего."""
    settings = get_settings().model_copy(
        update={"MAIL_HOST": "", "MAIL_USER": "", "MAIL_PASSWORD": ""}
    )
    monkeypatch.setattr(mail_settings, "get_settings", lambda: settings)
    assert mail_settings.seed_from_env() is None
    assert mail_settings.list_accounts() == []

# --------------------------------------------------------- Схема формы ---


@pytest.mark.parametrize(
    ("payload", "message"),
    (
        (
            {"host": " ", "login": "box", "password": "p"},
            "Сервер почты обязателен",
        ),
        (
            {"host": "imap.test", "port": "0", "login": "box", "password": "p"},
            "Порт должен быть от 1 до 65535",
        ),
        (
            {"host": "imap.test", "port": "не число", "login": "box"},
            "Порт должен быть целым числом",
        ),
        (
            {"host": "imap.test", "port": "993", "login": " ", "password": "p"},
            "Логин обязателен",
        ),
        (
            {"host": "imap.test", "port": "993", "login": "box", "folder_kind": "custom"},
            "Укажите папку с письмами Росреестра",
        ),
        (
            {
                "host": "imap.test",
                "port": "993",
                "login": "box",
                "folder_kind": "custom",
                "folder": 'Личная "папка"',
            },
            "В имени папки нельзя использовать кавычку",
        ),
        (
            {
                "host": "imap.test",
                "port": "993",
                "login": "box",
                "sender_filter": "почта-без-собаки",
            },
            "Адрес отправителя должен содержать «@»",
        ),
        (
            {
                "host": "imap.test",
                "port": "993",
                "login": "box",
                "sender_filter": '"bad"@test',
            },
            "Адрес отправителя не должен содержать кавычек и пробелов",
        ),
        (
            {
                "host": "imap.test",
                "port": "993",
                "login": "box",
                "sender_filter": "bad address@test",
            },
            "Адрес отправителя не должен содержать кавычек и пробелов",
        ),
    ),
)
def test_schema_rejects_bad_form_values(
    payload: dict[str, Any], message: str
) -> None:
    """Форма проверяет сервер, порт, логин, имя папки и адрес отправителя."""
    with pytest.raises(ValidationError) as error:
        MailAccountInput(**payload)
    assert message in str(error.value)


def test_schema_sender_filter_defaults_and_allows_empty() -> None:
    """Поле «Проверять письма от адресата»: адрес по умолчанию, пусто — все письма."""
    data = MailAccountInput(host="imap.test", port="993", login="box", password="p")
    assert data.sender_filter == "noreply-site@rosreestr.ru"
    assert (
        MailAccountInput(
            host="imap.test",
            port="993",
            login="box",
            password="p",
            sender_filter="  ",
        ).sender_filter
        == ""
    )
    assert (
        MailAccountInput(
            host="imap.test",
            port="993",
            login="box",
            password="p",
            sender_filter=" answers@example.ru ",
        ).sender_filter
        == "answers@example.ru"
    )


def test_schema_fixes_folder_and_processing_flags() -> None:
    """Имя папки у «Входящих» не хранится; вторая галка без первой снимается."""
    account = MailAccountInput(
        host="imap.test",
        port="993",
        login="box",
        folder_kind=mail_settings.FOLDER_INBOX,
        folder="Rosreestr",
    )
    assert account.port == 993
    assert account.folder == ""

    processing = MailProcessingInput(
        auto_link=False,
        auto_copy_to_case=True,
        rename_archive_members=True,
        auto_check=True,
        auto_check_minutes=" 15 ",
    )
    assert processing.auto_link is False
    assert processing.auto_copy_to_case is False
    assert processing.rename_archive_members is True
    assert processing.auto_check is True
    assert processing.auto_check_minutes == "15"


@pytest.mark.parametrize(
    ("minutes", "message"),
    (
        ("15 минут", "Минуты должны быть целым числом"),
        ("1.5", "Минуты должны быть целым числом"),
        ("0", "Минут должно быть от 1 до 1440"),
        ("1441", "Минут должно быть от 1 до 1440"),
    ),
)
def test_schema_rejects_bad_auto_check_minutes(minutes: str, message: str) -> None:
    """Поле «минут» принимает только целое число в допустимых пределах."""
    with pytest.raises(ValidationError) as error:
        MailProcessingInput(auto_check=True, auto_check_minutes=minutes)
    assert message in str(error.value)


def test_schema_auto_check_minutes_empty_means_keep() -> None:
    """Пустое поле «минут» (галка автопроверки снята) — «не менять»."""
    data = MailProcessingInput(auto_check=False, auto_check_minutes="  ")
    assert data.auto_check_minutes == ""


# --------------------------------------- Страница «Настройки → Почта» ---


async def test_settings_menu_has_rosreestr_mail(client: AsyncClient) -> None:
    """В меню настроек есть пункт «Ответы из Росреестра» со своим адресом."""
    response = await client.get("/settings")
    assert response.status_code == 200
    html = response.text
    assert SETTINGS_URL in html
    assert "Ответы из Росреестра" in html


async def test_mail_panel_shows_processing_before_accounts(
    client: AsyncClient, mail_settings_dir: Path, no_env_settings: Any
) -> None:
    """Блок «Обработка ответов» стоит выше «Сохранённых ящиков» и формы ящика."""
    response = await client.get(SETTINGS_URL)
    assert response.status_code == 200
    html = response.text
    assert 'id="mail-processing"' in html
    assert html.index('id="mail-processing"') < html.index("Сохранённые ящики")
    assert html.index("Сохранённые ящики") < html.index('id="mail-form"')

    # Четыре настройки блока: обе галки обработки, переименование в архиве,
    # автопроверка и поле «минут» в той же строке
    processing_block = html[
        html.index('id="mail-processing"') : html.index("Сохранённые ящики")
    ]
    assert 'id="mail_auto_link"' in processing_block
    assert 'id="mail_auto_copy"' in processing_block
    assert 'id="mail_rename_archive_members"' in processing_block
    assert 'id="mail_auto_check"' in processing_block
    assert 'id="mail_auto_check_minutes"' in processing_block
    assert "Привязывать ответ к наследственному делу автоматически" in html
    assert "Скачивать файл ответа в папку наследственного дела" in html
    assert "Переименовывать файлы внутри архива для выписок" in html
    assert "Проверять почту автоматически" in html
    assert ">минут<" in processing_block
    assert processing_block.index('id="mail_auto_check"') < processing_block.index(
        'id="mail_auto_check_minutes"'
    )
    # Новый раздел открывается с включёнными галками и интервалом из mail.env
    assert "checked" in processing_block
    assert f'value="{mail_settings.DEFAULT_POLL_MINUTES}"' in processing_block

    # Поле «Проверять письма от адресата» осталось в форме ящика и заполнено
    # значением по умолчанию
    assert 'id="mail_sender_filter"' in html
    assert "Проверять письма от адресата" in html
    assert 'value="noreply-site@rosreestr.ru"' in html
    assert html.index('id="mail_sender_filter"') > html.index("Сохранённые ящики")
    assert "Почта не настроена" in html


async def test_create_account_saves_form(
    client: AsyncClient,
    mail_settings_dir: Path,
    mail_check_ok: list[mail_receiver.Mailbox],
) -> None:
    """Форма добавляет ящик: сервер, вход и папка сохраняются в файл настроек.

    Перед сохранением портал проверяет доступ к папке: проверка идёт с данными
    формы, а раздел после сохранения сообщает, что она пройдена.
    """
    response = await client.post(
        SETTINGS_URL,
        data={
            "host": "imap.example.ru",
            "port": "993",
            "login": "box@example.ru",
            "password": "secret",
            "folder_kind": mail_settings.FOLDER_INBOX,
            "folder": "",
        },
    )
    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?created=1&checked=1"
    assert [box.folder for box in mail_check_ok] == [mail_settings.INBOX_FOLDER]
    assert mail_check_ok[0].password == "secret"

    accounts = mail_settings.list_accounts()
    assert len(accounts) == 1
    account = mail_settings.get_account(accounts[0].id)
    assert account is not None
    assert account.password == "secret"
    assert account.folder == mail_settings.INBOX_FOLDER
    # Поле «Проверять письма от адресата» форма не прислала — фильтр не задан:
    # читаются все письма. Адрес по умолчанию подставляет сама форма.
    assert account.sender_filter == ""

    page = await client.get(f"{SETTINGS_URL}?created=1&checked=1")
    assert page.status_code == 200
    assert "Проверка пройдена" in page.text


async def test_create_and_edit_account_saves_sender_filter(
    client: AsyncClient,
    mail_settings_dir: Path,
    mail_check_ok: list[mail_receiver.Mailbox],
) -> None:
    """«Проверять письма от адресата» сохраняется формой и видно при правке."""
    response = await client.post(
        SETTINGS_URL,
        data={
            "host": "imap.example.ru",
            "port": "993",
            "login": "box@example.ru",
            "password": "secret",
            "sender_filter": "answers@example.ru",
        },
    )
    assert response.status_code == 303, response.text
    account = mail_settings.active_account()
    assert account is not None
    assert account.sender_filter == "answers@example.ru"

    page = await client.get(f"{SETTINGS_URL}?edit={account.id}")
    assert page.status_code == 200
    assert 'value="answers@example.ru"' in page.text

    # Пустое поле — читаются все письма: правка сохраняет пустое значение
    response = await client.post(
        f"{SETTINGS_URL}/{account.id}/update",
        data={
            "host": "imap.example.ru",
            "port": "993",
            "login": "box@example.ru",
            "password": "",
            "sender_filter": "",
        },
    )
    assert response.status_code == 303, response.text
    account = mail_settings.get_account(account.id)
    assert account is not None
    assert account.sender_filter == ""


async def test_create_account_with_russian_folder(
    client: AsyncClient,
    mail_settings_dir: Path,
    mail_check_ok: list[mail_receiver.Mailbox],
) -> None:
    """Русское имя папки сохраняется как есть и видно в форме правки.

    В IMAP имя уходит в modified UTF-7 (tests/test_rosreestr.py), а в файле
    настроек и на странице остаётся читаемым: нотариус вводит его так, как
    видит в почтовой программе. Проверка доступа получает то же имя.
    """
    response = await client.post(
        SETTINGS_URL,
        data={
            "host": "imap.example.ru",
            "port": "993",
            "login": "box@example.ru",
            "password": "secret",
            "folder_kind": mail_settings.FOLDER_CUSTOM,
            "folder": "Росреестр/Ответы",
        },
    )
    assert response.status_code == 303, response.text
    assert [box.folder for box in mail_check_ok] == ["Росреестр/Ответы"]
    account = mail_settings.active_account()
    assert account is not None
    assert account.folder == "Росреестр/Ответы"

    response = await client.get(f"{SETTINGS_URL}?edit={account.id}")
    assert response.status_code == 200
    assert 'value="Росреестр/Ответы"' in response.text
    assert "папка «Росреестр/Ответы»" in response.text


async def test_create_account_requires_password(
    client: AsyncClient, mail_settings_dir: Path
) -> None:
    """Без пароля ящик не сохраняется: раздел объясняет причину."""
    response = await client.post(
        SETTINGS_URL,
        data={
            "host": "imap.example.ru",
            "port": "993",
            "login": "box@example.ru",
            "password": "",
        },
    )
    assert response.status_code == 400, response.text
    assert "Пароль обязателен" in response.text
    assert mail_settings.list_accounts() == []


async def test_processing_saves_common_settings(
    client: AsyncClient, mail_settings_dir: Path
) -> None:
    """Блок «Обработка ответов» сохраняет общие настройки раздела."""
    response = await client.post(
        f"{SETTINGS_URL}/processing",
        data={
            "auto_link": "1",
            "auto_copy_to_case": "1",
            "rename_archive_members": "1",
            "auto_check": "1",
            "auto_check_minutes": "15",
        },
    )
    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?processing=1"
    processing = mail_settings.processing_settings()
    assert processing.auto_link is True
    assert processing.auto_copy_to_case is True
    assert processing.rename_archive_members is True
    assert processing.auto_check is True
    assert processing.auto_check_minutes == 15

    page = await client.get(f"{SETTINGS_URL}?processing=1")
    assert page.status_code == 200
    assert "Настройки обработки ответов сохранены" in page.text
    assert 'value="15"' in page.text

    # Снятая галка автопроверки: поле «минут» не отправляется — интервал цел
    response = await client.post(
        f"{SETTINGS_URL}/processing",
        data={"auto_link": "1", "auto_copy_to_case": "1"},
    )
    assert response.status_code == 303, response.text
    processing = mail_settings.processing_settings()
    assert processing.auto_check is False
    assert processing.auto_check_minutes == 15


async def test_second_checkbox_saved_only_with_first(
    client: AsyncClient, mail_settings_dir: Path
) -> None:
    """Отметка второй галки без первой не сохраняется: сервер её снимает."""
    response = await client.post(
        f"{SETTINGS_URL}/processing",
        data={"auto_copy_to_case": "1", "auto_check": "1", "auto_check_minutes": "30"},
    )
    assert response.status_code == 303, response.text
    processing = mail_settings.processing_settings()
    assert processing.auto_link is False
    assert processing.auto_copy_to_case is False


async def test_processing_rejects_bad_minutes(
    client: AsyncClient, mail_settings_dir: Path
) -> None:
    """Нецелое значение поля «минут» не сохраняется: раздел показывает причину."""
    before = mail_settings.processing_settings().auto_check_minutes
    response = await client.post(
        f"{SETTINGS_URL}/processing",
        data={"auto_link": "1", "auto_check": "1", "auto_check_minutes": "полчаса"},
    )
    assert response.status_code == 400, response.text
    assert "Минуты должны быть целым числом" in response.text
    assert mail_settings.processing_settings().auto_check_minutes == before


async def test_update_keeps_password(
    client: AsyncClient,
    mail_settings_dir: Path,
    mail_check_ok: list[mail_receiver.Mailbox],
) -> None:
    """Правка не стирает сохранённый пароль, если поле оставлено пустым.

    Проверка доступа при этом идёт с сохранённым паролем: иначе сохранение
    любой другой правки упиралось бы в «неверный пароль».
    """
    account_id = mail_settings.add_account(
        host="imap.example.ru",
        port=993,
        login="box@example.ru",
        password="secret",
    )
    response = await client.post(
        f"{SETTINGS_URL}/{account_id}/update",
        data={
            "host": "imap.example.ru",
            "port": "993",
            "login": "box@example.ru",
            "password": "",
        },
    )
    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?updated=1&checked=1"
    assert [box.password for box in mail_check_ok] == ["secret"]
    assert [box.folder for box in mail_check_ok] == [mail_settings.INBOX_FOLDER]

    account = mail_settings.get_account(account_id)
    assert account is not None
    assert account.password == "secret"

    response = await client.get(f"{SETTINGS_URL}?edit={account_id}")
    assert response.status_code == 200
    assert "Отменить правку" in response.text
    assert 'value="box@example.ru"' in response.text


async def test_create_requires_available_folder(
    client: AsyncClient,
    mail_settings_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Без доступа к папке ящик не сохраняется: раздел показывает причину."""
    _fail_check(monkeypatch, "папка «Работа/Rosreestr» недоступна в почтовом ящике")
    response = await client.post(
        SETTINGS_URL,
        data={
            "host": "imap.mail.ru",
            "port": "993",
            "login": "box@mail.ru",
            "password": "secret",
            "folder_kind": mail_settings.FOLDER_CUSTOM,
            "folder": "Работа/Rosreestr",
        },
    )
    assert response.status_code == 400, response.text
    assert "Проверка не пройдена" in response.text
    assert "папка «Работа/Rosreestr» недоступна" in response.text
    # Введённые значения остаются в форме: нотариус исправляет имя папки
    assert 'value="Работа/Rosreestr"' in response.text
    assert mail_settings.list_accounts() == []


async def test_create_without_check_saves_account(
    client: AsyncClient,
    mail_settings_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """«Сохранить без проверки» сохраняет ящик, когда сервер недоступен."""
    _fail_check(monkeypatch, "сервер imap.mail.ru:993 не отвечает")
    response = await client.post(
        SETTINGS_URL,
        data={
            "host": "imap.mail.ru",
            "port": "993",
            "login": "box@mail.ru",
            "password": "secret",
            "folder_kind": mail_settings.FOLDER_CUSTOM,
            "folder": "Работа/Rosreestr",
            "skip_check": "1",
        },
    )
    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?created=1"
    account = mail_settings.active_account()
    assert account is not None
    assert account.folder == "Работа/Rosreestr"


async def test_update_requires_available_folder(
    client: AsyncClient,
    mail_settings_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Опечатка в имени папки при правке не ломает действующий ящик."""
    account_id = mail_settings.add_account(
        host="imap.mail.ru",
        port=993,
        login="box@mail.ru",
        password="secret",
        folder_kind=mail_settings.FOLDER_CUSTOM,
        folder="Росреестр",
    )
    _fail_check(monkeypatch, "папка «Работа/Rosreestr» недоступна в почтовом ящике")
    response = await client.post(
        f"{SETTINGS_URL}/{account_id}/update",
        data={
            "host": "imap.mail.ru",
            "port": "993",
            "login": "box@mail.ru",
            "password": "",
            "folder_kind": mail_settings.FOLDER_CUSTOM,
            "folder": "Работа/Rosreestr",
        },
    )
    assert response.status_code == 400, response.text
    assert "Изменения не сохранены" in response.text
    account = mail_settings.get_account(account_id)
    assert account is not None
    assert account.folder == "Росреестр"


async def test_update_rejects_unknown_account(
    client: AsyncClient, mail_settings_dir: Path
) -> None:
    """Устаревшая ссылка «Изменить» даёт сообщение, а не падение."""
    response = await client.post(
        f"{SETTINGS_URL}/нет-такого/update",
        data={"host": "imap.test", "port": "993", "login": "box", "password": "p"},
    )
    assert response.status_code == 404, response.text
    assert "Ящик для изменения не найден" in response.text


async def test_delete_and_activate_routes(
    client: AsyncClient, mail_settings_dir: Path
) -> None:
    """Список позволяет сделать ящик основным и удалить его."""
    first = mail_settings.add_account(
        host="imap.one", port=993, login="one@test", password="one"
    )
    second = mail_settings.add_account(
        host="imap.two", port=993, login="two@test", password="two"
    )

    response = await client.post(f"{SETTINGS_URL}/{second}/active")
    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?activated=1"
    assert mail_settings.active_account().id == second

    response = await client.post(f"{SETTINGS_URL}/{first}/delete")
    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?deleted=1"
    assert mail_settings.get_account(first) is None
    assert mail_settings.active_account().id == second


async def test_from_env_route_copies_account(
    client: AsyncClient, mail_settings_dir: Path, env_settings: Any
) -> None:
    """Кнопка «Взять ящик из mail.env» переносит настройки в портал."""
    response = await client.post(f"{SETTINGS_URL}/from-env")
    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{SETTINGS_URL}?seeded=1"

    accounts = mail_settings.list_accounts()
    assert len(accounts) == 1
    assert accounts[0].login == "rosreestr@example.ru"

    response = await client.get(f"{SETTINGS_URL}?seeded=1")
    assert response.status_code == 200
    assert "Ящик из mail.env сохранён" in response.text


# -------------------------------- Галки управляют обработкой ответов ---


async def test_disabled_autolink_keeps_response_unlinked(
    storage: Path,
    session_maker: async_sessionmaker,
    mail_settings_dir: Path,
) -> None:
    """Без галки «привязывать автоматически» импорт оставляет ответ несвязанным."""
    mail_settings.add_account(
        host="imap.portal",
        port=993,
        login="portal@test",
        password="portal-secret",
    )
    mail_settings.save_processing_settings(
        auto_link=False,
        auto_copy_to_case=True,
        rename_archive_members=False,
        auto_check=True,
        auto_check_minutes=mail_settings.DEFAULT_POLL_MINUTES,
    )
    async with session_maker() as db:
        response, created = await import_xml(db)
        assert created is True
        assert response.case_id is None


async def test_autolink_without_copy_does_not_create_case_file(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
    mail_settings_dir: Path,
    tmp_path: Path,
) -> None:
    """Галка «копировать в папку дела» выключена — привязка есть, копии нет."""
    case_folder = tmp_path / "case"
    case_folder.mkdir()
    case = await create_case(client, case_folder=str(case_folder))
    mail_settings.add_account(
        host="imap.portal",
        port=993,
        login="portal@test",
        password="portal-secret",
    )
    mail_settings.save_processing_settings(
        auto_link=True,
        auto_copy_to_case=False,
        rename_archive_members=False,
        auto_check=True,
        auto_check_minutes=mail_settings.DEFAULT_POLL_MINUTES,
    )
    async with session_maker() as db:
        response, created = await import_xml(db)
        assert created is True
        assert response.case_id == case["id"]
        assert list(case_folder.iterdir()) == []


async def test_autolink_with_copy_creates_case_file(
    storage: Path,
    session_maker: async_sessionmaker,
    client: AsyncClient,
    mail_settings_dir: Path,
    tmp_path: Path,
) -> None:
    """Обе галки включены — ответ привязан, архив скопирован в папку дела."""
    case_folder = tmp_path / "case"
    case_folder.mkdir()
    case = await create_case(client, case_folder=str(case_folder))
    mail_settings.add_account(
        host="imap.portal",
        port=993,
        login="portal@test",
        password="portal-secret",
    )
    mail_settings.save_processing_settings(
        auto_link=True,
        auto_copy_to_case=True,
        rename_archive_members=False,
        auto_check=True,
        auto_check_minutes=mail_settings.DEFAULT_POLL_MINUTES,
    )
    async with session_maker() as db:
        response, created = await import_xml(db)
        assert created is True
        assert response.case_id == case["id"]
    names = [item.name for item in case_folder.iterdir()]
    assert len(names) == 1
    assert names[0].endswith(".zip")


async def test_sync_passes_sender_filter_to_mailbox(
    session_maker: async_sessionmaker,
    mail_settings_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Проверка почты читает письма с адресом из настроек ящика."""
    mail_settings.add_account(
        host="imap.portal",
        port=993,
        login="portal@test",
        password="portal-secret",
        sender_filter="answers@example.ru",
    )
    seen: list[mail_receiver.Mailbox] = []

    def fake_fetch(
        mailbox: mail_receiver.Mailbox | None = None,
        recent_links: object = (),
        recent_files: tuple[dict[str, object], ...] = (),
        known_hashes: object = (),
    ) -> mail_receiver.MailFetchResult:
        assert recent_links == []
        assert list(recent_files) == []
        assert list(known_hashes) == []
        assert mailbox is not None
        seen.append(mailbox)
        return mail_receiver.MailFetchResult(configured=True)

    monkeypatch.setattr(mail_receiver, "fetch_attachments", fake_fetch)
    async with session_maker() as db:
        result = await rosreestr_response_service.sync_mailbox(db)
    assert result.configured is True
    assert [box.sender_filter for box in seen] == ["answers@example.ru"]


async def test_sync_reports_mail_error_instead_of_crashing(
    session_maker: async_sessionmaker,
    mail_settings_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Недоступная папка (в т.ч. с русским именем) — сообщение, а не 500.

    ``sync_mailbox`` ловит ``MailError`` адаптера и отдаёт причину в
    ``errors``: раздел «Ответы из Росреестра» показывает её нотариусу.
    """
    mail_settings.add_account(
        host="imap.portal",
        port=993,
        login="portal@test",
        password="portal-secret",
        folder_kind=mail_settings.FOLDER_CUSTOM,
        folder="Росреестр",
    )

    def unavailable(
        mailbox: object = None,
        recent_links: object = (),
        recent_files: object = (),
        known_hashes: object = (),
    ) -> None:
        raise mail_receiver.MailError(
            "папка «Росреестр» недоступна в почтовом ящике"
        )

    monkeypatch.setattr(mail_receiver, "fetch_attachments", unavailable)
    async with session_maker() as db:
        result = await rosreestr_response_service.sync_mailbox(db)
    assert result.errors == ["папка «Росреестр» недоступна в почтовом ящике"]
    assert result.configured is True


def test_recent_links_keeps_last_ten_newest_first(
    mail_settings_dir: Path,
) -> None:
    """История ссылок: новые сверху, без повторов, хранятся последние десять."""
    assert mail_settings.recent_links() == []
    mail_settings.remember_links(["https://lk.rosreestr.ru/a"])
    mail_settings.remember_links(["https://lk.rosreestr.ru/b"])
    assert mail_settings.recent_links() == [
        "https://lk.rosreestr.ru/b",
        "https://lk.rosreestr.ru/a",
    ]
    for index in range(12):
        mail_settings.remember_links([f"https://lk.rosreestr.ru/{index}"])
    stored = mail_settings.recent_links()
    assert len(stored) == mail_settings.RECENT_LINKS_LIMIT
    assert stored[:2] == [
        "https://lk.rosreestr.ru/11",
        "https://lk.rosreestr.ru/10",
    ]
    assert "https://lk.rosreestr.ru/a" not in stored
    # Повторная ссылка не дублируется, а поднимается наверх
    mail_settings.remember_links(["https://lk.rosreestr.ru/5"])
    stored = mail_settings.recent_links()
    assert stored[0] == "https://lk.rosreestr.ru/5"
    assert stored.count("https://lk.rosreestr.ru/5") == 1
    assert mail_settings.links_path().is_file()


def test_recent_links_ignores_broken_file(mail_settings_dir: Path) -> None:
    """Испорченный файл истории не мешает проверке почты."""
    path = mail_settings.links_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("не json", encoding="utf-8")
    assert mail_settings.recent_links() == []
    stored = mail_settings.remember_links(["https://lk.rosreestr.ru/a"])
    assert stored == ["https://lk.rosreestr.ru/a"]


async def test_sync_remembers_links_and_skips_duplicate_letters(
    session_maker: async_sessionmaker,
    mail_settings_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ссылки обработанных писем идут в историю, дубли считаются пропущенными."""
    mail_settings.add_account(
        host="imap.portal",
        port=993,
        login="portal@test",
        password="portal-secret",
    )
    link = "https://lk.rosreestr.ru/filestorage/download?token=abc"
    calls: list[list[str]] = []

    def fake_fetch(
        mailbox: mail_receiver.Mailbox | None = None,
        recent_links: tuple[str, ...] | list[str] = (),
        recent_files: tuple[dict[str, object], ...] | list[
            dict[str, object]
        ] = (),
        known_hashes: object = (),
    ) -> mail_receiver.MailFetchResult:
        calls.append(list(recent_links))
        return mail_receiver.MailFetchResult(
            used_links=(link,),
            duplicates=2,
        )

    monkeypatch.setattr(mail_receiver, "fetch_attachments", fake_fetch)
    async with session_maker() as db:
        first = await rosreestr_response_service.sync_mailbox(db)
    assert first.skipped == 2
    assert mail_settings.recent_links() == [link]

    async with session_maker() as db:
        second = await rosreestr_response_service.sync_mailbox(db)
    assert second.skipped == 2
    assert calls == [[], [link]]


def test_recent_files_keeps_last_ten_newest_first(
    mail_settings_dir: Path,
) -> None:
    """История файлов: новые сверху, повторы не дублируются, хранится 10."""
    for index in range(1, 12):
        mail_settings.remember_files([{"sha256": f"hash-{index}"}])
    stored = mail_settings.recent_files()
    assert len(stored) == mail_settings.FILE_HISTORY_LIMIT
    assert [item["sha256"] for item in stored] == [
        f"hash-{index}" for index in range(11, 1, -1)
    ]
    assert mail_settings.files_path().name == "recent_files.json"

    repeated = mail_settings.remember_files([{"sha256": "hash-11"}])
    assert [item["sha256"] for item in repeated].count("hash-11") == 1


def test_recent_files_ignores_broken_file(mail_settings_dir: Path) -> None:
    """Испорченный файл истории не ломает проверку почты."""
    mail_settings.files_path().parent.mkdir(parents=True, exist_ok=True)
    mail_settings.files_path().write_text("{не json", encoding="utf-8")
    assert mail_settings.recent_files() == []
    assert mail_settings.remember_files([{"sha256": "fresh"}]) == [
        {"sha256": "fresh"}
    ]


async def test_sync_remembers_downloaded_files_and_passes_history(
    session_maker: async_sessionmaker,
    mail_settings_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Отпечатки скачанных файлов сохраняются и идут в следующую проверку."""
    mail_settings.add_account(
        host="imap.portal",
        port=993,
        login="portal@test",
        password="portal-secret",
    )
    record: dict[str, object] = {
        "sha256": "file-sha",
        "file_name": "Выписка.zip",
        "documents": [{"sha256": "pdf-sha"}],
    }
    history: list[list[dict[str, object]]] = []

    def fake_fetch(
        mailbox: mail_receiver.Mailbox | None = None,
        recent_links: object = (),
        recent_files: tuple[dict[str, object], ...] | list[
            dict[str, object]
        ] = (),
        known_hashes: object = (),
    ) -> mail_receiver.MailFetchResult:
        history.append(list(recent_files))
        return mail_receiver.MailFetchResult(
            used_files=(record,), duplicates=1
        )

    monkeypatch.setattr(mail_receiver, "fetch_attachments", fake_fetch)
    async with session_maker() as db:
        first = await rosreestr_response_service.sync_mailbox(db)
    assert first.skipped == 1
    assert mail_settings.recent_files() == [record]

    async with session_maker() as db:
        second = await rosreestr_response_service.sync_mailbox(db)
    assert second.skipped == 1
    assert history == [[], [record]]


async def test_sync_passes_db_content_hashes_after_history_loss(
    storage: Path,
    session_maker: async_sessionmaker,
    mail_settings_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Отпечатки из базы идут в проверку и при пустой истории файлов.

    Письмо-дубль, пришедшее позже (или после потери recent_files.json),
    должно пропускаться: отпечаток уже импортированного документа хранится
    в таблице rosreestr_response_hashes, а не только в истории последних 10.
    """
    mail_settings.add_account(
        host="imap.portal",
        port=993,
        login="portal@test",
        password="portal-secret",
    )
    data = zip_bytes({"report.xml": SPRAVKA_XML.encode("utf-8")})
    async with session_maker() as db:
        _response, created = await rosreestr_response_service.import_attachment(
            db,
            MailAttachment(
                message_id="db-hash-1",
                subject="Ответ Росреестра",
                sender="rosreestr@example.test",
                received_at=datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc),
                file_name="Справка о правах.zip",
                data=data,
            ),
        )
        assert created is True
    # Истории файлов нет — известность документа держится только на базе
    assert mail_settings.recent_files() == []
    expected = describe_archive(data, "Справка о правах.zip").identity_hashes
    assert expected
    seen: list[tuple[str, ...]] = []

    def fake_fetch(
        mailbox: mail_receiver.Mailbox | None = None,
        recent_links: object = (),
        recent_files: object = (),
        known_hashes: object = (),
    ) -> mail_receiver.MailFetchResult:
        seen.append(tuple(known_hashes))
        return mail_receiver.MailFetchResult(configured=True, duplicates=1)

    monkeypatch.setattr(mail_receiver, "fetch_attachments", fake_fetch)
    async with session_maker() as db:
        result = await rosreestr_response_service.sync_mailbox(db)
    assert expected[0] in seen[0]
    assert result.added == 0
    assert result.skipped == 1


async def test_sync_returns_busy_while_another_pass_runs(
    db_engine: AsyncEngine,
    session_maker: async_sessionmaker,
    mail_settings_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Пока почту проверяет другой проход, второй к IMAP не подключается.

    Advisory-lock PostgreSQL общий для всех экземпляров портала на одной
    базе: занятый ключ даёт ``busy=True`` без чтения почты, а после
    освобождения блокировки следующий проход работает как обычно.
    """
    mail_settings.add_account(
        host="imap.portal",
        port=993,
        login="portal@test",
        password="portal-secret",
    )
    calls: list[object] = []

    def fake_fetch(
        mailbox: mail_receiver.Mailbox | None = None,
        recent_links: object = (),
        recent_files: object = (),
        known_hashes: object = (),
    ) -> mail_receiver.MailFetchResult:
        calls.append(mailbox)
        return mail_receiver.MailFetchResult(configured=True)

    monkeypatch.setattr(mail_receiver, "fetch_attachments", fake_fetch)
    async with db_engine.connect() as conn:
        await conn.execute(
            text("SELECT pg_advisory_lock(:key)"),
            {"key": rosreestr_response_service.MAIL_SYNC_LOCK_KEY},
        )
        async with session_maker() as db:
            busy = await rosreestr_response_service.sync_mailbox(db)
    assert busy.busy is True
    assert busy.scanned == 0
    assert calls == []

    async with session_maker() as db:
        again = await rosreestr_response_service.sync_mailbox(db)
    assert again.busy is False
    assert calls


# ------------------------------ Автопроверка почты по расписанию ---


async def test_scheduler_uses_portal_auto_check_settings(
    mail_settings_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Галка «Проверять почту автоматически» и «минут» управляют планировщиком."""
    monkeypatch.setattr(mail_settings, "is_configured", lambda: True)
    # Автопроверка выключена в настройках портала — планировщик не создаётся
    mail_settings.save_processing_settings(
        auto_link=True,
        auto_copy_to_case=True,
        rename_archive_members=False,
        auto_check=False,
        auto_check_minutes=15,
    )
    assert rosreestr_scheduler.start_scheduler() is None

    # Без установленного APScheduler автоматика выключается с предупреждением
    pytest.importorskip("apscheduler")

    # Включена — задача создаётся с интервалом из поля «минут»
    mail_settings.save_processing_settings(
        auto_link=True,
        auto_copy_to_case=True,
        rename_archive_members=False,
        auto_check=True,
        auto_check_minutes=15,
    )
    scheduler = rosreestr_scheduler.start_scheduler()
    assert scheduler is not None
    try:
        job = scheduler.get_job("rosreestr_mail")
        assert job is not None
        assert job.trigger.interval == timedelta(minutes=15)
    finally:
        rosreestr_scheduler.stop_scheduler(scheduler)



