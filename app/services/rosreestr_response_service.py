"""Импорт ответов Росреестра и выборки для API и HTML-раздела.

Сервис связывает адаптеры (IMAP, разбор XML), файловое хранилище и БД:
сохраняет архив, пишет строку ``rosreestr_responses``, затем пробует
автоматически связать документ с делом. Ошибка разбора не отменяет импорт:
архив остаётся в разделе с причиной в поле ``error``, сотрудник видит его
в списке и может связать вручную.

Транзакцией владеет сервис; про HTTP и Jinja2 он не знает.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import mail_receiver
from app.adapters.mail_receiver import MailAttachment
from app.adapters.rosreestr_fingerprint import describe_archive
from app.adapters.rosreestr_parser import (
    AFTER_REG_DOC_TYPES,
    PDF_NOTICE_PREFIX,
    ParseError,
    ParsedDocument,
    ParsedPdf,
    parse_attachment,
    pdf_document,
    rename_after_reg_members,
    rename_after_reg_new_members,
)
from app.adapters.rosreestr_rules import (
    DOC_TYPE_RIGHTS_AFTER_REG_NEW,
    FILTER_DOC_TYPES,
    filter_doc_type,
)
from app.core.errors import RosreestrNotFound
from app.models.rosreestr import Property, RosreestrResponse
from app.repositories import rosreestr_repository as repository
from app.schemas.rosreestr import RosreestrListParams, RosreestrSyncResult
from app.services import (
    file_preview,
    mail_settings,
    rosreestr_files,
    rosreestr_link_service,
)

logger = logging.getLogger(__name__)

# Сколько файлов сотрудник может выбрать в разделе за один раз: защита
# от случайного выбора папки целиком
MAX_UPLOAD_FILES = 20

# Ключ advisory-lock PostgreSQL «импорт ответов Росреестра»: произвольное
# 32-битное число, одинаковое у всех экземпляров портала на этой базе.
# Ключ общий для проверки почты и загрузки ZIP/XML: пока идёт одна операция,
# встречная не начинается — иначе два прохода приняли бы один документ дважды
MAIL_SYNC_LOCK_KEY = 0x524F5353

# Текст баннера раздела, когда проверку почты уже ведёт другой проход
MAIL_SYNC_BUSY_MESSAGE = "Проверка почты уже идёт — повторите через минуту"

# Текст баннера раздела, когда загрузку ZIP/XML уже ведёт другой проход
UPLOAD_BUSY_MESSAGE = "Загрузка файлов уже идёт — повторите через минуту"


def _identity_hashes(data: bytes, file_name: str) -> tuple[str, ...]:
    """Отпечатки содержимого файла — тот же расчёт, что при проверке почты.

    Нужны вложениям без готового отпечатка: ручная загрузка ZIP/XML через
    форму раздела приходит без него (``MailAttachment.identity_hashes`` пуст).
    """
    return describe_archive(data, file_name).identity_hashes


@asynccontextmanager
async def _mail_sync_lock(db: AsyncSession) -> AsyncIterator[bool]:
    """Межпроцессная блокировка импорта ответов; False — импорт уже идёт.

    Один ключ на весь импорт раздела: проверка почты (``sync_mailbox``)
    и загрузка ZIP/XML (``import_files``) взаимно исключаются — пока идёт
    одна операция, встречная не начинается и сразу получает ``busy=True``.
    Advisory-lock живёт на соединении PostgreSQL, а сессия ``db`` после
    каждого импортированного файла коммитится и возвращает соединение в пул,
    поэтому блокировка берётся на отдельном соединении движка и снимается
    в finally: соединение возвращается в пул живым, и без явного
    ``pg_advisory_unlock`` блокировка висела бы до перезапуска сервера БД.
    Не PostgreSQL — блокировка не поддерживается и не нужна: проверка идёт
    как раньше.
    """
    engine = db.bind
    dialect = getattr(getattr(engine, "dialect", None), "name", "")
    if engine is None or dialect != "postgresql":
        yield True
        return
    async with engine.connect() as conn:
        result = await conn.execute(
            text("SELECT pg_try_advisory_lock(:key)"),
            {"key": MAIL_SYNC_LOCK_KEY},
        )
        if not result.scalar():
            yield False
            return
        try:
            yield True
        finally:
            await conn.execute(
                text("SELECT pg_advisory_unlock(:key)"),
                {"key": MAIL_SYNC_LOCK_KEY},
            )
            await conn.commit()


def _renamed_archive(data: bytes) -> bytes | None:
    """Архив выписки после регистрации с ФИО получателя в именах файлов.

    ``None`` — галка «Переименовывать файлы внутри архива…»
    (``rename_archive_members``) выключена или переименовать не удалось:
    импорт сохраняет исходный архив. Ошибка переименования не должна
    ронять импорт ответа.
    """
    try:
        if not mail_settings.processing_settings().rename_archive_members:
            return None
        return rename_after_reg_members(data)
    except Exception:  # noqa: BLE001 — переименование не должно ронять импорт
        logger.exception("Не удалось переименовать файлы архива ответа")
        return None


def _renamed_archive_new(data: bytes) -> bytes | None:
    """Архив выписки после регистрации нового формата без уведомлений и с ФИО.

    ``None`` — галка «Переименовывать файлы внутри архива…»
    (``rename_archive_members``) выключена или обработать не удалось:
    импорт сохраняет исходный архив. Ошибка не должна ронять импорт ответа.
    """
    try:
        if not mail_settings.processing_settings().rename_archive_members:
            return None
        return rename_after_reg_new_members(data)
    except Exception:  # noqa: BLE001 — переименование не должно ронять импорт
        logger.exception("Не удалось переименовать файлы архива ответа")
        return None


def _first_property(
    parsed: ParsedDocument,
) -> tuple[str | None, str | None, str | None]:
    """Первый объект документа для списка и поиска: номер, тип и адрес.

    Доля в сводных полях ответа не хранится: при привязке к делу она берётся
    из сохранённого архива (см. ``rosreestr_link_service``).
    """
    if not parsed.properties:
        return None, None, None
    first = parsed.properties[0]
    return first.cadastral_number, first.object_type, first.address


async def import_attachment(
    db: AsyncSession, attachment: MailAttachment
) -> tuple[RosreestrResponse, bool]:
    """Сохраняет вложение и создаёт ответ; True — строка создана впервые.

    Повторный импорт того же письма возвращает существующую строку и False.
    Ошибка разбора XML записывается в ``error``, архив при этом остаётся:
    документ можно разобрать вручную или связать по кадастровому номеру.
    Если XML в архиве нет, печатная форма PDF всё равно даёт имя документа
    («Уведомление о получении ответа: <имя PDF>») и дату: служебные части
    имени PDF («report-<uuid>-», « ЭП») снимаются.
    Для выписки после регистрации старого формата при включённой галке
    «Переименовывать файлы внутри архива…» (``rename_archive_members``)
    комплект из четырёх файлов получает имена по ФИО получателя из XML
    (``rename_after_reg_members``); у нового формата («Выписка после
    регистрации:») файлы «Уведомление…» удаляются, а комплекты получают
    имена по ФИО заявителя («Заявитель: …» в ``recipient_statement``,
    ``rename_after_reg_new_members``). Переписанный архив сохраняется и дальше
    идёт в скачивание, список файлов архива и копию в папку дела.
    «Получено» — дата создания файла в архиве (свойства ZIP-записи, «Создан»;
    00:00 UTC): она одна для письма и для ручной загрузки. Если ZIP такую
    дату не хранит, берётся дата из имени XML (``Vedomstvo-<дата>``), затем —
    прежний источник: дата письма или момент загрузки.
    """
    existing = await repository.get_by_message_id(
        db, attachment.message_id[:500]
    )
    if existing is not None:
        return existing, False

    parsed: ParsedDocument | None = None
    errors: list[str] = []
    try:
        parsed = await asyncio.to_thread(
            parse_attachment, attachment.file_name, attachment.data
        )
    except ParseError as exc:
        errors.append(str(exc))

    # XML нет или он не читается: печатная форма PDF — единственный источник
    print_form: ParsedPdf | None = (
        await asyncio.to_thread(pdf_document, attachment.data)
        if parsed is None
        else None
    )

    # Выписка после регистрации: по галке «Переименовывать файлы внутри
    # архива…» сохраняется переписанный архив (старый формат — имена по ФИО
    # получателя, новый — без уведомлений и с именами по ФИО заявителя);
    # отпечатки и повтор письма считаются по исходному вложению — оно
    # не меняется
    archive_data = attachment.data
    if parsed is not None:
        if parsed.doc_type in AFTER_REG_DOC_TYPES:
            renamed = await asyncio.to_thread(_renamed_archive, attachment.data)
        elif parsed.doc_type == DOC_TYPE_RIGHTS_AFTER_REG_NEW:
            renamed = await asyncio.to_thread(
                _renamed_archive_new, attachment.data
            )
        else:
            renamed = None
        if renamed is not None:
            archive_data = renamed

    stored_path: str | None = None
    try:
        path = await asyncio.to_thread(
            rosreestr_files.save_archive, archive_data, attachment.file_name
        )
        stored_path = str(path)
    except OSError as exc:
        logger.warning("Не удалось сохранить архив ответа: %s", exc)
        errors.append(f"не удалось сохранить файл: {exc.strerror or exc}")

    cadastral_number = object_type = address = None
    if parsed is not None:
        cadastral_number, object_type, address = _first_property(parsed)
        if parsed.warnings:
            logger.info(
                "Разбор «%s»: %s", attachment.file_name, "; ".join(parsed.warnings)
            )

    # Имя документа: по XML, а без него — «Уведомление о получении ответа: <PDF>»
    display = parsed.display_name if parsed is not None else None
    if display is None and print_form is not None:
        display = f"{PDF_NOTICE_PREFIX}: {print_form.name}"

    # «Получено» — дата создания файла в архиве, как в свойствах («Создан»);
    # она одинакова и для письма, и для ручной загрузки. Без неё — дата из
    # имени XML (или записи PDF), затем дата письма / момент загрузки.
    # Времени нет — 00:00 UTC.
    document_date = parsed.archive_date if parsed is not None else None
    if document_date is None and parsed is not None:
        document_date = parsed.document_date
    if document_date is None and print_form is not None:
        document_date = print_form.archive_date
    received_at = attachment.received_at
    if document_date is not None:
        received_at = datetime.combine(
            document_date, datetime.min.time(), tzinfo=timezone.utc
        )

    response = await repository.add_response(
        db,
        {
            "message_id": attachment.message_id[:500],
            "subject": attachment.subject or None,
            "sender": attachment.sender or None,
            "received_at": received_at,
            "file_name": attachment.file_name[:500],
            "stored_path": stored_path,
            "doc_type": parsed.doc_type if parsed is not None else None,
            "root_tag": parsed.root_tag if parsed is not None else None,
            "display_name": display,
            "person_fio": parsed.person_fio if parsed is not None else None,
            "person_birth_date": (
                parsed.person_birth_date if parsed is not None else None
            ),
            "cadastral_number": cadastral_number,
            "object_type": object_type,
            "address": address,
            "error": "; ".join(errors) or None,
        },
    )
    # Отпечатки содержимого: по ним письмо с тем же документом по другой
    # ссылке пропускается как дубль (rosreestr_response_hashes). У вложения
    # из почты отпечаток уже посчитан при проверке, у ручной загрузки — свой
    hashes = attachment.identity_hashes or await asyncio.to_thread(
        _identity_hashes, attachment.data, attachment.file_name
    )
    await repository.save_content_hashes(db, response.id, hashes)
    await db.commit()

    if parsed is not None:
        try:
            await rosreestr_link_service.autolink_response(
                db, response, parsed.properties
            )
        except Exception:  # noqa: BLE001 — импорт уже сохранён
            await db.rollback()
            logger.exception("Автопривязка ответа %s не удалась", response.id)
            refreshed = await repository.get_response(db, response.id)
            if refreshed is not None:
                response = refreshed
    return response, True


async def _import_batch(
    db: AsyncSession,
    attachments: Iterable[MailAttachment],
    *,
    scanned: int = 0,
    errors: Iterable[str] | None = None,
) -> RosreestrSyncResult:
    """Импортирует пачку вложений и считает итог.

    Сбой одного файла не отменяет остальные: транзакция откатывается
    до состояния перед этим файлом, а причина попадает в ``errors``.
    """
    added = skipped = linked = 0
    problems = list(errors or [])
    for attachment in attachments:
        try:
            response, created = await import_attachment(db, attachment)
        except Exception as exc:  # noqa: BLE001 — пакетная операция продолжается
            await db.rollback()
            logger.exception("Импорт «%s» не удался", attachment.file_name)
            problems.append(f"«{attachment.file_name}»: {exc}")
            continue
        if created:
            added += 1
            if response.case_id is not None:
                linked += 1
        else:
            skipped += 1
    return RosreestrSyncResult(
        configured=True,
        scanned=scanned,
        added=added,
        skipped=skipped,
        linked=linked,
        errors=problems,
    )


async def sync_mailbox(db: AsyncSession) -> RosreestrSyncResult:
    """Проверяет почту и импортирует вложения; ошибки писем — в ответе.

    Проход один на всю базу: пока почту проверяет этот экземпляр портала,
    другой (планировщик второго сервера на той же базе или кнопка «Проверить
    почту» в соседней вкладке) не подключается к IMAP и сразу получает
    ``busy=True``. Без этого два одновременных прохода приняли бы два письма
    с одним документом и разными ссылками за два новых и создали бы дубль.
    Блокировка — advisory-lock PostgreSQL на отдельном соединении движка
    (см. ``_mail_sync_lock``); на других СУБД проверка идёт без неё.
    """
    async with _mail_sync_lock(db) as acquired:
        if not acquired:
            logger.info("Почта Росреестра: проверка уже идёт — пропущено")
            return RosreestrSyncResult(busy=True)
        return await _sync_mailbox_locked(db)


async def _sync_mailbox_locked(db: AsyncSession) -> RosreestrSyncResult:
    """Проверка почты под блокировкой: письма, история и импорт пачки.

    Ящик берётся из настроек раздела: сохранённый основной или, пока его нет,
    из mail.env. Проверка IMAP блокирующая, поэтому идёт в пуле потоков.
    Сбой одного вложения не отменяет остальные: причина попадает в ``errors``.
    Ссылки полностью обработанных писем сохраняются в истории (последние 10):
    письмо с уже использованной ссылкой пропускается, только помечается
    прочитанным, а число таких писем прибавляется к ``skipped``. Скачанные
    файлы запоминаются отдельной историей — отпечатки содержимого
    (``recent_files.json``): письмо, в котором документ уже встречался,
    пропускается и тогда, когда ссылка в нём новая. Второй источник
    известных отпечатков — база (``rosreestr_response_hashes``): история
    помнит только последние десять файлов, а база — все импортированные
    ответы, поэтому задержавшееся письмо-дубль тоже пропускается.
    """
    account = await asyncio.to_thread(mail_settings.effective_account)
    mailbox = mail_receiver.Mailbox(
        host=account.host,
        port=account.port,
        user=account.login,
        password=account.password,
        folder=account.folder,
        sender_filter=account.sender_filter,
    )
    try:
        recent_links = await asyncio.to_thread(mail_settings.recent_links)
        recent_files = await asyncio.to_thread(mail_settings.recent_files)
        known_hashes = await repository.list_content_hashes(db)
        fetched = await asyncio.to_thread(
            mail_receiver.fetch_attachments,
            mailbox,
            recent_links,
            recent_files,
            known_hashes=known_hashes,
        )
    except mail_receiver.MailError as exc:
        return RosreestrSyncResult(errors=[str(exc)])
    if not fetched.configured:
        return RosreestrSyncResult(
            configured=False,
            errors=[mail_settings.NOT_CONFIGURED_MESSAGE],
        )
    if fetched.used_links:
        await asyncio.to_thread(
            mail_settings.remember_links, fetched.used_links
        )
    if fetched.used_files:
        await asyncio.to_thread(
            mail_settings.remember_files, fetched.used_files
        )

    result = await _import_batch(
        db, fetched.attachments, scanned=fetched.scanned, errors=fetched.errors
    )
    # Пропущенные письма и файлы не импортируются: в итоге проверки они
    # считаются пропущенными, чтобы это было видно в баннере раздела
    result.skipped += fetched.duplicates
    return result


async def import_files(
    db: AsyncSession, files: Iterable[tuple[str, bytes]]
) -> RosreestrSyncResult:
    """Импортирует ZIP/XML, выбранные сотрудником на странице раздела.

    Файл проходит тот же путь, что документ по ссылке из письма:
    :func:`import_attachment` разбирает XML, сохраняет архив, пишет ответ
    и пробует связать его с делом. Имя заменяется именем по правилам
    раздела 11 (``mail_receiver.rename_by_rules``), как при скачивании
    по ссылке. Идентификатор строится по содержимому, поэтому повторная
    загрузка того же файла пропускается (``skipped``); одинаково названные,
    но разные документы остаются разными ответами. Поле «Получено» — дата
    создания файла в архиве (см. :func:`import_attachment`), а не момент
    загрузки. Чужое расширение, перевес размера и лишние файлы попадают
    в ``errors`` и не мешают остальным.

    Импорт идёт под тем же замком, что и проверка почты
    (см. ``_mail_sync_lock``): пока почту проверяет кнопка «Проверить почту»,
    планировщик или другая вкладка, файлы не обрабатываются — результат
    приходит с ``busy=True``, и раздел показывает предупреждение.
    """
    async with _mail_sync_lock(db) as acquired:
        if not acquired:
            logger.info("Ответы Росреестра: импорт уже идёт — загрузка пропущена")
            return RosreestrSyncResult(busy=True)
        return await _import_files_locked(db, files)


async def _import_files_locked(
    db: AsyncSession, files: Iterable[tuple[str, bytes]]
) -> RosreestrSyncResult:
    """Загрузка ZIP/XML под блокировкой: проверка файлов и импорт пачки."""
    attachments: list[MailAttachment] = []
    errors: list[str] = []
    received_at = datetime.now(timezone.utc)
    for file_name, data in files:
        if len(attachments) >= MAX_UPLOAD_FILES:
            errors.append(
                f"за один раз принимается не больше {MAX_UPLOAD_FILES} файлов"
            )
            break
        name = Path(PureWindowsPath(file_name or "").name or "response")
        if name.suffix.lower() not in mail_receiver.ALLOWED_SUFFIXES:
            errors.append(f"«{name.name}»: принимаются только ZIP и XML")
            continue
        if len(data) > mail_receiver.MAX_ATTACHMENT_BYTES:
            errors.append(
                f"«{name.name}»: файл больше "
                f"{mail_receiver.MAX_ATTACHMENT_BYTES} байт"
            )
            continue
        attachments.append(
            MailAttachment(
                # Хэш содержимого, а не имя файла: повторная загрузка того же
                # документа пропускается, даже если он назван иначе
                message_id=f"upload:{hashlib.sha256(data).hexdigest()}",
                subject="",
                sender="",
                received_at=received_at,
                file_name=mail_receiver.rename_by_rules(data, received_at),
                data=data,
            )
        )
    return await _import_batch(
        db, attachments, scanned=len(attachments), errors=errors
    )


def _matches_search(item: RosreestrResponse, needle: str) -> bool:
    """Совпадение поисковой строки хотя бы с одним полем ответа.

    Сравнение идёт в Python: ILIKE в PostgreSQL с локалью C не сворачивает
    кириллицу, поэтому поиск «космонавтов» не нашёл бы «Космонавтов» —
    то же правило, что в «Базе знаний» и «Задачах».
    """
    fields = (
        item.display_name,
        item.person_fio,
        item.cadastral_number,
        item.address,
        item.file_name,
        item.subject,
    )
    return any(needle in (value or "").casefold() for value in fields)


async def list_responses(
    db: AsyncSession, params: RosreestrListParams
) -> tuple[list[RosreestrResponse], int, dict[int, str]]:
    """Порция ответов, общее число и номера связанных дел для списка.

    Поиск по тексту выполняется в Python (см. _matches_search): ответы под
    остальными фильтрами выбираются запросом, затем отбираются по полям
    и режутся на страницу. Порядок задаёт ``params.sort_by``/``sort_dir``
    («Получено» или «Дата и документ», по умолчанию — «Получено» по
    убыванию); отбор по тексту его сохраняет.

    Фильтр типа документа объединённый: оба внутренних ключа «Выписки после
    регистрации» (старый и новый форматы) сводятся к одному видимому пункту
    и выбираются одним условием ``doc_type IN (…)`` (см. FILTER_DOC_TYPES).
    На хранение, разбор и переименование файлов это не влияет.
    """
    filters = params.filters()
    doc_type = filter_doc_type(filters.get("doc_type"))
    filters["doc_type"] = doc_type
    filters["doc_types"] = FILTER_DOC_TYPES.get(doc_type or "")
    search = filters.pop("search", None)
    if search:
        needle = search.casefold()
        rows = await repository.list_responses(
            db, sort_by=params.sort_by, sort_dir=params.sort_dir, **filters
        )
        found = [item for item in rows if _matches_search(item, needle)]
        items = found[params.offset : params.offset + params.limit]
        total = len(found)
    else:
        items = await repository.list_responses(
            db,
            limit=params.limit,
            offset=params.offset,
            sort_by=params.sort_by,
            sort_dir=params.sort_dir,
            **filters,
        )
        total = await repository.count_responses(db, **filters)
    numbers = await repository.case_numbers(
        db, [item.case_id for item in items if item.case_id is not None]
    )
    return items, total, numbers


async def get_response(
    db: AsyncSession, response_id: int
) -> RosreestrResponse:
    """Ответ или RosreestrNotFound (404 ROSREESTR_NOT_FOUND)."""
    response = await repository.get_response(db, response_id)
    if response is None:
        raise RosreestrNotFound()
    return response


async def get_details(
    db: AsyncSession, response_id: int
) -> tuple[RosreestrResponse, list[Property]]:
    """Ответ и созданные им объекты недвижимости."""
    response = await get_response(db, response_id)
    properties = await repository.list_properties_by_response(db, response.id)
    return response, properties


async def delete_response(db: AsyncSession, response_id: int) -> None:
    """Удаляет ответ вместе с сохранённым архивом; нет ответа — 404.

    Объекты недвижимости, созданные ответом, остаются в наследственном деле:
    у них очищается только ``source_response_id`` (ON DELETE SET NULL). Так
    история объектов дела не теряется, а сам ответ и его файл исчезают.
    Файл удаляется после коммита: если запись уже удалена, осиротевший файл
    безопаснее оставить, чем получить строку без архива.
    """
    response = await get_response(db, response_id)
    stored_path = response.stored_path
    await repository.delete_response(db, response)
    await db.commit()
    if stored_path:
        await asyncio.to_thread(rosreestr_files.remove_file, stored_path)


async def list_for_case(
    db: AsyncSession, case_id: int
) -> list[RosreestrResponse]:
    """Ответы, связанные с наследственным делом."""
    return await repository.list_for_case(db, case_id)


async def list_properties(
    db: AsyncSession, case_id: int
) -> list[Property]:
    """Объекты недвижимости наследственного дела."""
    return await repository.list_properties(db, case_id)


async def delete_property(
    db: AsyncSession, case_id: int, property_id: int
) -> None:
    """Удаляет объект недвижимости из карточки наследственного дела.

    Фильтр по ``case_id`` не даёт удалить строку чужого дела. Повторная
    отправка формы уже удалённого объекта — тот же результат без ошибки.
    """
    await repository.delete_property(db, case_id, property_id)
    await db.commit()


def file_path(response: RosreestrResponse):
    """Путь к сохранённому архиву ответа или None (файл удалён/утерян)."""
    return rosreestr_files.resolve_path(response.stored_path)


def preview_files(
    items: Iterable[RosreestrResponse],
) -> dict[int, list[tuple[str, str]]]:
    """PDF-файлы ответов для кнопки «Просмотр документа»: id → пункты окна.

    Пункт — пара «подпись, адрес просмотра» на каждый PDF архива
    (`file_preview.pdf_links`): один PDF — кнопка открывает его сразу, больше
    одного — окно выбора файла. Считается один раз на страницу: оглавления
    ZIP читаются в рабочем потоке (`asyncio.to_thread`). Ответ без архива
    или без PDF в словарь не попадает: в строке будет тире, а не кнопка.
    Один расчёт на список «Ответы из Росреестра», карточку ответа и вкладку
    «Росреестр» карточки дела.
    """
    found: dict[int, list[tuple[str, str]]] = {}
    for item in items:
        links = file_preview.pdf_links(file_path(item))
        if links:
            found[item.id] = links
    return found


async def shown_file_name(response: RosreestrResponse) -> str:
    """Имя файла, которое видит сотрудник: то же, что получит браузер.

    Одно имя на карточку (поле «Имя файла»), скачивание и копию в папке дела —
    ``rosreestr_files.download_name`` по сохранённому архиву. Без архива
    (``stored_path`` пуст или файл удалён) остаётся ``file_name`` записи.
    """
    return await rosreestr_files.download_name(
        response.stored_path, response.file_name, response.received_at
    )


async def archive_files(response: RosreestrResponse) -> list[str] | None:
    """Файлы внутри сохранённого архива ответа — для блока «Файлы архива».

    ``None`` — сохранённого файла нет (или он потерян): блока в карточке не
    будет, как нет и кнопок просмотра и скачивания. У ZIP — записи архива
    в его порядке (включая подписи ``.sig``): читается только оглавление,
    в рабочем потоке. У «голого» XML архив — сам файл, поэтому список из
    одного имени: имя, сохранённое при импорте (на диске файл лежит под
    случайным UUID). Пустой список — файл есть, но оглавление не читается
    или архив пуст: карточка покажет подсказку вместо списка.
    """
    path = file_path(response)
    if path is None:
        return None
    if path.suffix.lower() != ".zip":
        return [response.file_name]
    return await asyncio.to_thread(rosreestr_files.zip_members, path)
