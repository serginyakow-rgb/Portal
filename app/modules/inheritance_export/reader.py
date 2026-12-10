"""Чтение базы Access с наследственными делами: отбор дел за год открытия.

Файл ``.mdb`` (Access 97–2003), выбранный в настройках, разбирает чистая
Python-библиотека ``access_parser`` — драйвер ODBC на компьютере портала
не нужен. Дела лежат в таблице ``Inheritance``: номер, дата открытия и
закрытия, ФИО наследодателя, а дополнительные реквизиты (место рождения,
акт о смерти, адрес) — в XML-поле ``Testator``. Документ наследодателя
(наименование, номер, кем и когда выдан) — в XML-поле ``AddTestatorInfo``,
папка наследственного дела — в колонке ``DraftState`` (состояние заявки
на регистрацию дела в ЕИС).

Портал принимает не весь файл, а дела, открытые в выбранном году. Строки,
помеченные в базе удалёнными (``Deleted``), не переносятся, как и строки
без номера дела или без фамилии и имени наследодателя: такие строки
считаются и попадают в отчёт об экспорте, а не ломают его.

Текст базы хранится в windows-1251, а библиотека читает не-UTF-8 байты как
latin-1, поэтому строки проходят обратное преобразование (``_readable_text``):
иначе ФИО, орган акта, место рождения и адрес переносятся «×îïîâäà» вместо
«Чоповда».

Результат чтения — готовые схемы CaseCreate: маршрут передаёт их сервису
реестра, который проверяет номер и пропускает уже скопированные дела.
"""
import logging
import re
import xml.etree.ElementTree as ElementTree
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from access_parser import AccessParser
from pydantic import ValidationError

from app.modules.inheritance_export.mdb_memo import enable_memo_fix
from app.schemas.case import CaseCreate

logger = logging.getLogger(__name__)

# Таблица наследственных дел в базе Access нотариуса
CASES_TABLE = "Inheritance"

# Колонки таблицы: обязательные для разбора и дополнительные реквизиты
COLUMN_FIO = "Fio"
COLUMN_CASE_NUMBER = "CaseNumber"
COLUMN_CASE_DATE = "CaseDate"
COLUMN_CASE_CLOSE_DATE = "CaseCloseDate"
COLUMN_BIRTH_DATE = "BirthDate"
COLUMN_DEATH_DATE = "DeathDate"
COLUMN_DELETED = "Deleted"
COLUMN_TESTATOR = "Testator"
COLUMN_ADD_TESTATOR_INFO = "AddTestatorInfo"
COLUMN_DRAFT_STATE = "DraftState"

# Без этих колонок таблицу не разобрать: год открытия, номер и ФИО
REQUIRED_COLUMNS: tuple[str, ...] = (
    COLUMN_FIO,
    COLUMN_CASE_NUMBER,
    COLUMN_CASE_DATE,
    COLUMN_CASE_CLOSE_DATE,
    COLUMN_DELETED,
)

# Пустая дата Access 97 хранится как 1899-12-30 (0 в формате даты)
EMPTY_DATE_YEAR = 1900
# Дата-число формата YYYYMMDD: 0 — «дата не задана»
DATE_NUMBER_FORMAT = "%Y%m%d"
# Даты в XML-поле Testator записаны как «22.01.2026»
XML_DATE_FORMAT = "%d.%m.%Y"

# Виды документов, удостоверяющих личность: коды справочника ФНС, которым
# пользуются ЕИС нотариата и ЕГРН. В поле AddTestatorInfo вид документа
# хранится кодом (<DocType>21</DocType>), а в карточке дела нужно название.
DOCUMENT_TYPES: dict[str, str] = {
    "01": "Паспорт гражданина СССР",
    "02": "Заграничный паспорт гражданина СССР",
    "03": "Свидетельство о рождении",
    "04": "Удостоверение личности моряка",
    "05": "Справка об освобождении из мест лишения свободы",
    "06": "Военный билет",
    "07": "Дипломатический паспорт",
    "08": "Удостоверение беженца",
    "09": "Вид на жительство",
    "10": "Паспорт иностранного гражданина",
    "11": "Свидетельство о регистрации по месту жительства",
    "12": "Свидетельство о рассмотрении ходатайства о признании беженцем",
    "13": "Удостоверение вынужденного переселенца",
    "14": "Паспорт моряка",
    "15": "Справка о временном убежище",
    "16": "Временное удостоверение личности",
    "17": "Служебный паспорт",
    "18": "Удостоверение личности военнослужащего Российской Федерации",
    "21": "Паспорт гражданина Российской Федерации",
    "22": "Заграничный паспорт гражданина Российской Федерации",
}
# Код «документ не заполнен»: в базе это 0, 00 или пустая строка
EMPTY_DOCUMENT_CODE = "0"
# Незнакомый код вида документа: название собирается из самого кода
UNKNOWN_DOCUMENT_TEMPLATE = "Документ, код {code}"

