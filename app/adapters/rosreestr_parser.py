"""Разбор ZIP/XML Росреестра: тип документа, наследодатель и объекты.

Вход — байты вложения из письма и его имя. ZIP может содержать несколько
XML: берётся первый по алфавиту, остальные дают предупреждение. «Голый» XML
поддерживается так же, как архив. Лимиты повторяют правила: 64 МиБ на файл,
256 МиБ на XML внутри архива.

Поля извлекаются по фактическим путям схем (проверены на архивах раздела):

* ФИО — ``details_request/right_holder`` («ФИО; дата рождения: …») для
  справки о правах или ``right_records/right_record/right_holders/
  right_holder/individual`` для выписок;
* объекты — записи ``room_record`` / ``land_record`` / ``build_record`` /
  ``construction_record`` с ``object/common_data/cad_number``; кадастровый
  номер, тип, адрес (``readable_address``) и доля (``share_description``
  или ``shares/share``) собираются в одну строку на объект;
* дата в имени XML внутри архива (``report-…-Vedomstvo-<дата>-…``) —
  ``document_date``: по ней строится имя файла по правилам;
* дата создания файла в архиве (``ZipInfo.date_time``, свойства «Создан») —
  ``archive_date``: ею заполняется поле «Получено». Если ZIP её не хранит,
  берётся дата из имени XML, затем дата письма / момент загрузки.

Парсер ничего не пишет в БД и не знает про HTTP: его результат — неизменяемые
dataclass-объекты.
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from xml.etree import ElementTree as ET

from app.adapters.rosreestr_rules import classify_document, display_name

# Лимиты из правил Росреестра: защита от zip-бомб
MAX_ZIP_BYTES = 64 * 1024 * 1024
MAX_XML_BYTES = 256 * 1024 * 1024
MAX_VALUE_LEN = 500

# Записи объектов в схемах: имя тега → тип для подсказки, если в XML
# встретилось машинное значение ``type/value`` (room_record и т. п.)
RECORD_TYPES: dict[str, str] = {
    "room_record": "Помещение",
    "land_record": "Земельный участок",
    "build_record": "Здание",
    "construction_record": "Сооружение",
}

# Даты в XML: ISO (YYYY-MM-DD) и российский формат (ДД.ММ.ГГГГ)
ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
RU_DATE_RE = re.compile(r"(\d{2})\.(\d{2})\.(\d{4})")
BIRTH_RE = re.compile(r"дата рождения:\s*(\d{2}\.\d{2}\.\d{4})", re.IGNORECASE)
# Дата выдачи в имени XML внутри архива: report-…-Vedomstvo-<дата>-<номер>…
MEMBER_DATE_RE = re.compile(r"Vedomstvo-(\d{4}-\d{2}-\d{2})", re.IGNORECASE)


class ParseError(Exception):
    """Вложение не удалось разобрать; текст показывается сотруднику."""


@dataclass(frozen=True)
class ParsedProperty:
    """Объект недвижимости из ответа: строка будущей таблицы properties."""

    cadastral_number: str | None = None
    object_type: str | None = None
    address: str | None = None
    share: str | None = None


@dataclass(frozen=True)
class ParsedDocument:
    """Итог разбора одного XML: тип, наследодатель, объекты и предупреждения."""

    doc_type: str | None
    method: str
    root_tag: str
    display_name: str
    member: str = ""
    # Дата документа из имени XML (``Vedomstvo-<дата>``); «голый» XML — None
    document_date: date | None = None
    # Дата создания файла в архиве (свойства ZIP-записи); «голый» XML — None
    archive_date: date | None = None
    person_fio: str | None = None
    person_birth_date: date | None = None
    properties: tuple[ParsedProperty, ...] = ()
    warnings: tuple[str, ...] = field(default_factory=tuple)


def _local(tag: object) -> str | None:
    """Локальное имя тега без пространства имён; комментарии — None."""
    if not isinstance(tag, str):
        return None
    return tag.split("}", 1)[1] if tag.startswith("{") else tag


def _text(node: ET.Element | None) -> str:
    """Нормализованный текст элемента: пробелы схлопнуты, длина ограничена."""
    if node is None:
        return ""
    return " ".join((node.text or "").split())[:MAX_VALUE_LEN]


def _children(node: ET.Element | None, name: str) -> list[ET.Element]:
    """Прямые дети с указанным локальным именем."""
    if node is None:
        return []
    return [child for child in node if _local(child.tag) == name]


def _child(node: ET.Element | None, name: str) -> ET.Element | None:
    """Первый прямой ребёнок с указанным локальным именем."""
    found = _children(node, name)
    return found[0] if found else None


def _first_text(node: ET.Element | None, path: str) -> str:
    """Текст по пути из прямых детей: ``object/common_data/cad_number``."""
    current = node
    for part in path.split("/"):
        current = _child(current, part)
        if current is None:
            return ""
    return _text(current)


def _first_node(node: ET.Element | None, name: str) -> ET.Element | None:
    """Первый элемент с локальным именем в порядке обхода документа."""
    if node is None:
        return None
    for item in node.iter():
        if _local(item.tag) == name:
            return item
    return None


def _parse_date(value: str) -> date | None:
    """Дата из ISO-строки или ДД.ММ.ГГГГ; нераспознанная — None."""
    text = (value or "").strip()
    match = ISO_DATE_RE.match(text)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
    match = RU_DATE_RE.search(text)
    if match:
        try:
            return date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
        except ValueError:
            return None
    return None


def _member_date(member: str) -> date | None:
    """Дата документа из имени XML в архиве; нет отметки ``Vedomstvo`` — None."""
    match = MEMBER_DATE_RE.search(member or "")
    return _parse_date(match.group(1)) if match else None


def _archive_date(info: zipfile.ZipInfo) -> date | None:
    """Дата создания файла в архиве — её же показывают свойства («Создан»).

    В ZIP хранится время DOS без часового пояса; нулевое (1980 год) считается
    отсутствующим, тогда источником остаётся дата из имени XML.
    """
    try:
        value = date(*info.date_time[:3])
    except (TypeError, ValueError):
        return None
    return value if value.year >= 1990 else None


def _fio_key(value: str | None) -> str:
    """Ключ сравнения ФИО: регистр и лишние пробелы не важны."""
    return " ".join((value or "").casefold().split())


def _individual_fio(node: ET.Element | None) -> str:
    """ФИО из блока ``individual``: фамилия, имя и отчество."""
    if node is None:
        return ""
    parts = [_text(_child(node, name)) for name in ("surname", "name", "patronymic")]
    return " ".join(part for part in parts if part)


def _extract_person(root: ET.Element) -> tuple[str | None, date | None]:
    """Наследодатель (правообладатель) и его дата рождения.

    В справке о правах ФИО с датой и паспортом лежит одной строкой
    ``details_request/right_holder``; в выписках — полями ``individual``
    внутри ``right_records``. Если оба источника есть, строка уточняет
    дату, а поля дают ФИО.
    """
    fio = ""
    birth_date: date | None = None
    holder = _first_text(_child(root, "details_request"), "right_holder")
    if holder:
        fio = " ".join(holder.split(";")[0].split())
        match = BIRTH_RE.search(holder)
        if match:
            birth_date = _parse_date(match.group(1))
    right_records = _first_node(root, "right_records")
    individual = _first_node(right_records, "individual")
    if individual is not None:
        if not fio:
            fio = _individual_fio(individual)
        if birth_date is None:
            birth_date = _parse_date(_first_text(individual, "birth_date"))
    return (fio or None), birth_date


def _share_text(right_record: ET.Element) -> str:
    """Доля из записи о праве: «1/3», «2/3» или описание доли."""
    description = _first_text(right_record, "right_data/share_description")
    if description:
        return description
    numerator = _first_text(right_record, "right_data/shares/share/numerator")
    denominator = _first_text(right_record, "right_data/shares/share/denominator")
    if numerator and denominator:
        return f"{numerator}/{denominator}"
    return ""


def _share_for(
    record: ET.Element, root: ET.Element, person_fio: str | None
) -> str | None:
    """Доля наследодателя в объекте; если право одно — его доля.

    Сначала записи о праве внутри самой записи объекта (справка о правах),
    затем общие ``right_records`` документа (выписки). Совпадение ФИО
    важнее порядка: у выписки бывает несколько правообладателей.
    """
    candidates = [
        item for item in record.iter() if _local(item.tag) == "right_record"
    ]
    if not candidates:
        candidates = [
            item for item in root.iter() if _local(item.tag) == "right_record"
        ]
    key = _fio_key(person_fio)
    first_share = ""
    for right_record in candidates:
        share = _share_text(right_record)
        if not share:
            continue
        if not first_share:
            first_share = share
        individual = _first_node(right_record, "individual")
        if key and individual is not None and _fio_key(_individual_fio(individual)) == key:
            return share
    return first_share or None


def _object_type(record: ET.Element) -> str | None:
    """Тип объекта: русское значение, тип помещения или подсказка по тегу."""
    value = _first_text(record, "object/common_data/type/value")
    if value and value not in RECORD_TYPES:
        return value
    params_type = _first_text(record, "params/type/value")
    if params_type:
        return params_type
    return RECORD_TYPES.get(_local(record.tag) or "")


def _readable_address(record: ET.Element) -> str | None:
    """Адрес объекта: ``readable_address``, иначе описание местоположения."""
    for item in record.iter():
        if _local(item.tag) == "readable_address":
            text = _text(item)
            if text:
                return text
    for item in record.iter():
        if _local(item.tag) == "position_description":
            text = _text(item)
            if text:
                return text
    return None


def _extract_properties(
    root: ET.Element, person_fio: str | None
) -> list[ParsedProperty]:
    """Объекты документа: одна строка на запись с кадастровым номером.

    Записи без ``object/common_data/cad_number`` пропускаются: связать их
    с делом нечем. Повторы (один объект в разных ветках) схлопываются по
    кадастровому номеру и адресу.
    """
    properties: list[ParsedProperty] = []
    seen: set[tuple[str, str]] = set()
    for record in root.iter():
        if _local(record.tag) not in RECORD_TYPES:
            continue
        cadastral_number = _first_text(record, "object/common_data/cad_number")
        if not cadastral_number:
            continue
        address = _readable_address(record)
        key = (cadastral_number, address or "")
        if key in seen:
            continue
        seen.add(key)
        properties.append(
            ParsedProperty(
                cadastral_number=cadastral_number,
                object_type=_object_type(record),
                address=address,
                share=_share_for(record, root, person_fio),
            )
        )
    return properties


def _read_zip_xml(data: bytes) -> tuple[bytes, str, date | None, tuple[str, ...]]:
    """Достаёт первый по алфавиту XML из ZIP; остальные дают предупреждение.

    Кроме содержимого и имени возвращается дата создания файла в архиве
    (``date_time`` записи ZIP — свойства «Создан»): она заполняет «Получено».
    """
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ParseError(f"не удалось открыть ZIP: {exc}") from exc
    with archive:
        members = sorted(
            (
                info
                for info in archive.infolist()
                if not info.is_dir() and info.filename.lower().endswith(".xml")
            ),
            key=lambda info: info.filename,
        )
        if not members:
            raise ParseError("в архиве нет XML-файлов")
        member = members[0]
        if member.file_size > MAX_XML_BYTES:
            raise ParseError(f"XML слишком большой: {member.file_size} байт")
        warnings: list[str] = []
        if len(members) > 1:
            warnings.append(
                f"в архиве несколько XML-файлов ({len(members)}), "
                f"взят первый: {member.filename}"
            )
        try:
            return (
                archive.read(member),
                member.filename,
                _archive_date(member),
                tuple(warnings),
            )
        except (OSError, RuntimeError) as exc:
            raise ParseError(f"не удалось прочитать XML из ZIP: {exc}") from exc


def parse_attachment(file_name: str, data: bytes) -> ParsedDocument:
    """Разбирает вложение: ZIP или «голый» XML.

    ``ParseError`` — файл пустой, больше лимита, битый ZIP/XML или в архиве
    нет XML. Неизвестный корень ошибкой не считается: тип остаётся None,
    документ уходит в ручную разметку.
    """
    name = (file_name or "attachment").strip() or "attachment"
    if not data:
        raise ParseError("файл пустой")
    if len(data) > MAX_ZIP_BYTES:
        raise ParseError(f"файл слишком большой: {len(data)} байт")

    warnings: list[str] = []
    member = ""
    archive_date: date | None = None
    if data[:2] == b"PK":
        xml, member, archive_date, zip_warnings = _read_zip_xml(data)
        warnings.extend(zip_warnings)
    else:
        xml = data
        if len(xml) > MAX_XML_BYTES:
            raise ParseError(f"XML слишком большой: {len(xml)} байт")

    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ParseError(f"не удалось разобрать XML: {exc}") from exc

    root_tag = _local(root.tag) or ""
    doc_type, method = classify_document(root_tag)
    if doc_type is None:
        warnings.append("тип документа не определён")
    person_fio, person_birth_date = _extract_person(root)
    return ParsedDocument(
        doc_type=doc_type,
        method=method,
        root_tag=root_tag,
        display_name=display_name(name, doc_type),
        member=member,
        document_date=_member_date(member),
        archive_date=archive_date,
        person_fio=person_fio,
        person_birth_date=person_birth_date,
        properties=tuple(_extract_properties(root, person_fio)),
        warnings=tuple(warnings),
    )
