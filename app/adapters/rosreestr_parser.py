"""Разбор ZIP/XML Росреестра: тип документа, наследодатель и объекты.

Вход — байты вложения из письма и его имя. ZIP может содержать несколько
XML: они перебираются по алфавиту, пока не определится тип документа; битые
и слишком большие файлы пропускаются. Если тип не определён ни у одного,
берётся первый успешно разобранный, а о выборе среди нескольких XML парсер
предупреждает. «Голый» XML поддерживается так же, как архив. Лимиты
повторяют правила: 64 МиБ на файл, 256 МиБ на XML внутри архива.

Тип документа определяется по корневому тегу. У выписок о правах
(``extract_base_params_*``) корень один, но приходят они в трёх видах,
поэтому в классификацию передаются ещё пути всех элементов XML и имена
атрибутов корня: по ним ``rosreestr_rules`` различает выписку после
регистрации нового формата, старого формата и обычную выписку из ЕГРН
о правах.

Поля извлекаются по фактическим путям схем (проверены на архивах раздела):

* ФИО — ``details_request/right_holder`` («ФИО; дата рождения: …») для
  справки о правах или ``right_records/right_record/right_holders/
  right_holder/individual`` для выписок;
* объекты — записи ``room_record`` / ``land_record`` / ``build_record`` /
  ``construction_record`` с ``object/common_data/cad_number``; кадастровый
  номер, тип, адрес (``readable_address``, иначе ``position_description``,
  без служебной фразы об ориентире) и доля (``share_description``
  или ``shares/share``) собираются в одну строку на объект;
* короткий адрес (``address_short``) — улица, дом и квартира из
  структурированного блока адреса (``address``, ``address_gar``,
  ``address_fias``) в виде «ул. Ленина, 30-20»: только для имени файла при
  скачивании, экранные имена берутся из полного ``address``;
* дата в имени XML внутри архива (``report-…-Vedomstvo-<дата>-…``) —
  ``document_date``: по ней строится имя файла по правилам;
* дата создания файла в архиве (``ZipInfo.date_time``, свойства «Создан») —
  ``archive_date``: ею заполняется поле «Получено». Если ZIP её не хранит,
  берётся дата из имени XML, затем дата письма / момент загрузки.

Архив может прийти без XML: Росреестр прикладывает только печатную форму PDF.
:func:`parse_attachment` тогда сообщает об ошибке (``ParseError``), а
:func:`pdf_document` отдаёт имя PDF без служебных частей и дату создания
файла — по ним раздел называет документ «Уведомление о получении ответа: …».

Выписка после регистрации приходит комплектом из четырёх файлов с одним
служебным именем (``report-…-02-01[0].xml``, ``… ЭП.pdf``, ``… .xml.sig``,
``… ЭП.pdf.sig``). :func:`rename_after_reg_members` переименовывает такой
комплект старого формата по ФИО получателя из ``recipient_statement`` XML:
``ФИО.xml``, ``ФИО.pdf``, ``ФИО.xml.sig``, ``ФИО.pdf.sig``; повторные имена
нумеруются «ФИО(1)». :func:`rename_after_reg_new_members` — для нового формата
(«Выписка после регистрации:»): файлы «Уведомление…» удаляются, а комплекты
``Выписка_по_ОН_…_получатель_<Представитель>;<Заявитель>`` именуются по
заявителю (текст после «Заявитель:» в ``recipient_statement``), комплектов
в архиве может быть несколько. Функции только переписывают ZIP и о настройках
не знают: включает переименование сервис импорта по галке
``rename_archive_members``.

Парсер ничего не пишет в БД и не знает про HTTP: его результат — неизменяемые
dataclass-объекты.
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import PurePosixPath
from xml.etree import ElementTree as ET

from app.adapters.rosreestr_fingerprint import REPORT_PREFIX_RE
from app.adapters.rosreestr_rules import (
    DOC_TYPE_RIGHTS_AFTER_REG,
    classify_document,
    display_name,
    strip_address_prefix,
)
from app.core.case_folder import clean_name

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

# Блоки структурированного адреса: в них лежат улица, дом и квартира
ADDRESS_BLOCK_TAGS = {"address", "address_gar", "address_fias"}
# Сколько уровней подниматься от ``street`` до блока адреса (ФИАС: улица →
# detailed_level → address_fias)
ADDRESS_BLOCK_DEPTH = 6

# Даты в XML: ISO (YYYY-MM-DD) и российский формат (ДД.ММ.ГГГГ)
ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
RU_DATE_RE = re.compile(r"(\d{2})\.(\d{2})\.(\d{4})")
BIRTH_RE = re.compile(r"дата рождения:\s*(\d{2}\.\d{2}\.\d{4})", re.IGNORECASE)
# Дата выдачи в имени XML внутри архива: report-…-Vedomstvo-<дата>-<номер>…
MEMBER_DATE_RE = re.compile(r"Vedomstvo-(\d{4}-\d{2}-\d{2})", re.IGNORECASE)

# Архив без XML: единственный источник имени и даты — печатная форма PDF.
# По её имени строятся имя документа на экране и имя файла при скачивании
PDF_NOTICE_PREFIX = "Уведомление о получении ответа"
PDF_FILE_PREFIX = "Документ"
# Служебные части имени PDF: «report-<uuid>-» (константа отпечатков) и хвост
# « ЭП» — отметка подписи; в имени документа их нет
PDF_SIGN_TAIL_RE = re.compile(r"\s+ЭП$", re.IGNORECASE)

# Выписка после регистрации старого формата: её архив сервис импорта
# переименовывает по ФИО получателя (``rename_after_reg_members``).
# Новый формат («Выписка после регистрации:») обрабатывает своя функция
# ``rename_after_reg_new_members``
AFTER_REG_DOC_TYPES = frozenset({DOC_TYPE_RIGHTS_AFTER_REG})
# Тег ФИО получателя: прямой ребёнок корня, «Иванов Иван Иванович»; у справок
# встречается «Иванов Иван Иванович, нотариус» — после запятой не ФИО
RECIPIENT_TAG = "recipient_statement"
# Новый формат: перед заявителем через «;» идёт представитель —
# «Алехина …, представитель заявителя …; Заявитель: Герасимов Михаил …»
APPLICANT_RE = re.compile(r"заявитель\s*:\s*([^;]+)", re.IGNORECASE)
# Служебные файлы нового формата («Уведомление_№_КУВД…») из архива удаляются
NOTICE_PREFIX = "Уведомление"
# Четыре роли файлов комплекта выписки после регистрации
AFTER_REG_ROLES = ("xml", "pdf", "xml.sig", "pdf.sig")
# Хвост отметки подписи PDF в имени файла архива: «… ЭП.pdf»
PDF_SIGN_TAIL = " эп"


class ParseError(Exception):
    """Вложение не удалось разобрать; текст показывается сотруднику."""


@dataclass(frozen=True)
class ParsedProperty:
    """Объект недвижимости из ответа: строка будущей таблицы properties."""

    cadastral_number: str | None = None
    object_type: str | None = None
    address: str | None = None
    share: str | None = None
    # Короткий адрес для имени файла при скачивании («ул. Ленина, 30-20»);
    # в БД не сохраняется — используется только при скачивании архива
    address_short: str | None = None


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


@dataclass(frozen=True)
class ParsedPdf:
    """Печатная форма из архива без XML: имя документа и дата создания файла."""

    name: str
    archive_date: date | None = None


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


def _document_paths(root: ET.Element) -> frozenset[str]:
    """Пути всех элементов XML через «/»: ``/root/child/leaf``.

    Нужны классификации выписок о правах: корень у трёх видов один, а вид
    различают элементы внутри (``details_statement``, ``record_info`` и др.).
    Повторы схлопываются: проверяется только наличие пути.
    """
    paths: set[str] = set()

    def walk(node: ET.Element, prefix: str) -> None:
        tag = _local(node.tag)
        if tag is None:
            return
        current = f"{prefix}/{tag}"
        paths.add(current)
        for child in node:
            walk(child, current)

    walk(root, "")
    return frozenset(paths)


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


def _pdf_name(member: str) -> str:
    """Имя PDF без каталога, расширения и служебных частей Росреестра."""
    stem = PurePosixPath((member or "").replace("\\", "/")).name
    stem = re.sub(r"\.pdf$", "", stem, flags=re.IGNORECASE)
    stem = REPORT_PREFIX_RE.sub("", stem)
    stem = PDF_SIGN_TAIL_RE.sub("", stem)
    return " ".join(stem.split())


def pdf_document(data: bytes) -> ParsedPdf | None:
    """Первый по алфавиту PDF в ZIP: имя документа и дата создания файла.

    Нужен, когда XML в архиве нет и содержимое не расшифровать
    (:class:`ParseError`): печатная форма остаётся единственным источником
    имени и даты. Дата — ``date_time`` записи ZIP (свойства «Создан»), как
    и у XML: по ней заполняется «Получено». Из имени снимаются служебные
    части «report-<uuid>-» и хвост « ЭП». ``None`` — файл не ZIP, архив
    не читается или PDF в нём нет.
    """
    if not data or data[:2] != b"PK":
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = sorted(
                (
                    info
                    for info in archive.infolist()
                    if not info.is_dir() and info.filename.lower().endswith(".pdf")
                ),
                key=lambda info: info.filename,
            )
            if not members:
                return None
            member = members[0]
            name = _pdf_name(member.filename)
            if not name:
                return None
            return ParsedPdf(name=name, archive_date=_archive_date(member))
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError):
        return None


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
    """Адрес объекта: ``readable_address``, иначе описание местоположения.

    Служебная фраза об ориентире отбрасывается (``strip_address_prefix``):
    в поле «Адрес объекта», в объектах дела и в имени документа остаётся
    сам адрес.
    """
    for tag in ("readable_address", "position_description"):
        for item in record.iter():
            if _local(item.tag) != tag:
                continue
            text = strip_address_prefix(_text(item))
            if text:
                return text
    return None


def _words(value: str) -> list[str]:
    """Слова строки без пунктуации по краям — для сравнения без регистра."""
    return [
        word.strip(".,;:()").casefold()
        for word in (value or "").split()
        if word.strip(".,;:()")
    ]


def _mentions(segment: str, value: str) -> bool:
    """Есть ли ``value`` в сегменте адреса целыми словами (регистр не важен).

    Сравнение по словам ловит вариант с лишними пробелами, а регулярное
    выражение по границам слова — слитную запись «ул.Октябрьская».
    """
    if not (value or "").strip():
        return False
    wanted, words = _words(value), _words(segment)
    if any(
        words[i : i + len(wanted)] == wanted
        for i in range(len(words) - len(wanted) + 1)
    ):
        return True
    pattern = rf"(?<![0-9a-zа-яё]){re.escape(value.casefold())}(?![0-9a-zа-яё])"
    return bool(re.search(pattern, (segment or "").casefold()))


def _has_number(segment: str, number: str) -> bool:
    """Есть ли номер целым словом: «5» не совпадает с «15» и «5А»."""
    if not (number or "").strip():
        return False
    pattern = rf"(?<![0-9a-zа-яё]){re.escape(number.casefold())}(?![0-9a-zа-яё])"
    return bool(re.search(pattern, (segment or "").casefold()))


def _street_block(record: ET.Element) -> tuple[ET.Element, ET.Element] | None:
    """Улица и блок адреса, в котором она лежит.

    Дом и квартира берутся из ближайшего блока ``address`` / ``address_gar`` /
    ``address_fias``: в нём же лежат остальные части адреса, поэтому чужие
    ветки документа на короткий адрес не влияют.
    """
    parents = {child: parent for parent in record.iter() for child in parent}
    for item in record.iter():
        if _local(item.tag) != "street":
            continue
        scope = item
        for _ in range(ADDRESS_BLOCK_DEPTH):
            parent = parents.get(scope)
            if parent is None:
                break
            scope = parent
            if _local(scope.tag) in ADDRESS_BLOCK_TAGS:
                return item, scope
    return None


def _street_name(node: ET.Element) -> str:
    """Название улицы: ``name_street`` (ФИАС) или ``name`` (ГАР)."""
    for tag in ("name_street", "name"):
        text = _text(_child(node, tag))
        if text:
            return text
    return ""


def _house_and_flat(scope: ET.Element) -> tuple[str, str]:
    """Номер дома и квартиры из структурированного блока адреса.

    ГАР пишет ``house/name`` и ``apartment/name``, ФИАС — ``level1/name_level1``
    и ``apartment/name_apartment``. Первый найденный номер выигрывает:
    в блоке адреса он один.
    """
    house = ""
    flat = ""
    for node in scope.iter():
        tag = _local(node.tag)
        if tag == "house" and not house:
            house = _text(_child(node, "name"))
        elif tag == "level1" and not house:
            house = _text(_child(node, "name_level1")) or _text(
                _child(node, "name")
            )
        elif tag == "apartment" and not flat:
            flat = _text(_child(node, "name_apartment")) or _text(
                _child(node, "name")
            )
    return house, flat


def _short_address_tail(
    readable: str, street: str, house: str, flat: str
) -> str | None:
    """Улица с домом и квартирой: «ул. Ленина, 30-20».

    Из полного адреса берётся сегмент с улицей и всё, что после неё; дом
    и квартира заменяются короткой записью через дефис. Если квартиры нет,
    остаётся «улица, дом» без «д.». Список квартир («кв. 1, 2, 3…») в такой
    формат не укладывается — адрес остаётся как в XML. ``None`` — улица
    в тексте адреса не найдена, имя файла менять не нужно.
    """
    segments = [
        part.strip() for part in (readable or "").split(",") if part.strip()
    ]
    index = next(
        (i for i, part in enumerate(segments) if _mentions(part, street)), None
    )
    if index is None:
        return None
    head, rest = segments[index], segments[index + 1 :]
    if not house or "," in house or "," in flat:
        return ", ".join([head, *rest])
    kept: list[str] = []
    house_dropped = False
    flat_dropped = not flat
    for part in rest:
        if not house_dropped and _has_number(part, house):
            house_dropped = True
            continue
        if not flat_dropped and _has_number(part, flat):
            flat_dropped = True
            continue
        kept.append(part)
    tail = f"{head}, {house}-{flat}" if flat else f"{head}, {house}"
    return ", ".join([tail, *kept])


def _address_short(record: ET.Element, readable: str | None) -> str | None:
    """Короткий адрес для имени файла: улица, дом и квартира из XML.

    ``None`` — нет полного адреса, в XML нет структурированной улицы (садовые
    товарищества, адрес по ориентиру) или название улицы не совпало
    с ``readable_address``: тогда имя файла при скачивании остаётся прежним.
    """
    if not readable:
        return None
    block = _street_block(record)
    if block is None:
        return None
    street_node, scope = block
    street = _street_name(street_node)
    if not street:
        return None
    house, flat = _house_and_flat(scope)
    return _short_address_tail(readable, street, house, flat)


def _extract_properties(
    root: ET.Element, person_fio: str | None
) -> list[ParsedProperty]:
    """Объекты документа: одна строка на запись с кадастровым номером.

    Записи без ``object/common_data/cad_number`` пропускаются: связать их
    с делом нечем. Повторы (один объект в разных ветках) схлопываются по
    кадастровому номеру и адресу. Короткий адрес для имени файла считается
    здесь же, по структурированному адресу той же записи.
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
                address_short=_address_short(record, address),
            )
        )
    return properties