# Кодировки текста базы Access. Русская база хранит текст в windows-1251,
# а access_parser.utils.get_decoded_text() пробует utf-8 и, если не вышло,
# читает байты как latin-1: «Чоповда» превращается в «×îïîâäà». Обратное
# преобразование (latin-1 → cp1251) возвращает исходный русский текст.
ACCESS_CHARSET = "cp1251"
PARSER_FALLBACK_CHARSET = "latin-1"

# Сколько ошибок строк показывать нотариусу: остальные — только счётчиком
MAX_ERRORS = 20

# Границы элемента XML: имя тега и признак закрывающего или самозакрывающегося
XML_TAG_PATTERN = re.compile(r"<(/?)([A-Za-z_][\w.:-]*)([^<>]*?)(/?)>")

# Логгер библиотеки: WARNING на каждое поле Memo с неполным текстом. На базе
# в 23 тысячи дел это тысячи строк журнала, а нужен только Testator, поэтому
# на время разбора уровень поднимается до ERROR (см. _parse_table).
PARSER_LOGGER_NAME = "access_parser.utils"


class MdbReadError(Exception):
    """Файл базы Access не читается или в нём нет таблицы дел."""


@dataclass
class ReadResult:
    """Итог чтения файла за год: дела и счётчики пропущенных строк.

    Не frozen: разбор наполняет счётчики по ходу перебора строк таблицы,
    а отдаёт результат уже маршруту целиком.
    """

    # Год, за который отбирались дела
    year: int
    # Дела, готовые к переносу в реестр портала
    cases: list[CaseCreate] = field(default_factory=list)
    # Всего строк в таблице Inheritance
    total_rows: int = 0
    # Строк с датой открытия в выбранном году
    year_rows: int = 0
    # Из них помечены в базе удалёнными
    deleted_rows: int = 0
    # Из них с неполными или некорректными данными
    invalid_rows: int = 0
    # Пояснения к пропущенным строкам (не больше MAX_ERRORS)
    errors: list[str] = field(default_factory=list)


class _RowError(Exception):
    """Строку таблицы нельзя превратить в дело: нет номера, ФИО или дат."""


def _readable_text(text: str) -> str:
    """Возвращает русский текст, ошибочно прочитанный библиотекой как latin-1.

    База Access хранит текст в windows-1251, а ``access_parser`` декодирует
    не-UTF-8 байты как latin-1, поэтому ФИО приходит в виде «×îïîâäà».
    Обратное преобразование (latin-1 → cp1251) даёт «Чоповда».

    Строки, прочитанные верно, не меняются: если в тексте есть символы вне
    latin-1 (обычная кириллица, пришедшая как UTF-8), кодирование не удастся;
    чистая латиница и цифры (номера дел, даты) в cp1251 совпадают с ASCII.
    """
    if text.isascii():
        return text
    try:
        raw = text.encode(PARSER_FALLBACK_CHARSET)
    except UnicodeEncodeError:
        return text
    try:
        return raw.decode(ACCESS_CHARSET)
    except UnicodeDecodeError:
        # Есть неопределённые байты cp1251 — строку не трогаем, чтобы не терять данные
        return text


def _text(value: object) -> str | None:
    """Текст ячейки без пробелов по краям; пустое значение — None.

    Кодировка восстанавливается здесь же: все текстовые поля дела (номер, ФИО,
    место рождения, акт, адрес) проходят через эту функцию. Memo-поле, которое
    библиотека не разобрала, приходит байтами: их тоже читаем как текст, иначе
    в карточку попало бы «b'...'» вместо реквизитов документа.
    """
    if value is None:
        return None
    if isinstance(value, bytes):
        value = _bytes_text(value)
    text = _readable_text(str(value)).strip()
    return text or None


