"""Приём ZIP/XML из почтового ящика Росреестра по IMAP.

Ящик и папка приходят параметром ``Mailbox``: их берёт из своих настроек
сервис раздела (сохранённый ящик или, пока его нет, значения MAIL_* из
mail.env). Читаются только непрочитанные письма. Если в настройках заполнено
поле «Проверять письма от адресата», поиск идёт с критерием ``FROM``, а
заголовок ``From`` проверяется ещё раз перед импортом: письма других
адресатов остаются непрочитанными и в раздел не попадают. Росреестр присылает
документы двумя способами:
вложением ``.zip``/``.xml`` или ссылкой ``lk.rosreestr.ru/filestorage/
download?token=…`` в HTML-письме. Вложения забираются из письма, ссылки
скачиваются отдельным запросом. После успешной обработки письмо помечается
прочитанным, поэтому повторная проверка не приносит те же документы. Если
скачать ссылку не удалось, письмо остаётся непрочитанным и будет повторено
при следующей проверке. Дополнительная защита — уникальный ``message_id``
в таблице ответов: одно письмо не импортируется дважды, даже если отметка
не сохранилась. Повтор узнаётся и по содержимому: отпечатки скачанных файлов
(``rosreestr_fingerprint``) приходят из истории — Росреестр выдаёт на один
ответ новую ссылку, поэтому сравнение только по адресу дубль не ловит.

Сервер Росреестра отдаёт файл только браузерному клиенту: Python-клиенты
(OpenSSL) получают ``tlsv1 alert decode error``, а ``curl`` без браузерного
User-Agent — ``403``. Поэтому на Windows ссылка скачивается системным
``curl.exe`` (Schannel) с заголовками браузера, а ``httpx`` остаётся
резервным вариантом для других платформ.

Имя папки может быть на русском языке: ``imaplib`` отправляет строковые
аргументы команд как ASCII, поэтому имя кодируется в modified UTF-7 (RFC 3501,
раздел 5.1.3) — так же, как его передают почтовые программы. Если сервер
отвечает на UTF-7 отказом (так ведёт себя ``imap.mail.ru``), папка выбирается
повторно именем в UTF-8: байтовый аргумент ``imaplib`` не перекодирует.

Подписи ``.sig`` и PDF не скачиваются. Размер файла ограничен теми же
64 МиБ, что и в правилах Росреестра. Пароль и содержимое писем в журнал
не попадают.

Страница настроек проверяет папку при сохранении ящика: ``check_mailbox``
входит в ящик и открывает папку только на чтение, поэтому проверка не
помечает письма прочитанными, а причина отказа показывается в разделе.
"""
from __future__ import annotations

import base64
import email
import imaplib
import logging
import re
import shutil
import ssl
import subprocess
import tempfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from email.header import decode_header
from email.message import Message
from email.utils import parseaddr, parsedate_to_datetime
from html import unescape
from pathlib import Path
from urllib.parse import urlparse

from app.adapters.rosreestr_fingerprint import (
    ArchiveFingerprint,
    describe_archive,
    history_hashes,
    is_duplicate,
    make_record,
)
from app.adapters.rosreestr_parser import (
    PDF_FILE_PREFIX,
    ParseError,
    ParsedDocument,
    parse_attachment,
    pdf_document,
)
from app.adapters.rosreestr_rules import (
    DOC_TYPE_EXTRACT,
    DOC_TYPE_PERSON_RIGHTS,
    DOC_TYPE_RIGHTS_EXTRACT,
    strip_address_prefix,
)
from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Лимит вложения: как у файла правил Росреестра
MAX_ATTACHMENT_BYTES = 64 * 1024 * 1024
# Расширения, которые принимает раздел
ALLOWED_SUFFIXES = (".zip", ".xml")
# Тайм-аут соединения с IMAP-сервером, секунды
IMAP_TIMEOUT = 30
# Тайм-аут проверки доступа из настроек: страница ждёт ответ, поэтому короче
MAIL_CHECK_TIMEOUT = 15
# Тайм-аут скачивания файла по ссылке, секунды
DOWNLOAD_TIMEOUT = 120
# Больше ссылок в одном письме не скачивается: защита от рассылки
MAX_LINKS_PER_MESSAGE = 10
# Хост и путь ссылок Росреестра: чужие адреса из письма не скачиваются
DOWNLOAD_HOST = "lk.rosreestr.ru"
DOWNLOAD_PATH = "/filestorage/download"
# Браузерные заголовки: без них сервер Росреестра отвечает 403
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
BROWSER_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
}
# Такие имена Росреестр отдаёт всем архивам: заменяются темой письма
GENERIC_FILE_NAMES = {"result.zip", "result.xml", "download", "file", "document"}
# Номер обращения в теле письма: «КУВД-001/2026-87129860»
KUV_RE = re.compile(r"КУВД[-\s]?\d{3}/\d{4}-\d+", re.IGNORECASE)
# Темы писем-уведомлений Росреестра: документов в них нет, поэтому письмо
# только помечается прочитанным — ссылки не ищутся и файлы не скачиваются
NOTIFICATION_SUBJECTS = (
    # Фраза без хвоста: подходит «…о приеме запроса», «…о приеме заявления»,
    # «…о приеме документов» — тема сравнивается по вхождению
    "Уведомление о приеме",
    "Уведомление об изменении плановой даты",
)
# Длина имени файла: расширение должно сохраниться при обрезке
MAX_FILE_NAME_LEN = 180
URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
FORBIDDEN_NAME_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