def _zip_xml_members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """XML-записи архива по алфавиту — кандидаты на разбор."""
    return sorted(
        (
            info
            for info in archive.infolist()
            if not info.is_dir() and info.filename.lower().endswith(".xml")
        ),
        key=lambda info: info.filename,
    )


def parse_attachment(file_name: str, data: bytes) -> ParsedDocument:
    """Разбирает вложение: ZIP или «голый» XML.

    ``ParseError`` — файл пустой, больше лимита, битый ZIP/XML или в архиве
    нет XML. Если XML в архиве несколько, они перебираются по алфавиту,
    пока не определится тип документа: битые и слишком большие файлы
    пропускаются. Когда тип не определён ни у одного, берётся первый
    успешно разобранный. Неизвестный корень ошибкой не считается: тип
    остаётся None, документ уходит в ручную разметку.
    """
    name = (file_name or "attachment").strip() or "attachment"
    if not data:
        raise ParseError("файл пустой")
    if len(data) > MAX_ZIP_BYTES:
        raise ParseError(f"файл слишком большой: {len(data)} байт")

    problems: list[str] = []
    members: list[zipfile.ZipInfo] = []
    raw: list[tuple[bytes, zipfile.ZipInfo | None]] = []
    if data[:2] == b"PK":
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise ParseError(f"не удалось открыть ZIP: {exc}") from exc
        with archive:
            members = _zip_xml_members(archive)
            if not members:
                raise ParseError("в архиве нет XML-файлов")
            for info in members:
                label = f"{info.filename}: " if len(members) > 1 else ""
                if info.file_size > MAX_XML_BYTES:
                    problems.append(
                        f"{label}XML слишком большой: {info.file_size} байт"
                    )
                    continue
                try:
                    raw.append((archive.read(info), info))
                except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
                    problems.append(f"{label}не удалось прочитать XML из ZIP: {exc}")
    else:
        if len(data) > MAX_XML_BYTES:
            raise ParseError(f"XML слишком большой: {len(data)} байт")
        raw.append((data, None))

    # Кандидаты в порядке алфавита: первый с определённым типом и есть выбор;
    # если тип не определился ни у кого — остаётся первый разобранный
    candidates: list[tuple[ET.Element, str, str | None, str, str, date | None]] = []
    for xml, info in raw:
        member = info.filename if info is not None else ""
        try:
            root = ET.fromstring(xml)
        except ET.ParseError as exc:
            label = f"{member}: " if len(members) > 1 and member else ""
            problems.append(f"{label}не удалось разобрать XML: {exc}")
            continue
        root_tag = _local(root.tag) or ""
        doc_type, method = classify_document(
            root_tag, _document_paths(root), tuple(root.attrib)
        )
        archive_date = _archive_date(info) if info is not None else None
        candidates.append((root, root_tag, doc_type, method, member, archive_date))
        if doc_type is not None:
            break
    if not candidates:
        raise ParseError(problems[0] if problems else "не удалось разобрать XML")
    typed = [item for item in candidates if item[2] is not None]
    root, root_tag, doc_type, method, member, archive_date = (
        typed[0] if typed else candidates[0]
    )

    warnings: list[str] = []
    if len(members) > 1:
        if member == members[0].filename:
            warnings.append(
                f"в архиве несколько XML-файлов ({len(members)}), "
                f"взят первый: {member}"
            )
        else:
            warnings.append(
                f"в архиве несколько XML-файлов ({len(members)}), "
                f"взят первый с определённым типом: {member}"
            )
    if problems:
        warnings.append("пропущены XML-файлы: " + "; ".join(problems))
    if doc_type is None:
        warnings.append("тип документа не определён")
    person_fio, person_birth_date = _extract_person(root)
    return ParsedDocument(
        doc_type=doc_type,
        method=method,
        root_tag=root_tag,
        display_name=display_name(name, doc_type, person_fio),
        member=member,
        document_date=_member_date(member),
        archive_date=archive_date,
        person_fio=person_fio,
        person_birth_date=person_birth_date,
        properties=tuple(_extract_properties(root, person_fio)),
        warnings=tuple(warnings),
    )