def _bytes_text(raw: bytes) -> str:
    """Текст Memo-поля из байтов: utf-8, а если не вышло — как читает библиотека.

    ``access_parser`` возвращает байты, когда Memo не разобрался; текст базы
    хранится в windows-1251, поэтому байты отдаются в latin-1 — дальше
    ``_readable_text`` вернёт из них русский текст.
    """
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode(PARSER_FALLBACK_CHARSET)


def _as_bool(value: object) -> bool:
    """Логическое значение ячейки Access: True/False, 1/0, «да»/«нет»."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return (_text(value) or "").casefold() in {"1", "true", "yes", "-1"}


def _date_from_text(text: str) -> date:
    """Дата из строки Access: «2026-01-15 00:00:00», «20260115», «22.01.2026»."""
    if text.isdigit():
        return datetime.strptime(text, DATE_NUMBER_FORMAT).date()
    if "." in text:
        return datetime.strptime(text[:10], XML_DATE_FORMAT).date()
    return datetime.fromisoformat(text[:19]).date()


def _as_date(value: object) -> date | None:
    """Дата из ячейки Access или XML; пустая дата (1899 год) — None."""
    if isinstance(value, datetime):
        moment = value.date()
    elif isinstance(value, date):
        moment = value
    else:
        text = _text(value)
        if text is None or text == "0":
            return None
        try:
            moment = _date_from_text(text)
        except ValueError:
            return None
    return moment if moment.year >= EMPTY_DATE_YEAR else None


def _first_document(text: str) -> str:
    """Первый XML-документ значения: Memo иногда склеен из соседних записей.

    Библиотека читает Memo потоком страниц, и у части записей Jet 3 в поле
    попадают данные следующей записи: в ``AddTestatorInfo`` оказываются два
    документа подряд. ``ElementTree`` такой текст не разбирает — берём ровно
    первый элемент, остальное отбрасываем.
    """
    depth = 0
    for match in XML_TAG_PATTERN.finditer(text):
        closing, _, _, self_closing = match.groups()
        if closing:
            depth -= 1
            if depth <= 0:
                return text[: match.end()]
        elif self_closing:
            if depth == 0:
                return text[: match.end()]
        else:
            depth += 1
    return text


def _xml_fields(value: object, field_name: str) -> dict[str, str]:
    """Плоские дочерние элементы XML-поля: тег → текст; битый XML — пусто.

    Поля ``Testator`` и ``AddTestatorInfo`` хранят фрагмент XML, где каждый
    реквизит — отдельный дочерний элемент: ``<Testator><Fio>…</Fio>…``.
    Если XML не разобрался, дело всё равно переносится: ФИО, даты и номер
    берутся из обычных колонок таблицы, а реквизиты поля остаются пустыми.
    """
    text = _text(value)
    if text is None:
        return {}
    try:
        root = ElementTree.fromstring(_first_document(text))
    except ElementTree.ParseError:
        logger.warning(
            "Поле %s не разобрано как XML: реквизиты берутся из колонок таблицы",
            field_name,
        )
        return {}
    return {child.tag: (child.text or "").strip() for child in root}


def _testator(value: object) -> dict[str, str]:
    """Реквизиты наследодателя из XML-поля Testator; битый XML — пустой словарь."""
    return _xml_fields(value, COLUMN_TESTATOR)


def _document_name(value: str | None) -> str | None:
    """Название вида документа по коду справочника; пустой код — None.

    Код приходит строкой («21»), иногда с пробелами по краям; 0 и 00 значат
    «документ не заполнен». Незнакомый код не отбрасывается: в карточку
    попадает «Документ, код 99», чтобы сведения не потерялись и нотариус
    видел, что название нужно уточнить.
    """
    code = _text(value)
    if code is None or not code.strip(EMPTY_DOCUMENT_CODE):
        return None
    return DOCUMENT_TYPES.get(code) or UNKNOWN_DOCUMENT_TEMPLATE.format(code=code)


def _testator_document(value: object) -> dict[str, Any]:
    """Документ наследодателя из XML-поля AddTestatorInfo.

    Поле хранит вид, номер, кем и когда выдан документ наследодателя::

        <AddTestatorInfo><DocType>21</DocType>
        <DocNumber>8004 267556</DocNumber>
        <DocDist>Илишевским РОВД Республики Башкортостан</DocDist>
        <DocDate>18.04.2003</DocDate><DocCode>022-047</DocCode>
        </AddTestatorInfo>

    ``DocType`` — код вида документа (в карточке — название по справочнику),
    ``DocDist`` («distributor») — орган, выдавший документ, ``DocCode`` — код
    подразделения, в карточке дела его нет. Если в поле только
    ``<DocType>00</DocType>`` (так у большинства дел из Access), все четыре
    реквизита остаются пустыми.
    """
    fields = _xml_fields(value, COLUMN_ADD_TESTATOR_INFO)
    if not fields:
        return {}
    return {
        "document_name": _document_name(fields.get("DocType")),
        "document_number": _text(fields.get("DocNumber")),
        "document_issued_by": _text(fields.get("DocDist")),
        "document_issue_date": _as_date(fields.get("DocDate")),
    }


def _split_fio(fio: str) -> tuple[str, str, str | None]:
    """Делит ФИО наследодателя на фамилию, имя и отчество.

    Отдельных колонок в базе Access нет, а в реестре портала они разные.
    Отчество — всё, что идёт после первых двух слов: в редких записях оно
    состоит из двух слов («Аслан оглы»).
    """
    parts = fio.split()
    if len(parts) < 2:
        raise _RowError("в ФИО наследодателя нет фамилии и имени")
    if len(parts) == 2:
        return parts[0], parts[1], None
    return parts[0], parts[1], " ".join(parts[2:])


def _cell(columns: Mapping[str, Sequence[Any]], column: str, index: int) -> Any:
    """Значение колонки в строке index; нет колонки — None."""
    values = columns.get(column)
    if not values or index >= len(values):
        return None
    return values[index]


def _build_case(
    columns: Mapping[str, Sequence[Any]], index: int, start: date
) -> CaseCreate:
    """Строка таблицы → дело реестра; неполная строка — _RowError.

    Реквизиты наследодателя берутся из XML-поля Testator, а если поля нет
    или оно битое — из одноимённых колонок таблицы. Документ наследодателя
    (вид, номер, кем и когда выдан) — из XML-поля AddTestatorInfo; без этого
    поля или с битым XML дело всё равно переносится, просто без документа.
    Папка наследственного дела — текст колонки DraftState (состояние заявки
    на регистрацию дела в ЕИС); у большинства дел она пустая.
    Дело считается открытым, пока в базе не заполнена дата закрытия
    производства.
    """
    number = _text(_cell(columns, COLUMN_CASE_NUMBER, index))
    if number is None:
        raise _RowError("не указан номер дела")

    testator = _testator(_cell(columns, COLUMN_TESTATOR, index))
    fio = _text(testator.get("Fio")) or _text(_cell(columns, COLUMN_FIO, index))
    if fio is None:
        raise _RowError("не указано ФИО наследодателя")
    last_name, first_name, middle_name = _split_fio(fio)

    document = _testator_document(_cell(columns, COLUMN_ADD_TESTATOR_INFO, index))
    close_date = _as_date(_cell(columns, COLUMN_CASE_CLOSE_DATE, index))
    try:
        return CaseCreate(
            case_number=number,
            case_start_date=start,
            case_end_date=close_date,
            deceased_last_name=last_name,
            deceased_first_name=first_name,
            deceased_middle_name=middle_name,
            deceased_birth_date=_as_date(testator.get("BirthDate"))
            or _as_date(_cell(columns, COLUMN_BIRTH_DATE, index)),
            deceased_birth_place=_text(testator.get("BirthPlace")),
            deceased_death_date=_as_date(testator.get("DeathDate"))
            or _as_date(_cell(columns, COLUMN_DEATH_DATE, index)),
            death_act_number=_text(testator.get("DeathAct")),
            death_act_date=_as_date(testator.get("DeathActDate")),
            death_act_authority=_text(testator.get("DeathActReg")),
            document_name=document.get("document_name"),
            document_number=document.get("document_number"),
            document_issued_by=document.get("document_issued_by"),
            document_issue_date=document.get("document_issue_date"),
            deceased_last_address=_text(testator.get("Address")),
            draft_state=_text(_cell(columns, COLUMN_DRAFT_STATE, index)),
            opened_flag=close_date is None,
            is_transferred=False,
        )
    except ValidationError as exc:
        message = str(exc.errors()[0].get("msg", "некорректные данные"))
        raise _RowError(message.removeprefix("Value error, ")) from exc


def build_cases(table: Mapping[str, Sequence[Any]], year: int) -> ReadResult:
    """Отбирает дела выбранного года из таблицы Inheritance.

    ``table`` — колонки таблицы так, как их отдаёт AccessParser: имя колонки
    и список значений. Отдельная функция от чтения файла: отбор по году,
    разбор XML и пропуски строк проверяются на обычном словаре.
    """
    columns = {name: list(values or []) for name, values in table.items()}
    missing = [name for name in REQUIRED_COLUMNS if name not in columns]
    if missing:
        raise MdbReadError(
            f"В таблице «{CASES_TABLE}» нет колонок: {', '.join(missing)}"
        )

    result = ReadResult(
        year=year,
        total_rows=max((len(values) for values in columns.values()), default=0),
    )
    for index in range(result.total_rows):
        start = _as_date(_cell(columns, COLUMN_CASE_DATE, index))
        # Дело относится к году, в котором открыто производство
        if start is None or start.year != year:
            continue
        result.year_rows += 1
        number = _text(_cell(columns, COLUMN_CASE_NUMBER, index))
        if _as_bool(_cell(columns, COLUMN_DELETED, index)):
            result.deleted_rows += 1
            continue
        try:
            result.cases.append(_build_case(columns, index, start))
        except _RowError as exc:
            result.invalid_rows += 1
            if len(result.errors) < MAX_ERRORS:
                label = f"Дело {number}" if number else f"Строка {index + 1}"
                result.errors.append(f"{label}: {exc}")
    return result


def _parse_table(path: Path) -> Mapping[str, Sequence[Any]]:
    """Читает таблицу Inheritance из файла базы Access.

    Перед разбором включается дочитывание Memo-полей (``mdb_memo``): без него
    документ наследодателя теряется у записей длиннее 255 байт — а это сотни
    дел, где реквизиты документа заполнены.
    """
    if not path.is_file():
        raise MdbReadError(
            "Файл базы Access не найден: укажите путь к нему в настройках "
            "или загрузите резервную копию"
        )

    enable_memo_fix()
    parser_logger = logging.getLogger(PARSER_LOGGER_NAME)
    previous_level = parser_logger.level
    parser_logger.setLevel(logging.ERROR)
    try:
        parser = AccessParser(str(path))
        return parser.parse_table(CASES_TABLE)
    except MdbReadError:
        raise
    except Exception as exc:  # у библиотеки нет собственного класса ошибок
        logger.exception("Не удалось прочитать файл базы Access: %s", path)
        raise MdbReadError(
            "Не удалось прочитать файл базы Access: выберите базу с таблицей "
            f"«{CASES_TABLE}» (файл .mdb Access 97–2003)"
        ) from exc
    finally:
        parser_logger.setLevel(previous_level)


def probe_cases(path: Path) -> int:
    """Проверяет файл из настроек: читает таблицу Inheritance и считает строки.

    Раздел «Наследственные дела» вызывает функцию кнопкой «Проверить и
    сохранить», чтобы нотариус сразу видел, что путь ведёт к базе дел, а не к
    случайному файлу. ``MdbReadError`` — файл не читается или таблицы нет.
    Разбор блокирующий (несколько секунд на базе в десятки мегабайт), поэтому
    маршрут вызывает функцию через run_in_threadpool.
    """
    table = _parse_table(path)
    return max((len(values) for values in table.values()), default=0)


def read_cases(path: Path, year: int) -> ReadResult:
    """Читает файл базы Access и отбирает дела, открытые в указанном году.

    Разбор файла блокирующий (несколько секунд на базе в 23 тысячи дел),
    поэтому маршрут вызывает функцию через run_in_threadpool.
    """
    return build_cases(_parse_table(path), year)