class MailError(Exception):
    """Почту не удалось проверить; текст показывается сотруднику."""


class DownloadError(Exception):
    """Документ по ссылке не скачан; ошибка показывается и повторяется."""


@dataclass(frozen=True)
class Mailbox:
    """Ящик для проверки почты: сервер, логин, пароль и папка с письмами.

    Значения приходят из настроек портала (``services/mail_settings``);
    адаптер не знает, откуда они взялись, и не читает файлы настроек сам.

    ``sender_filter`` — адрес из поля «Проверять письма от адресата»: пока
    строка заполнена, читаются только письма этого отправителя. Пустая
    строка (значение по умолчанию) — читаются все письма в папке.
    """

    host: str
    port: int
    user: str
    password: str
    folder: str = "INBOX"
    sender_filter: str = ""

    @property
    def configured(self) -> bool:
        """Заполнены ли сервер, логин и пароль — без них подключаться некуда."""
        return bool(self.host and self.user and self.password)


@dataclass(frozen=True)
class MailAttachment:
    """Вложение письма, готовое к разбору и сохранению.

    ``identity_hashes`` — отпечатки содержимого файла, уже посчитанные при
    проверке почты (``rosreestr_fingerprint.describe_archive``): сервис
    сохраняет их за импортированным ответом, чтобы не считать тот же
    отпечаток второй раз. Пустой кортеж — сервис посчитает сам (ручная
    загрузка файла).
    """

    message_id: str
    subject: str
    sender: str
    received_at: datetime
    file_name: str
    data: bytes
    identity_hashes: tuple[str, ...] = ()


@dataclass(frozen=True)
class MailFetchResult:
    """Итог проверки почты: вложения, число писем и предупреждения."""

    attachments: tuple[MailAttachment, ...] = ()
    scanned: int = 0
    errors: tuple[str, ...] = ()
    configured: bool = True
    # Ссылки, скачанные по полностью обработанным письмам: сервис сохраняет
    # их в истории, чтобы следующие письма с той же ссылкой не качали файл
    used_links: tuple[str, ...] = ()
    # Записи о скачанных файлах для истории (последние десять): сервис
    # сохраняет их, чтобы письмо с тем же документом по другой ссылке не
    # импортировало его повторно
    used_files: tuple[dict[str, object], ...] = ()
    # Письма-дубли и файлы, пропущенные из-за уже использованной ссылки или
    # уже скачанного документа
    duplicates: int = 0


@dataclass(frozen=True)
class MailFolderStatus:
    """Итог проверки доступа: папка открыта, писем в ней столько-то."""

    folder: str
    messages: int = 0


def _decode_header(value: str | None) -> str:
    """Декодирует MIME-заголовок (кириллица в письмах Росреестра)."""
    if not value:
        return ""
    parts: list[str] = []
    for chunk, charset in decode_header(value):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            parts.append(chunk)
    return " ".join("".join(parts).split())


def _attachment_name(part: Message) -> str:
    """Имя вложения из заголовка Content-Disposition."""
    return _decode_header(part.get_filename()).strip()


def _search_from(sender_filter: str) -> str:
    """Значение критерия ``FROM``: адрес в кавычках, без кавычек внутри.

    ``MailAccountInput`` кавычку в адресе запрещает, но ящик может прийти
    и из кода: команда IMAP не должна развалиться на лишней кавычке.
    """
    return '"' + sender_filter.replace('"', "").strip() + '"'


def _sender_matches(sender: str, sender_filter: str) -> bool:
    """Письмо от адреса из настроек: сравнение адресов без учёта регистра.

    Сервер уже отбирает письма критерием ``FROM``, но заголовок проверяется
    ещё раз: так фильтр не зависит от того, насколько буквально сервер понял
    критерий, и в раздел не попадёт письмо другого адресата.
    ``sender_filter`` пустой — подходит любое письмо.
    """
    target = sender_filter.strip().casefold()
    if not target:
        return True
    address = parseaddr(sender)[1].strip().casefold()
    if address:
        return address == target
    # Заголовок без разбираемого адреса (тестовое письмо) — сравнение по тексту
    return target in sender.casefold()


def _is_notification(subject: str) -> bool:
    """Письмо-уведомление Росреестра: обрабатывать его не нужно.

    Тема сравнивается без учёта регистра по вхождению: номер обращения и
    другие слова могут стоять вокруг текста уведомления.
    """
    lowered = (subject or "").casefold()
    return any(
        fragment.casefold() in lowered for fragment in NOTIFICATION_SUBJECTS
    )


def _received_at(message: Message) -> datetime:
    """Дата письма в UTC; без заголовка Date — текущее время."""
    raw = message.get("Date")
    if raw:
        try:
            value = parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            value = None
        if value is not None:
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc)
    return datetime.now(timezone.utc)


def _message_key(message: Message, folder: str, uid: str) -> str:
    """Идентификатор письма: Message-ID или папка/UID."""
    message_id = (message.get("Message-ID") or "").strip()
    return message_id or f"{folder}/{uid}"