def _member_role(name: str) -> tuple[str, str, bool] | None:
    """Роль файла комплекта выписки: (база, роль, отметка ЭП) или None.

    Роли — ``xml``, ``pdf``, ``xml.sig``, ``pdf.sig``. У PDF Росреестр
    добавляет перед расширением « ЭП» — отметку подписи: от базы она
    отрезается и в имя файла после переименования не попадает. Файлы
    других видов — None.
    """
    lowered = name.lower()
    if lowered.endswith(".pdf.sig"):
        base, role = name[: -len(".pdf.sig")], "pdf.sig"
    elif lowered.endswith(".xml.sig"):
        base, role = name[: -len(".xml.sig")], "xml.sig"
    elif lowered.endswith(".pdf"):
        base, role = name[: -len(".pdf")], "pdf"
    elif lowered.endswith(".xml"):
        base, role = name[: -len(".xml")], "xml"
    else:
        return None
    signed = base.lower().endswith(PDF_SIGN_TAIL)
    if signed:
        base = base[: -len(PDF_SIGN_TAIL)]
    return base, role, signed


def _role_suffix(role: str) -> str:
    """Расширение файла после переименования: «.pdf», «.pdf.sig», «.xml»."""
    if role == "pdf":
        return ".pdf"
    if role == "pdf.sig":
        return ".pdf.sig"
    return ".xml" if role == "xml" else ".xml.sig"


