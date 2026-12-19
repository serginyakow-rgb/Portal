"""Настройки почтового ящика раздела «Ответы из Росреестра».

Ящики хранятся в ``config/rosreestr/mail.json`` — тот же каталог, что архивы
ответов, и он уже исключён из git: в файле лежат логин и пароль. У каждого
ящика свои сервер, папка с письмами и фильтр отправителя:

* ``sender_filter`` — «Проверять письма от адресата»: пока поле заполнено,
  ``mail_receiver.fetch_attachments`` читает только письма этого адреса
  (по умолчанию ``noreply-site@rosreestr.ru``); пустое поле — все письма.

Рядом с ящиками в том же файле лежит раздел ``settings`` — общие для всех
ящиков раздела настройки обработки ответов (``MailProcessingSettings``):

* ``auto_link`` — «Привязывать ответ к наследственному делу автоматически»:
  проверяется в ``rosreestr_link_service.autolink_response``;
* ``auto_copy_to_case`` — «Скачивать файл ответа в папку наследственного
  дела»: проверяется в ``rosreestr_link_service.link_response`` и действует
  только при включённой автопривязке (без неё ответ не связывается с делом);
* ``rename_archive_members`` — «Переименовывать файлы внутри архива для
  выписок, пришедших после регистрации права (перехода права)»:
  проверяется в ``rosreestr_response_service.import_attachment`` — у выписки
  после регистрации старого формата комплект из четырёх файлов получает
  имена по ФИО получателя из XML
  (``rosreestr_parser.rename_after_reg_members``), у нового формата
  («Выписка после регистрации:») уведомления удаляются, а комплект
  называется по ФИО заявителя
  (``rosreestr_parser.rename_after_reg_new_members``);
* ``auto_check`` и ``auto_check_minutes`` — «Проверять почту автоматически»
  и интервал в минутах: их читает ``rosreestr_scheduler.start_scheduler``.

Пока раздела ``settings`` нет (файл сохранён до его появления), значения
берутся из основного ящика, а интервал автопроверки — из
``MAIL_POLL_INTERVAL_MINUTES`` (mail.env): портал ведёт себя так же, как до
переноса галок в общий блок.

Один ящик отмечен основным — его читает проверка почты: кнопка «Проверить
почту» в разделе и планировщик. Пока сохранённых ящиков нет, используется
ящик из ``mail.env``: портал ведёт себя так же, как до появления файла.

Чтение и запись блокирующие: сервисы вызывают функции через
``asyncio.to_thread``, страница настроек — через ``run_in_threadpool``.

Рядом с ``mail.json`` лежат две истории проверки почты: ``recent_links.json``
(последние 10 ссылок) и ``recent_files.json`` (последние 10 скачанных файлов
с отпечатками содержимого). Вторая нужна потому, что Росреестр присылает на
один документ новую ссылку с одноразовым ``token``; отпечаток собирает
``adapters/rosreestr_fingerprint.py``. Обе истории — подсказки: их потеря или
порча не мешают импорту.
"""
from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import uuid4

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Каталог настроек: тот же, что у архивов ответов (config/rosreestr, вне git)
SETTINGS_DIR = get_settings().STORAGE_DIR
SETTINGS_FILE_NAME = "mail.json"
# История ссылок на документы: последние использованные адреса, чтобы письма
# с той же ссылкой не скачивали один и тот же файл повторно
LINKS_FILE_NAME = "recent_links.json"
RECENT_LINKS_LIMIT = 10
# История скачанных файлов: отпечатки содержимого (данные из
# adapters/rosreestr_fingerprint), чтобы ответ, присланный второй раз по другой
# ссылке, не импортировался повторно
FILES_FILE_NAME = "recent_files.json"
FILE_HISTORY_LIMIT = 10

# Имя папки входящих: поле «Другая папка» учитывается только у custom
INBOX_FOLDER = "INBOX"
FOLDER_INBOX = "inbox"
FOLDER_CUSTOM = "custom"
FOLDER_KINDS = (FOLDER_INBOX, FOLDER_CUSTOM)