def _body_text(message: Message) -> str:
    """Текст письма (plain и html): из него берутся ссылки на документы."""
    chunks: list[str] = []
    for part in message.walk():
        if part.get_content_maintype() == "multipart":
            continue
        if part.get_content_type() not in ("text/plain", "text/html"):
            continue
        payload = part.get_payload(decode=True)
        if not payload:
            continue
        charset = part.get_content_charset() or "utf-8"
        try:
            chunks.append(payload.decode(charset, errors="replace"))
        except LookupError:
            chunks.append(payload.decode("utf-8", errors="replace"))
    return "\n".join(chunks)


def _allowed_link(url: str) -> bool:
    """Ссылка ведёт на файловое хранилище Росреестра (защита от SSRF)."""
    parsed = urlparse(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname == DOWNLOAD_HOST
        and parsed.path.startswith(DOWNLOAD_PATH)
    )


def _collect_links(message: Message) -> list[str]:
    """Ссылки на документы: только хранилище Росреестра, без повторов."""
    links: list[str] = []
    for raw in URL_RE.findall(unescape(_body_text(message))):
        url = raw.rstrip(").,;\"'")
        if url not in links and _allowed_link(url):
            links.append(url)
    return links[:MAX_LINKS_PER_MESSAGE]


def _disposition_name(disposition: str | None) -> str:
    """Имя файла из заголовка Content-Disposition (включая filename*)."""
    if not disposition:
        return ""
    message = email.message_from_string(
        f"Content-Disposition: {disposition}\n\n"
    )
    return (message.get_filename() or "").strip()


def _sanitize_name(value: str) -> str:
    """Имя файла без запрещённых символов и фразы об ориентире.

    Пробелы сжимаются, служебная фраза об ориентире вырезается
    (``rosreestr_rules.strip_address_prefix``), запрещённые в Windows
    символы заменяются на «-», длина ограничена 180 символами.
    """
    text = strip_address_prefix(" ".join((value or "").split()))
    cleaned = FORBIDDEN_NAME_CHARS.sub("-", text)
    return cleaned.strip(" .-")[:180]


# Адрес в имени файла: страну не пишем, «Республика» сокращаем до «Респ.»
# («Российская Федерация, Республика Башкортостан, г.о. …» →
# «Респ.Башкортостан, г.о. …»).
COUNTRY_IN_ADDRESS_RE = re.compile(
    r"Российская\s+Федерация\s*[,;]?\s*", re.IGNORECASE
)
REPUBLIC_IN_ADDRESS_RE = re.compile(r"Республика\s+", re.IGNORECASE)


def _short_address(value: str) -> str:
    """Адрес для имени файла: без фразы об ориентире и «Российская Федерация».

    «Республика» заменяется на «Респ.» без пробела после точки.
    """
    text = strip_address_prefix(value or "")
    text = COUNTRY_IN_ADDRESS_RE.sub("", text)
    text = REPUBLIC_IN_ADDRESS_RE.sub("Респ.", text)
    return text.strip(" ,;")


def _issued_on(parsed: ParsedDocument, received_at: datetime | None) -> str:
    """Дата в имени файла: дата выдачи из имени XML, иначе дата получения."""
    if parsed.document_date is not None:
        return parsed.document_date.isoformat()
    return (received_at or datetime.now(timezone.utc)).date().isoformat()


def _typed_head(doc_type: str, issued_on: str) -> str:
    """Начало имени файла: ``<тип>_<дата>`` или ``<тип без «:»>-<дата>``.

    Внутренний ключ нового формата выписки после регистрации оканчивается
    на «:» («Выписка после регистрации:»). Двоеточие в именах файлов Windows
    запрещено, поэтому в имени файла тип пишется без него, а дата
    отделяется дефисом: «Выписка после регистрации-2026-12-16».
    """
    if doc_type.endswith(":"):
        return f"{doc_type[:-1]}-{issued_on}"
    return f"{doc_type}_{issued_on}"


# Как тип пишется в начале имени файла при скачивании, если отличается
# от внутреннего ключа: «Выписка рег. прав.» → «Выписка о правах»,
# «Выписка» (выписка из ЕГРН об объекте) → «Выписка об объекте».
DOWNLOAD_TITLES: dict[str, str] = {
    DOC_TYPE_EXTRACT: "Выписка об объекте",
    DOC_TYPE_RIGHTS_EXTRACT: "Выписка о правах",
}

# Тип объекта в имени файла при скачивании пишется короче, чем на экране и
# в БД: «Земельный участок» → «Зем.участок» (без пробела после точки).
DOWNLOAD_OBJECT_TYPES: dict[str, str] = {
    "Земельный участок": "Зем.участок",
}


def _download_head(doc_type: str, issued_on: str) -> str:
    """Начало имени файла при скачивании: особый заголовок типа и дата.

    У «Выписки рег. прав.» вместо внутреннего ключа пишется «Выписка о правах»,
    у «Выписки» — «Выписка об объекте»; дата — через пробел. Остальные типы —
    как в :func:`_typed_head`.
    """
    title = DOWNLOAD_TITLES.get(doc_type)
    if title:
        return f"{title} {issued_on}"
    return _typed_head(doc_type, issued_on)