def _after_reg_groups(
    infos: list[zipfile.ZipInfo],
) -> list[tuple[str, dict[str, tuple[zipfile.ZipInfo, bool]]]]:
    """Комплекты файлов выписки после регистрации — по четыре файла на набор.

    Набор — файлы одного каталога с общим базовым именем и всеми четырьмя
    ролями (XML, PDF, подписи обоих). Неполные наборы и повторы роли
    пропускаются: непонятно, что переименовывать.
    """
    groups: dict[
        tuple[str, str], dict[str, tuple[zipfile.ZipInfo, bool] | None]
    ] = {}
    for info in infos:
        if info.is_dir():
            continue
        parsed = _member_role(info.filename)
        if parsed is None:
            continue
        base, role, signed = parsed
        folder, _, file_base = base.rpartition("/")
        members = groups.setdefault((folder, file_base), {})
        # Две записи с одной ролью — набор неоднозначен
        members[role] = None if role in members else (info, signed)
    complete: list[tuple[str, dict[str, tuple[zipfile.ZipInfo, bool]]]] = []
    for (folder, _), members in groups.items():
        if any(members.get(role) is None for role in AFTER_REG_ROLES):
            continue
        complete.append((folder, members))  # type: ignore[arg-type]
    return complete


def _recipient_fio(xml: bytes) -> str | None:
    """ФИО получателя из ``recipient_statement`` XML; не разобрать — None."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None
    value = _text(_child(root, RECIPIENT_TAG))
    if not value:
        return None
    # «Иванов Иван Иванович, нотариус»: после запятой должность, не ФИО
    cleaned = clean_name(value.split(",", 1)[0])
    return cleaned or None


def _numbered_name(prefix: str, fio: str, suffix: str, taken: set[str]) -> str:
    """Свободное имя с номером: «ФИО(1).pdf», «ФИО(2).pdf» — без пробела."""
    number = 1
    while True:
        candidate = f"{prefix}{fio}({number}){suffix}"
        if candidate.casefold() not in taken:
            return candidate
        number += 1


def _rebuild_zip(
    archive: zipfile.ZipFile,
    infos: list[zipfile.ZipInfo],
    renames: dict[str, str],
    removed: frozenset[str] | set[str] = frozenset(),
) -> bytes:
    """ZIP с новыми именами записей: дата, сжатие и атрибуты сохраняются.

    Записи из ``removed`` в новый архив не попадают.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as result:
        for info in infos:
            if info.filename in removed:
                continue
            new_info = zipfile.ZipInfo(
                renames.get(info.filename, info.filename),
                date_time=info.date_time,
            )
            new_info.compress_type = info.compress_type
            new_info.external_attr = info.external_attr
            new_info.create_system = info.create_system
            new_info.comment = info.comment
            result.writestr(
                new_info, archive.read(info), compress_type=info.compress_type
            )
        result.comment = archive.comment
    return buffer.getvalue()