# Порт по умолчанию (IMAPS) и допустимые пределы поля «Порт»
DEFAULT_PORT = 993
MIN_PORT = 1
MAX_PORT = 65535

# Пределы полей: те же, что проверяет схема формы настроек
MAX_HOST_LEN = 200
MAX_LOGIN_LEN = 300
MAX_PASSWORD_LEN = 300
MAX_FOLDER_LEN = 200

# Адрес, с которого Росреестр присылает ответы: поле «Проверять письма
# от адресата». Новый ящик открывается с этим значением; пустая строка
# в настройках означает «читать письма от всех адресатов».
DEFAULT_SENDER_FILTER = "noreply-site@rosreestr.ru"
MAX_SENDER_FILTER_LEN = 300

# Интервал автопроверки почты: пределы поля «минут» и значение по умолчанию
# (столько же задаёт MAIL_POLL_INTERVAL_MINUTES по умолчанию в core/config.py)
DEFAULT_POLL_MINUTES = 30
MIN_POLL_MINUTES = 1
MAX_POLL_MINUTES = 1440

# Идентификатор ящика из mail.env: сохранённой записи с таким id нет
ENV_ACCOUNT_ID = "env"

# Сообщение для раздела и проверки почты: ящик не задан ни в портале, ни в mail.env
NOT_CONFIGURED_MESSAGE = (
    "Почта не настроена: укажите ящик в настройках портала "
    "(Настройки → Ответы из Росреестра) или заполните MAIL_HOST, MAIL_USER "
    "и MAIL_PASSWORD в mail.env"
)


@dataclass(frozen=True)
class MailAccount:
    """Сохранённый ящик целиком — с паролем: его читают только сервисы."""

    id: str
    host: str
    port: int
    login: str
    password: str
    folder: str = INBOX_FOLDER
    folder_kind: str = FOLDER_INBOX
    sender_filter: str = DEFAULT_SENDER_FILTER
    is_active: bool = False

    @property
    def configured(self) -> bool:
        """Заполнены ли сервер, логин и пароль — без них IMAP не подключить."""
        return bool(self.host and self.login and self.password)

    @property
    def server(self) -> str:
        """Сервер и порт одной строкой — для таблицы и строки статуса."""
        return f"{self.host}:{self.port}"


@dataclass(frozen=True)
class MailAccountView:
    """Ящик для страницы настроек: без пароля."""

    id: str
    host: str
    port: int
    login: str
    folder: str
    folder_kind: str
    is_active: bool
    sender_filter: str = DEFAULT_SENDER_FILTER

    @property
    def server(self) -> str:
        """Сервер и порт одной строкой — для таблицы настроек."""
        return f"{self.host}:{self.port}"


@dataclass(frozen=True)
class MailProcessingSettings:
    """Общие для раздела настройки обработки ответов (раздел settings файла)."""

    auto_link: bool = True
    auto_copy_to_case: bool = True
    rename_archive_members: bool = False
    auto_check: bool = True
    auto_check_minutes: int = DEFAULT_POLL_MINUTES


def config_path() -> Path:
    """Путь к файлу настроек почты рядом с архивами ответов."""
    return SETTINGS_DIR / SETTINGS_FILE_NAME


def _read_document() -> dict[str, object]:
    """Содержимое mail.json целиком; пустой словарь, если файла нет или он испорчен."""
    try:
        raw = config_path().read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return data


def _write_document(data: dict[str, object]) -> None:
    """Записывает файл настроек атомарно: недописанный не заменит прежний.

    Файл общий для ящиков (``accounts``) и общих настроек обработки ответов
    (``settings``), поэтому запись ящиков сохраняет раздел ``settings``.
    """
    SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    temp_path = SETTINGS_DIR / f"{SETTINGS_FILE_NAME}.tmp"
    temp_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(temp_path, config_path())


def _records_from(data: Mapping[str, object]) -> list[dict[str, object]]:
    """Записи ящиков из содержимого файла: только словари."""
    records = data.get("accounts")
    if not isinstance(records, list):
        return []
    return [item for item in records if isinstance(item, dict)]