def _template_file_name(data: bytes, received_at: datetime | None) -> str:
    """Имя по шаблону правил: ``<тип>_<дата ISO>_<объект>`` без расширения.

    Тип документа определяется по XML внутри ZIP (раздел 11
    ``rosreestr_rules.md``), поэтому имя не зависит от темы письма. В хвосте —
    тип и адрес первого объекта, а для справки о правах отдельного лица — ФИО,
    как в примерах правил. Пустая строка — содержимое не разобрать или нет
    объекта для имени: тогда используется прежний запасной вариант.
    """
    try:
        parsed = parse_attachment("response", data)
    except ParseError:
        return ""
    if parsed.doc_type is None:
        return ""
    issued_on = _issued_on(parsed, received_at)
    if parsed.doc_type == DOC_TYPE_PERSON_RIGHTS:
        tail = (parsed.person_fio or "").strip()
    elif parsed.properties:
        first = parsed.properties[0]
        tail = "_".join(
            part
            for part in (first.object_type, _short_address(first.address))
            if part
        )
    else:
        tail = ""
    if not tail:
        return ""
    return f"{_typed_head(parsed.doc_type, issued_on)}_{tail}"


def short_download_name(data: bytes, received_at: datetime | None = None) -> str:
    """Короткое имя файла при скачивании: ``<тип>_<дата>_<объект>_<адрес>.zip``.

    Экранные имена не меняются: короткое имя строится в момент скачивания,
    поэтому уже сохранённые ответы получают его без переименования в БД.
    Адрес — улица, дом и квартира из структурированного адреса XML
    («ул. Ленина, 30-20»); без квартиры — «улица, дом». Список квартир
    («кв. 1, 2, 3…») в дефисный формат не укладывается — остаётся как в XML.
    У типа с «:» в конце дата отделена дефисом (см. :func:`_typed_head`).
    У «Выписки рег. прав.» вместо ключа типа пишется «Выписка о правах»,
    у «Выписки» — «Выписка об объекте». Тип объекта «Земельный участок»
    сокращается до «Зем.участок» (см. :data:`DOWNLOAD_OBJECT_TYPES`):
    ``Выписка о правах 2026-12-18_Зем.участок_ул. Ягодная, з-у 1.zip``.

    Пустая строка — имя менять не нужно: справка о правах отдельного лица
    (в имени ФИО, как при импорте), тип не определён или в XML нет улицы (садовые
    товарищества, адрес по ориентиру). Тогда маршрут скачивания отдаёт имя,
    сохранённое при импорте. Архив без XML (только печатная форма PDF)
    называется по печатной форме: ``Документ_<дата> <имя PDF>.zip``.
    """
    try:
        parsed = parse_attachment("response", data)
    except ParseError:
        return _pdf_download_name(data)
    if parsed.doc_type is None or parsed.doc_type == DOC_TYPE_PERSON_RIGHTS:
        return ""
    if not parsed.properties:
        return ""
    first = parsed.properties[0]
    if not first.object_type or not first.address_short:
        return ""
    object_type = DOWNLOAD_OBJECT_TYPES.get(first.object_type, first.object_type)
    candidate = (
        f"{_download_head(parsed.doc_type, _issued_on(parsed, received_at))}_"
        f"{object_type}_{first.address_short}"
    )
    return _finalize_name(candidate, data)


def _pdf_download_name(data: bytes) -> str:
    """Имя архива без XML: ``Документ_<дата> <имя PDF>.zip``.

    Дата — создание записи PDF в архиве (свойства «Создан»). Нет PDF или
    даты — пустая строка: маршрут скачивания оставит сохранённое имя.
    """
    print_form = pdf_document(data)
    if print_form is None or print_form.archive_date is None:
        return ""
    candidate = (
        f"{PDF_FILE_PREFIX}_{print_form.archive_date.isoformat()} "
        f"{print_form.name}"
    )
    return _finalize_name(candidate, data)


def _finalize_name(candidate: str, data: bytes) -> str:
    """Имя файла по правилам: запрещённые символы, расширение и лимит длины."""
    suffix = ".zip" if data[:2] == b"PK" else ".xml"
    # Запрещённые символы (в т.ч. «/» в номере КУВД) заменяются заранее,
    # а имя с точками не должно потерять часть после «.»
    name = Path(_sanitize_name(candidate)).name
    if name.lower().endswith(ALLOWED_SUFFIXES):
        stem, extension = name[: name.rfind(".")], name[name.rfind(".") :]
    else:
        stem, extension = name, suffix
    # Обрезка не должна съедать расширение: оно дописывается после неё
    stem = _sanitize_name(stem)[: MAX_FILE_NAME_LEN - len(extension)]
    return f"{stem}{extension}" if stem else f"response{suffix}"


def _download_file_name(
    disposition: str | None,
    subject: str,
    body: str,
    data: bytes,
    received_at: datetime | None = None,
) -> str:
    """Имя скачанного файла по правилам Росреестра или по письму.

    Основной источник — шаблон раздела 11 ``rosreestr_rules.md``:
    ``<тип документа>_<дата ISO>_<объект>.zip``. Тип виден только после
    разбора XML, поэтому общее ``result.zip`` больше не используется.
    Если содержимое не разбирается, остаются прежние источники:
    ``Content-Disposition``, иначе тема письма и номер обращения (КУВД).
    """
    candidate = _template_file_name(data, received_at)
    if not candidate:
        candidate = _decode_header(_disposition_name(disposition)).strip()
        if not candidate or candidate.lower() in GENERIC_FILE_NAMES:
            candidate = (subject or "").strip() or "Ответ Росреестра"
            match = KUV_RE.search(body or "")
            if match and match.group(0).lower() not in candidate.lower():
                candidate = f"{candidate} № {match.group(0)}"
    return _finalize_name(candidate, data)