def rename_after_reg_members(data: bytes) -> bytes:
    """Переименовывает файлы выписки после регистрации по ФИО получателя.

    Комплект из четырёх файлов (XML, PDF, подписи обоих) получает имена
    ``ФИО.xml``, ``ФИО.pdf``, ``ФИО.xml.sig``, ``ФИО.pdf.sig``, где
    ФИО — ``recipient_statement`` того же XML (без «, нотариус»). Занятые
    имена нумеруются без пробела: ``ФИО(1).pdf``; сравнение имён — без учёта
    регистра. Если ФИО в XML нет или набор неполный, файлы не меняются.

    ZIP пересобирается с сохранением даты, сжатия и атрибутов записей.
    Когда переименовывать нечего, а также для не-ZIP и битого архива,
    возвращаются исходные байты.
    """
    if not data or data[:2] != b"PK":
        return data
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return data
    with archive:
        infos = archive.infolist()
        groups = _after_reg_groups(infos)
        if not groups:
            return data
        taken = {info.filename.casefold() for info in infos}
        renames: dict[str, str] = {}
        for folder, members in groups:
            xml_info = members["xml"][0]
            try:
                fio = _recipient_fio(archive.read(xml_info))
            except (OSError, RuntimeError, zipfile.BadZipFile):
                continue
            if not fio:
                continue
            prefix = f"{folder}/" if folder else ""
            for role in AFTER_REG_ROLES:
                info = members[role][0]
                suffix = _role_suffix(role)
                target = f"{prefix}{fio}{suffix}"
                if info.filename.casefold() == target.casefold():
                    continue
                if target.casefold() in taken:
                    target = _numbered_name(prefix, fio, suffix, taken)
                renames[info.filename] = target
                taken.add(target.casefold())
        if not renames:
            return data
        try:
            return _rebuild_zip(archive, infos, renames)
        except (OSError, RuntimeError, zipfile.BadZipFile):
            return data