def _read_records() -> list[dict[str, object]]:
    """Записи ящиков из файла; пустой список, если файла нет или он испорчен."""
    return _records_from(_read_document())


def _write_records(records: list[dict[str, object]]) -> None:
    """Записывает ящики, сохраняя общие настройки обработки ответов."""
    data = _read_document()
    data["accounts"] = records
    _write_document(data)


def links_path() -> Path:
    """Путь к файлу истории ссылок рядом с настройками почты."""
    return SETTINGS_DIR / LINKS_FILE_NAME


def recent_links() -> list[str]:
    """Последние использованные ссылки: новые сверху, без повторов.

    Пустой список, если файла ещё нет или он испорчен: история — подсказка,
    а не обязательные данные, и её потеря не должна ломать проверку почты.
    """
    try:
        raw = links_path().read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    if not isinstance(data, dict):
        return []
    links = data.get("links")
    if not isinstance(links, list):
        return []
    return [
        item for item in links if isinstance(item, str) and item
    ][:RECENT_LINKS_LIMIT]


def remember_links(links: Iterable[str]) -> list[str]:
    """Запоминает ссылки: новые сверху, без повторов, не больше десяти.

    Ошибка записи не отменяет импорт документов: история нужна только для
    пропуска писем-дублей, поэтому причина уходит в журнал.
    """
    fresh = [link for link in links if link]
    stored = list(dict.fromkeys([*fresh, *recent_links()]))[:RECENT_LINKS_LIMIT]
    if not stored:
        return []
    SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    temp_path = SETTINGS_DIR / f"{LINKS_FILE_NAME}.tmp"
    try:
        temp_path.write_text(
            json.dumps({"links": stored}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temp_path, links_path())
    except OSError as exc:
        logger.warning("История ссылок не сохранена: %s", exc)
        return recent_links()
    return stored


def recent_files() -> list[dict[str, object]]:
    """Последние скачанные файлы: новые сверху, не больше десяти.

    Каждая запись — отпечаток содержимого, который собрал
    ``adapters/rosreestr_fingerprint``: SHA-256 архива и его документов. Пустой
    список, если файла ещё нет или он испорчен: история — подсказка, а не
    обязательные данные, и её потеря не должна ломать проверку почты.
    """
    try:
        raw = files_path().read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    if not isinstance(data, dict):
        return []
    files = data.get("files")
    if not isinstance(files, list):
        return []
    return [
        dict(item)
        for item in files
        if isinstance(item, dict)
        and isinstance(item.get("sha256"), str)
        and item["sha256"]
    ][:FILE_HISTORY_LIMIT]


def remember_files(files: Iterable[Mapping[str, object]]) -> list[dict[str, object]]:
    """Запоминает скачанные файлы: новые сверху, без повторов, не больше десяти.

    Повтор узнаётся по SHA-256 самого файла: тот же архив, скачанный второй
    раз, не занимает место в истории. Ошибка записи не отменяет импорт
    документов: история нужна только для пропуска писем-дублей, поэтому
    причина уходит в журнал.
    """
    stored: list[dict[str, object]] = []
    for item in [*files, *recent_files()]:
        record = dict(item)
        key = record.get("sha256")
        if not isinstance(key, str) or not key:
            continue
        if any(existing.get("sha256") == key for existing in stored):
            continue
        stored.append(record)
        if len(stored) >= FILE_HISTORY_LIMIT:
            break
    if not stored:
        return []
    SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    temp_path = SETTINGS_DIR / f"{FILES_FILE_NAME}.tmp"
    try:
        temp_path.write_text(
            json.dumps({"files": stored}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temp_path, files_path())
    except OSError as exc:
        logger.warning("История скачанных файлов не сохранена: %s", exc)
        return recent_files()
    return stored


def files_path() -> Path:
    """Путь к файлу истории скачанных файлов рядом с настройками почты."""
    return SETTINGS_DIR / FILES_FILE_NAME


def _text(value: object, limit: int) -> str:
    """Строка без пробелов по краям и не длиннее предела."""
    return str(value or "").strip()[:limit]


def _port(value: object) -> int:
    """Порт из файла: целое в допустимых пределах, иначе 993."""
    if isinstance(value, bool):
        return DEFAULT_PORT
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return DEFAULT_PORT
    return number if MIN_PORT <= number <= MAX_PORT else DEFAULT_PORT


def _minutes(value: object) -> int:
    """Интервал автопроверки: целое в допустимых пределах, иначе 30 минут."""
    if isinstance(value, bool):
        return DEFAULT_POLL_MINUTES
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return DEFAULT_POLL_MINUTES
    return number if MIN_POLL_MINUTES <= number <= MAX_POLL_MINUTES else DEFAULT_POLL_MINUTES


def _flag(value: object, *, default: bool) -> bool:
    """Логическое значение из файла: строка «0»/«false» считается выключенной."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().casefold() in ("1", "true", "yes", "on")
    if value is None:
        return default
    return bool(value)


def _record_to_account(record: dict[str, object]) -> MailAccount | None:
    """Сохранённая запись в ящик; None — запись неполная (нет сервера или логина)."""
    host = _text(record.get("host"), MAX_HOST_LEN)
    login = _text(record.get("login"), MAX_LOGIN_LEN)
    if not host or not login:
        return None
    folder_kind = _text(record.get("folder_kind"), 20) or FOLDER_INBOX
    if folder_kind not in FOLDER_KINDS:
        folder_kind = FOLDER_INBOX
    folder = INBOX_FOLDER
    if folder_kind == FOLDER_CUSTOM:
        folder = _text(record.get("folder"), MAX_FOLDER_LEN) or INBOX_FOLDER
    return MailAccount(
        id=_text(record.get("id"), 32) or uuid4().hex[:12],
        host=host,
        port=_port(record.get("port")),
        login=login,
        password=str(record.get("password") or "")[:MAX_PASSWORD_LEN],
        folder=folder,
        folder_kind=folder_kind,
        sender_filter=_text(
            record.get("sender_filter", DEFAULT_SENDER_FILTER),
            MAX_SENDER_FILTER_LEN,
        ),
        is_active=_flag(record.get("is_active"), default=False),
    )


def _accounts() -> list[MailAccount]:
    """Все пригодные записи файла в порядке сохранения."""
    accounts = [
        account
        for account in (_record_to_account(item) for item in _read_records())
        if account is not None
    ]
    if accounts and not any(account.is_active for account in accounts):
        # Основной ящик потерялся (файл правили вручную) — им становится первый
        accounts[0] = replace(accounts[0], is_active=True)
    return accounts


def list_accounts() -> list[MailAccountView]:
    """Ящики для страницы настроек: без паролей."""
    return [
        MailAccountView(
            id=account.id,
            host=account.host,
            port=account.port,
            login=account.login,
            folder=account.folder,
            folder_kind=account.folder_kind,
            is_active=account.is_active,
            sender_filter=account.sender_filter,
        )
        for account in _accounts()
    ]


def active_account() -> MailAccount | None:
    """Основной ящик; None — сохранённых ящиков нет."""
    for account in _accounts():
        if account.is_active:
            return account
    return None


def get_account(account_id: str) -> MailAccount | None:
    """Сохранённый ящик по идентификатору; None — такого нет."""
    for account in _accounts():
        if account.id == account_id:
            return account
    return None


def env_available() -> bool:
    """Заполнены ли MAIL_HOST, MAIL_USER и MAIL_PASSWORD в mail.env."""
    settings = get_settings()
    return bool(settings.MAIL_HOST and settings.MAIL_USER and settings.MAIL_PASSWORD)


def _env_account() -> MailAccount:
    """Ящик из mail.env: им пользуется портал, пока сохранённого ящика нет."""
    settings = get_settings()
    folder = (settings.MAIL_FOLDER or "").strip() or INBOX_FOLDER
    return MailAccount(
        id=ENV_ACCOUNT_ID,
        host=(settings.MAIL_HOST or "").strip(),
        port=_port(settings.MAIL_PORT),
        login=(settings.MAIL_USER or "").strip(),
        password=settings.MAIL_PASSWORD or "",
        folder=folder,
        folder_kind=(
            FOLDER_INBOX
            if folder.casefold() == INBOX_FOLDER.casefold()
            else FOLDER_CUSTOM
        ),
        sender_filter=DEFAULT_SENDER_FILTER,
        is_active=True,
    )


def effective_account() -> MailAccount:
    """Ящик, которым работает портал: сохранённый основной или из mail.env.

    Если у сохранённого ящика нет пароля (файл правили вручную), берётся
    ящик из mail.env: проверка почты не должна молча перестать работать.
    """
    account = active_account()
    if account is not None and account.password:
        return account
    if env_available():
        return _env_account()
    return account if account is not None else _env_account()


def is_configured() -> bool:
    """Можно ли подключаться к IMAP: сервер, логин и пароль заданы."""
    return effective_account().configured


def _build_record(
    *,
    host: str,
    port: int | str,
    login: str,
    password: str,
    folder_kind: str,
    folder: str,
    sender_filter: str = DEFAULT_SENDER_FILTER,
) -> dict[str, object]:
    """Запись ящика из проверенных значений формы."""
    kind = folder_kind if folder_kind in FOLDER_KINDS else FOLDER_INBOX
    return {
        "host": (host or "").strip()[:MAX_HOST_LEN],
        "port": _port(port),
        "login": (login or "").strip()[:MAX_LOGIN_LEN],
        "password": (password or "")[:MAX_PASSWORD_LEN],
        "folder_kind": kind,
        "folder": (
            (folder or "").strip()[:MAX_FOLDER_LEN]
            if kind == FOLDER_CUSTOM
            else INBOX_FOLDER
        ),
        "sender_filter": (sender_filter or "").strip()[:MAX_SENDER_FILTER_LEN],
    }


def add_account(
    *,
    host: str,
    port: int | str,
    login: str,
    password: str,
    folder_kind: str = FOLDER_INBOX,
    folder: str = "",
    sender_filter: str = DEFAULT_SENDER_FILTER,
) -> str:
    """Добавляет ящик и возвращает его идентификатор.

    Первый ящик сразу становится основным: проверке почты нужен один ящик,
    и порталу не приходится просить выбрать его отдельной кнопкой.
    """
    records = _read_records()
    record = _build_record(
        host=host,
        port=port,
        login=login,
        password=password,
        folder_kind=folder_kind,
        folder=folder,
        sender_filter=sender_filter,
    )
    record["id"] = uuid4().hex[:12]
    record["is_active"] = not records
    records.append(record)
    _write_records(records)
    return str(record["id"])


def update_account(
    account_id: str,
    *,
    host: str,
    port: int | str,
    login: str,
    password: str,
    folder_kind: str = FOLDER_INBOX,
    folder: str = "",
    sender_filter: str = DEFAULT_SENDER_FILTER,
) -> bool:
    """Сохраняет правку ящика; пустой пароль оставляет прежний.

    Пароль не показывается в форме, поэтому пустое поле означает «не менять»:
    иначе сохранение любых других правок стирало бы пароль.
    """
    records = _read_records()
    for record in records:
        if _text(record.get("id"), 32) != account_id:
            continue
        updated = _build_record(
            host=host,
            port=port,
            login=login,
            password=password,
            folder_kind=folder_kind,
            folder=folder,
            sender_filter=sender_filter,
        )
        if not updated["password"]:
            updated["password"] = str(record.get("password") or "")
        record.update(updated)
        _write_records(records)
        return True
    return False


def delete_account(account_id: str) -> bool:
    """Удаляет ящик; если он был основным, основным становится первый оставшийся."""
    records = _read_records()
    remaining = [
        item for item in records if _text(item.get("id"), 32) != account_id
    ]
    if len(remaining) == len(records):
        return False
    if remaining and not any(
        _flag(item.get("is_active"), default=False) for item in remaining
    ):
        remaining[0] = {**remaining[0], "is_active": True}
    _write_records(remaining)
    return True


def set_active(account_id: str) -> bool:
    """Делает ящик основным: его будет читать проверка почты."""
    records = _read_records()
    found = False
    for record in records:
        is_target = _text(record.get("id"), 32) == account_id
        record["is_active"] = is_target
        found = found or is_target
    if not found:
        return False
    _write_records(records)
    return True


def processing_settings() -> MailProcessingSettings:
    """Общие настройки обработки ответов — раздел ``settings`` файла.

    Пока раздела нет (файл сохранён до появления блока «Обработка ответов»),
    значения берутся из основного ящика: галки, снятые в форме ящика, продолжают
    действовать. Автопроверка при этом смотрит на MAIL_POLL_INTERVAL_MINUTES
    из mail.env: нулевой интервал её выключает, как и раньше.
    """
    data = _read_document()
    stored = data.get("settings")
    if isinstance(stored, dict):
        auto_link = _flag(stored.get("auto_link"), default=True)
        return MailProcessingSettings(
            auto_link=auto_link,
            auto_copy_to_case=(
                _flag(stored.get("auto_copy_to_case"), default=True) and auto_link
            ),
            rename_archive_members=_flag(
                stored.get("rename_archive_members"), default=False
            ),
            auto_check=_flag(stored.get("auto_check"), default=True),
            auto_check_minutes=_minutes(stored.get("auto_check_minutes")),
        )

    records = _records_from(data)
    legacy = next(
        (
            item
            for item in records
            if _flag(item.get("is_active"), default=False)
        ),
        records[0] if records else None,
    )
    auto_link = _flag(legacy.get("auto_link"), default=True) if legacy else True
    env_minutes = get_settings().MAIL_POLL_INTERVAL_MINUTES
    return MailProcessingSettings(
        auto_link=auto_link,
        auto_copy_to_case=(
            (_flag(legacy.get("auto_copy_to_case"), default=True) if legacy else True)
            and auto_link
        ),
        rename_archive_members=False,
        auto_check=env_minutes > 0,
        auto_check_minutes=(
            _minutes(env_minutes) if env_minutes > 0 else DEFAULT_POLL_MINUTES
        ),
    )


def save_processing_settings(
    *,
    auto_link: bool,
    auto_copy_to_case: bool,
    rename_archive_members: bool,
    auto_check: bool,
    auto_check_minutes: int | str,
) -> MailProcessingSettings:
    """Сохраняет общие настройки обработки ответов в раздел ``settings``.

    «Скачивать файл ответа в папку дела» без автопривязки не сохраняется:
    пока ответ не связывается с делом автоматически, класть архив в папку дела
    некуда. Минуты вне допустимых пределов заменяются значением по умолчанию.
    """
    data = _read_document()
    data["settings"] = {
        "auto_link": bool(auto_link),
        "auto_copy_to_case": bool(auto_copy_to_case) and bool(auto_link),
        "rename_archive_members": bool(rename_archive_members),
        "auto_check": bool(auto_check),
        "auto_check_minutes": _minutes(auto_check_minutes),
    }
    _write_document(data)
    return processing_settings()


def seed_from_env() -> str | None:
    """Сохраняет ящик из mail.env, чтобы настройки можно было править в портале.

    None — mail.env не заполнен: переносить нечего. Если такой ящик уже есть,
    возвращается его идентификатор, дубль не создаётся.
    """
    if not env_available():
        return None
    account = _env_account()
    for record in _read_records():
        if (
            _text(record.get("login"), MAX_LOGIN_LEN) == account.login
            and _text(record.get("host"), MAX_HOST_LEN) == account.host
        ):
            return _text(record.get("id"), 32) or None
    return add_account(
        host=account.host,
        port=account.port,
        login=account.login,
        password=account.password,
        folder_kind=account.folder_kind,
        folder=account.folder,
        sender_filter=account.sender_filter,
    )


def autolink_enabled() -> bool:
    """Включена ли автоматическая привязка ответов (общая настройка раздела)."""
    return processing_settings().auto_link