def rename_by_rules(data: bytes, received_at: datetime | None = None) -> str:
    """Имя файла по правилам раздела 11 для документа без письма.

    Загруженный вручную ZIP/XML называется так же, как файл, скачанный
    по ссылке из письма: тип документа, дата выдачи и объект берутся
    из XML внутри архива. Темы письма и ``Content-Disposition`` у загрузки
    нет, поэтому неразборчивое содержимое получает общее имя
    «Ответ Росреестра».
    """
    return _download_file_name(None, "", "", data, received_at)


def _header_value(path: Path, name: str) -> str | None:
    """Заголовок из файла --dump-header: берётся ответ после редиректов."""
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    block = raw.replace(b"\r\n", b"\n").split(b"\n\n")[-1]
    message = email.message_from_bytes(block)
    return message.get(name)


def _download_with_curl(curl: str, url: str) -> tuple[bytes, str | None]:
    """Скачивание системным curl: байты файла и Content-Disposition.

    URL передаётся через stdin (``--config -``), чтобы токен не попадал
    в список процессов. Системный curl на Windows использует Schannel и
    принимает TLS сервера Росреестра, в отличие от OpenSSL в Python.
    """
    with tempfile.TemporaryDirectory(prefix="rosreestr-mail-") as folder:
        body_path = Path(folder) / "body.bin"
        headers_path = Path(folder) / "headers.txt"
        command = [
            curl,
            "--silent",
            "--show-error",
            "--location",
            "--max-redirs",
            "5",
            "--max-time",
            str(DOWNLOAD_TIMEOUT),
            "--max-filesize",
            str(MAX_ATTACHMENT_BYTES),
            "--user-agent",
            BROWSER_USER_AGENT,
        ]
        for header, value in BROWSER_HEADERS.items():
            command.extend(["--header", f"{header}: {value}"])
        command.extend(
            [
                "--dump-header",
                str(headers_path),
                "--output",
                str(body_path),
                "--write-out",
                "%{http_code}",
                "--config",
                "-",
            ]
        )
        if '"' in url or "\n" in url:
            raise DownloadError("ссылка содержит недопустимые символы")
        try:
            completed = subprocess.run(
                command,
                input=f'url = "{url}"\n'.encode("utf-8"),
                capture_output=True,
                timeout=DOWNLOAD_TIMEOUT + 30,
                check=False,
                # pythonw (настольная сборка) не должен показывать окно curl
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise DownloadError(f"curl не запустился: {exc}") from exc
        if completed.returncode != 0:
            detail = completed.stderr.decode("utf-8", "replace").strip()[:200]
            raise DownloadError(
                detail or f"curl завершился с кодом {completed.returncode}"
            )
        status = completed.stdout.decode("utf-8", "replace").strip()
        if status != "200":
            raise DownloadError(f"сервер ответил HTTP {status or '?'}")
        if not body_path.is_file():
            raise DownloadError("curl не сохранил файл")
        return body_path.read_bytes(), _header_value(
            headers_path, "Content-Disposition"
        )


def _download_with_httpx(url: str) -> tuple[bytes, str | None]:
    """Резервное скачивание httpx (на lk.rosreestr.ru обычно блокируется TLS)."""
    try:
        import httpx
    except ImportError as exc:  # httpx есть в requirements, но не обязателен
        raise DownloadError("нет ни curl, ни httpx для скачивания") from exc
    try:
        with httpx.Client(
            timeout=DOWNLOAD_TIMEOUT,
            follow_redirects=True,
            headers={"User-Agent": BROWSER_USER_AGENT, **BROWSER_HEADERS},
        ) as client:
            response = client.get(url)
    except httpx.HTTPError as exc:
        raise DownloadError(f"нет связи с сервером: {exc}") from exc
    if response.status_code != 200:
        raise DownloadError(f"сервер ответил HTTP {response.status_code}")
    return response.content, response.headers.get("content-disposition")


def _download_link(
    url: str,
    subject: str,
    body: str,
    received_at: datetime | None = None,
) -> tuple[str, bytes]:
    """Скачивает документ по ссылке из письма и даёт файлу понятное имя."""
    curl = shutil.which("curl")
    if curl:
        data, disposition = _download_with_curl(curl, url)
    else:
        data, disposition = _download_with_httpx(url)
    if not data:
        raise DownloadError("сервер вернул пустой файл")
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise DownloadError(
            f"файл больше {MAX_ATTACHMENT_BYTES} байт ({len(data)})"
        )
    if data[:2] != b"PK" and data.lstrip()[:1] != b"<":
        raise DownloadError(
            "сервер вернул не ZIP/XML (возможно, страницу блокировки)"
        )
    file_name = _download_file_name(
        disposition, subject, body, data, received_at
    )
    logger.info("Скачан документ по ссылке: %s, %d байт", file_name, len(data))
    return file_name, data


def _collect_attachments(
    message: Message,
) -> tuple[list[tuple[str, bytes]], list[str]]:
    """Вложения письма: пары (имя, байты) и предупреждения по размеру."""
    attachments: list[tuple[str, bytes]] = []
    errors: list[str] = []
    for part in message.walk():
        if part.get_content_maintype() == "multipart":
            continue
        file_name = _attachment_name(part)
        if not file_name or not file_name.lower().endswith(ALLOWED_SUFFIXES):
            continue
        payload = part.get_payload(decode=True)
        if not payload:
            continue
        if len(payload) > MAX_ATTACHMENT_BYTES:
            errors.append(
                f"вложение «{file_name}» пропущено: "
                f"размер {len(payload)} байт больше {MAX_ATTACHMENT_BYTES}"
            )
            continue
        attachments.append((file_name, payload))
    return attachments, errors


def _mailbox_from_settings() -> Mailbox:
    """Ящик из mail.env: так адаптер работает без сохранённых настроек портала.

    Фильтр адресата здесь не задаётся: его берут из настроек портала
    (``services/mail_settings``), а прямой вызов адаптера читает все письма.
    """
    settings = get_settings()
    return Mailbox(
        host=settings.MAIL_HOST or "",
        port=settings.MAIL_PORT,
        user=settings.MAIL_USER or "",
        password=settings.MAIL_PASSWORD or "",
        folder=(settings.MAIL_FOLDER or "").strip() or "INBOX",
    )


def _modified_utf7(value: str) -> str:
    """Имя папки в modified UTF-7 — так IMAP передаёт не-ASCII имена.

    ``imaplib`` кодирует аргументы команд как ASCII (``self._encoding``), поэтому
    русское имя папки роняло проверку почты с ``UnicodeEncodeError``. RFC 3501,
    раздел 5.1.3 предписывает передавать такие имена в modified UTF-7: не-ASCII
    текст кодируется в UTF-16BE, затем в base64 без padding, где «/» заменён
    на «,», и заключается в группу «&…-».
    Печатный ASCII остаётся как есть, кроме «&» — он пишется как «&-».
    """
    chunks: list[str] = []
    buffered: list[str] = []

    def flush() -> None:
        """Дописывает накопленный не-ASCII текст одной группой ``&…-``."""
        if not buffered:
            return
        raw = "".join(buffered).encode("utf-16-be")
        encoded = base64.b64encode(raw).decode("ascii").rstrip("=")
        chunks.append(f"&{encoded.replace('/', ',')}-")
        buffered.clear()

    for char in value:
        if 0x20 <= ord(char) <= 0x7E:
            flush()
            chunks.append("&-" if char == "&" else char)
        else:
            buffered.append(char)
    flush()
    return "".join(chunks)


def _folder_candidates(folder: str) -> tuple[str | bytes, ...]:
    """Имена папки для команды ``SELECT`` — по порядку попыток.

    Сначала modified UTF-7 в кавычках: так имя передают почтовые программы и
    этого ждут Gmail, Яндекс и Dovecot (RFC 3501, §5.1.3). Некоторые серверы
    (проверено на ``imap.mail.ru``) отвечают на UTF-7 ``NO [NONEXISTENT]``,
    хотя в ``LIST`` имя приходит именно в UTF-7, и открывают папку, только
    если имя передано байтами UTF-8. Поэтому второй вариант — UTF-8: ``imaplib``
    пропускает байтовые аргументы без кодирования, а страница настроек хранит
    читаемое русское имя.

    Кавычки нужны в обоих случаях: имя может содержать пробелы и разделитель
    вложенности («Работа/Rosreestr»). Символа ``"`` в имени нет — его запрещает
    ``MailAccountInput``.
    """
    utf7 = f'"{_modified_utf7(folder)}"'
    if folder.isascii():
        return (utf7,)
    return (utf7, b'"' + folder.encode("utf-8") + b'"')


def _folder_count(data: object) -> int:
    """Число писем из ответа ``SELECT`` (``EXISTS``); 0 — сервер его не прислал.

    ``imaplib`` отдаёт счётчик первым элементом списка байтами:
    ``[b'420']``. Неожидаемый ответ не мешает проверке: папка открыта,
    просто писем в ней 0.
    """
    if not data:
        return 0
    first = data[0] if isinstance(data, (list, tuple)) else data
    if isinstance(first, bytes):
        first = first.decode("ascii", errors="ignore")
    try:
        return max(int(str(first).strip() or 0), 0)
    except ValueError:
        return 0


def _select_folder(
    client: imaplib.IMAP4_SSL, folder: str, *, readonly: bool = False
) -> int:
    """Открывает папку с письмами: UTF-7, при отказе сервера — UTF-8.

    Возвращает число писем в папке. ``readonly`` — проверка доступа из
    настроек: папка открывается без права менять отметки писем.

    Ошибка ``MailError`` — только когда сервер не принял ни одного варианта:
    тогда папки в ящике действительно нет.
    """
    for name in _folder_candidates(folder):
        status, data = client.select(name, readonly=readonly)
        if status == "OK":
            return _folder_count(data)
    raise MailError(f"папка «{folder}» недоступна в почтовом ящике")


def check_mailbox(mailbox: Mailbox) -> MailFolderStatus:
    """Проверяет, что ящик открывается и указанная папка в нём доступна.

    Блокирующая функция: страница настроек вызывает её в пуле потоков.
    Ничего не скачивает и не меняет: папка открывается только на чтение,
    поэтому проверка не помечает письма прочитанными.

    ``MailError`` — войти не удалось, сервер не отвечает или папки нет.
    Текст видит нотариус в настройках, поэтому он объясняет причину и не
    содержит пароля; в подсказке про пароль приложения — частая причина
    отказа у Gmail и Яндекса.
    """
    if not mailbox.configured:
        raise MailError(
            "не хватает данных для подключения: укажите сервер, логин и пароль"
        )

    client: imaplib.IMAP4_SSL | None = None
    messages = 0
    try:
        client = imaplib.IMAP4_SSL(
            mailbox.host, mailbox.port, timeout=MAIL_CHECK_TIMEOUT
        )
        try:
            client.login(mailbox.user, mailbox.password)
        except imaplib.IMAP4.error as exc:
            raise MailError(
                f"не удалось войти в ящик {mailbox.user}: проверьте логин "
                "и пароль (для Gmail и Яндекса может понадобиться пароль "
                "приложения)"
            ) from exc
        try:
            messages = _select_folder(client, mailbox.folder, readonly=True)
        except imaplib.IMAP4.error as exc:
            raise MailError(
                f"не удалось открыть папку «{mailbox.folder}» на сервере "
                f"{mailbox.host}: {exc}"
            ) from exc
    except (imaplib.IMAP4.error, OSError, ssl.SSLError, UnicodeError) as exc:
        raise MailError(
            f"сервер {mailbox.host}:{mailbox.port} не отвечает: {exc}"
        ) from exc
    finally:
        if client is not None:
            try:
                client.logout()
            except (imaplib.IMAP4.error, OSError):
                pass
    return MailFolderStatus(folder=mailbox.folder, messages=messages)


def fetch_attachments(
    mailbox: Mailbox | None = None,
    recent_links: Iterable[str] = (),
    recent_files: Iterable[Mapping[str, object]] = (),
    known_hashes: Iterable[str] = (),
) -> MailFetchResult:
    """Читает непрочитанные письма: вложения и документы по ссылкам.

    Блокирующая функция: сервис вызывает её в пуле потоков. ``mailbox`` —
    ящик из настроек портала; без него берутся значения MAIL_* из mail.env.
    Если у ящика заполнен ``sender_filter``, читаются только письма этого
    адресата: список непрочитанных запрашивается с критерием ``FROM``, а
    заголовок ``From`` проверяется повторно — письма других адресатов
    остаются непрочитанными и в импорт не попадают.
    Письма-уведомления («Уведомление о приеме …», «Уведомление об
    изменении плановой даты») не обрабатываются: они только помечаются
    прочитанными, ссылки в них не ищутся и файлы не скачиваются.
    ``recent_links`` — ссылки, уже скачанные по прежним письмам. Письмо,
    в котором встретилась такая ссылка, тоже только помечается прочитанным
    и не импортируется: документ по этой ссылке уже в разделе, а повторное
    скачивание дало бы дубль. Ссылки письма, обработанного полностью,
    возвращаются в ``used_links`` — сервис сохраняет их в истории.
    ``recent_files`` — история скачанных файлов (отпечатки содержимого), а
    ``known_hashes`` — отпечатки всех импортированных ответов из базы
    (``rosreestr_response_hashes``): они сравниваются на равных с историей,
    поэтому дубль ловится и тогда, когда файл выпал из истории последних
    десяти. Файл, в котором совпал хотя бы один документ с известными,
    не импортируется: Росреестр выдаёт на один ответ новую ссылку, поэтому
    сравнение по ссылке дубль не ловит. Письмо, целиком состоящее из таких
    файлов, только помечается прочитанным; если в нём есть и новые файлы,
    импортируются только они. Отпечатки импортированных файлов возвращаются
    в ``used_files`` — сервис сохраняет их в истории.
    ``MailError`` — почта не настроена или сервер недоступен. Ошибки
    отдельных вложений и ссылок возвращаются в ``errors`` и не отменяют
    импорт остальных. Письмо импортируется целиком и помечается прочитанным,
    только если все его ссылки скачаны: иначе следующая проверка попробует
    снова.
    """
    box = mailbox if mailbox is not None else _mailbox_from_settings()
    if not box.configured:
        return MailFetchResult(configured=False)

    attachments: list[MailAttachment] = []
    errors: list[str] = []
    scanned = 0
    known = {link for link in recent_links if link}
    known_files = history_hashes(recent_files)
    # Отпечатки из базы — второй источник известных документов: история
    # файлов помнит только последние десять и может быть потеряна
    known_files.update(sha for sha in known_hashes if sha)
    used: list[str] = []
    used_files: list[dict[str, object]] = []
    duplicates = 0
    client: imaplib.IMAP4_SSL | None = None
    try:
        client = imaplib.IMAP4_SSL(
            box.host, box.port, timeout=IMAP_TIMEOUT
        )
        client.login(box.user, box.password)
        _select_folder(client, box.folder)
        criteria = ["UNSEEN"]
        if box.sender_filter.strip():
            criteria += ["FROM", _search_from(box.sender_filter)]
        status, data = client.uid("search", None, *criteria)
        if status != "OK":
            raise MailError("не удалось получить список непрочитанных писем")
        uids = data[0].split() if data and data[0] else []
        scanned = len(uids)
        for uid in uids:
            uid_text = uid.decode() if isinstance(uid, bytes) else str(uid)
            status, message_data = client.uid("fetch", uid, "(BODY.PEEK[])")
            if status != "OK":
                errors.append(f"письмо {uid_text} не прочитано")
                continue
            raw = b"".join(
                part[1]
                for part in message_data or []
                if isinstance(part, tuple) and isinstance(part[1], bytes)
            )
            if not raw:
                errors.append(f"письмо {uid_text} пустое")
                continue
            message = email.message_from_bytes(raw)
            message_key = _message_key(message, box.folder, uid_text)
            subject = _decode_header(message.get("Subject"))
            sender = _decode_header(message.get("From"))[:300]
            if not _sender_matches(sender, box.sender_filter):
                # Сервер мог не применить критерий FROM: письмо чужого
                # адресата не импортируется и остаётся непрочитанным
                continue
            if _is_notification(subject):
                # Уведомление Росреестра: документов в письме нет, поэтому
                # ссылки не ищутся и файлы не скачиваются; письмо только
                # помечается прочитанным, чтобы проверка его больше не брала
                client.uid("store", uid, "+FLAGS", "\\Seen")
                continue
            links = _collect_links(message)
            if any(link in known for link in links):
                # Документ по этой ссылке уже скачивался — по прежней проверке
                # или по другому письму в этой же: письмо-дубль только
                # помечается прочитанным, файлы повторно не скачиваются
                client.uid("store", uid, "+FLAGS", "\\Seen")
                duplicates += 1
                continue
            received_at = _received_at(message)
            body = _body_text(message)
            files, part_errors = _collect_attachments(message)
            errors.extend(part_errors)
            downloaded = True
            for url in links:
                try:
                    files.append(
                        _download_link(url, subject, body, received_at)
                    )
                except DownloadError as exc:
                    logger.warning(
                        "Письмо %s: документ по ссылке не скачан: %s",
                        uid_text,
                        exc,
                    )
                    errors.append(f"письмо {uid_text}: {exc}")
                    downloaded = False
            # Письмо импортируется целиком: если хоть одна ссылка не
            # скачана, файлы не отдаются в импорт. Иначе индексы в
            # message_id сместятся при повторе и дадут дубль. Письмо
            # остаётся непрочитанным, следующая проверка попробует снова.
            if downloaded:
                fresh: list[tuple[str, bytes, ArchiveFingerprint]] = []
                for file_name, payload in files:
                    fingerprint = describe_archive(payload, file_name)
                    if is_duplicate(fingerprint, known_files):
                        # Тот же документ уже скачивался (возможно, по другой
                        # ссылке): файл не импортируется, письмо ниже
                        # помечается прочитанным
                        duplicates += 1
                        logger.info(
                            "Письмо %s: файл «%s» уже скачивался — пропущен",
                            uid_text,
                            file_name,
                        )
                        continue
                    known_files.update(fingerprint.identity_hashes)
                    known_files.add(fingerprint.sha256)
                    fresh.append((file_name, payload, fingerprint))
                if files and not fresh:
                    # Все файлы письма уже есть в разделе: письмо-дубль только
                    # помечается прочитанным, ссылки запоминаются, чтобы письма
                    # с ними не скачивались повторно
                    known.update(links)
                    used.extend(links)
                    client.uid("store", uid, "+FLAGS", "\\Seen")
                    continue
                for index, (file_name, payload, fingerprint) in enumerate(fresh):
                    attachments.append(
                        MailAttachment(
                            # В письме может быть несколько файлов: индекс
                            # делает ключ уникальным в пределах письма
                            message_id=f"{message_key}#{index}",
                            subject=subject,
                            sender=sender,
                            received_at=received_at,
                            file_name=file_name,
                            data=payload,
                            # Отпечаток уже посчитан: сервис сохранит его
                            # за импортированным ответом
                            identity_hashes=fingerprint.identity_hashes,
                        )
                    )
                    used_files.append(
                        make_record(
                            fingerprint,
                            file_name=file_name,
                            link=links[0] if links else "",
                            subject=subject,
                            received_at=received_at,
                        )
                    )
                known.update(links)
                used.extend(links)
                client.uid("store", uid, "+FLAGS", "\\Seen")
    except (imaplib.IMAP4.error, OSError, ssl.SSLError, UnicodeError) as exc:
        # UnicodeError — страховка: сбой кодировки команды IMAP тоже должен
        # стать сообщением в разделе, а не страницей «Internal Server Error»
        raise MailError(f"не удалось проверить почту: {exc}") from exc
    finally:
        if client is not None:
            try:
                client.logout()
            except (imaplib.IMAP4.error, OSError):
                pass
    return MailFetchResult(
        attachments=tuple(attachments),
        scanned=scanned,
        errors=tuple(errors),
        used_links=tuple(used),
        used_files=tuple(used_files),
        duplicates=duplicates,
    )