def _is_notice_member(name: str) -> bool:
    """Файл уведомления: имя файла (без каталога) начинается с «Уведомление»."""
    return name.rsplit("/", 1)[-1].casefold().startswith(NOTICE_PREFIX.casefold())


def _applicant_fio(xml: bytes) -> str | None:
    """ФИО заявителя из ``recipient_statement`` нового формата; нет — None.

    Новый формат: «Алехина …, представитель заявителя, …; Заявитель: ФИО» —
    берётся текст после «Заявитель:». Несколько заявителей в одном XML —
    непонятно, чьё ФИО брать, набор не переименовывается. Без пометки
    «Заявитель:» — как в старом формате: текст до первой запятой.
    """
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None
    value = _text(_child(root, RECIPIENT_TAG))
    if not value:
        return None
    applicants = APPLICANT_RE.findall(value)
    if len(applicants) == 1:
        cleaned = clean_name(applicants[0])
        return cleaned or None
    if applicants:
        return None
    cleaned = clean_name(value.split(",", 1)[0])
    return cleaned or None


def rename_after_reg_new_members(data: bytes) -> bytes:
    """Переименовывает файлы выписки после регистрации нового формата.

    Файлы с именем, начинающимся на «Уведомление», из архива удаляются.
    Каждый полный комплект из четырёх файлов (XML, PDF, подписи обоих)
    получает имена ``ФИО.xml``, ``ФИО.pdf``, ``ФИО.xml.sig``, ``ФИО.pdf.sig``,
    где ФИО — заявитель («Заявитель: …») из ``recipient_statement`` XML этого
    комплекта; комплектов может быть несколько. Занятые имена нумеруются без
    пробела: ``ФИО(1).pdf``; сравнение имён — без учёта регистра. Если ФИО
    нет или набор неполный, файлы комплекта не меняются. ZIP пересобирается
    с сохранением даты, сжатия и атрибутов записей; нечего менять, не-ZIP
    и битый архив — возвращаются исходные байты.
    """
    if not data or data[:2] != b"PK":
        return data
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return data
    with archive:
        infos = archive.infolist()
        removed = {
            info.filename
            for info in infos
            if not info.is_dir() and _is_notice_member(info.filename)
        }
        taken = {
            info.filename.casefold()
            for info in infos
            if info.filename not in removed
        }
        renames: dict[str, str] = {}
        for folder, members in _after_reg_groups(infos):
            xml_info = members["xml"][0]
            if xml_info.filename in removed:
                continue
            try:
                fio = _applicant_fio(archive.read(xml_info))
            except (OSError, RuntimeError, zipfile.BadZipFile):
                continue
            if not fio:
                continue
            prefix = f"{folder}/" if folder else ""
            for role in AFTER_REG_ROLES:
                info = members[role][0]
                suffix = _role_suffix(role)
                target = f"{prefix}{fio}{suffix}"
                if info.filename.casefold() == target.casefold():
                    continue
                if target.casefold() in taken:
                    target = _numbered_name(prefix, fio, suffix, taken)
                renames[info.filename] = target
                taken.add(target.casefold())
        if not renames and not removed:
            return data
        try:
            return _rebuild_zip(archive, infos, renames, removed)
        except (OSError, RuntimeError, zipfile.BadZipFile):
            return data
