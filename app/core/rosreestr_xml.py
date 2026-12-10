"""XML-файл с данными наследодателя для запросов в Росреестр.

На вкладке «Запросы» карточки дела есть строка «Данные наследодателя в XML
формате для запросов в Росреестр» и кнопка «Создать» (КнопкаXML). Кнопка
пишет в папку дела файл «Фамилия Имя Отчество.xml» по образцу
``образец.xml`` из корня проекта: структура
``n1:importRightHolder`` → ``n1:person`` → ``n1:idDocument`` повторяется
один в один, заполняются только значения тегов.

Что образец задаёт, а карточка дела не хранит:

* ``birthDate`` и ``date`` — даты в формате ISO ``ГГГГ-ММ-ДД``;
* ``country`` — код страны из образца (не реквизит дела);
* ``type`` — тип документа, паспорт гражданина РФ (``008001001000``);
* ``sex`` — пол одной буквой; отдельного поля в деле нет, поэтому буква
  выводится из ФИО (см. :func:`detect_sex`).

``snils`` в образце заполнен, но СНИЛС в карточке дела не хранится: тег
остаётся пустым — структура файла при этом совпадает с образцом.

Запись файла — серверная операция: браузер не может положить файл на диск
компьютера портала, поэтому маршрут карточки вызывает :func:`create_xml_file`.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING
from xml.sax.saxutils import escape

from app.core.case_folder import clean_name

if TYPE_CHECKING:  # pragma: no cover - нужен только для подсказок типов
    from app.models.case import Case

# Пространство имён и адрес схемы — из образца: по ним ЕИС разбирает файл
XML_NAMESPACE = "http://fciit.ru/eisn/rr/entity-import/1.0"
XML_SCHEMA_INSTANCE = "http://www.w3.org/2001/XMLSchema-instance"
# Код страны из образца: «оставляй таким как в образце»
DEFAULT_COUNTRY = "848000000643"
# Тип документа: паспорт гражданина РФ (постоянное значение образца)
DOCUMENT_TYPE = "008001001000"
# Расширение файла: «Фамилия Имя Отчество.xml»
FILE_SUFFIX = ".xml"
# Женские отчества: «Ивановна», «Ильинична», «Кузьминична»
FEMALE_PATRONYMIC = ("овна", "евна", "ёвна", "ична")
# Мужские отчества: «Иванович», «Ильич», «Фомич»
MALE_PATRONYMIC = ("ович", "евич", "ёвич", "ьич", "ыч", "ич")
# Мужские имена, которые оканчиваются на «-а»/«-я», как женские
MALE_FIRST_NAMES = frozenset(
    {"илья", "никита", "кузьма", "лука", "фома", "данила", "савва"}
)
# Женские фамилии — на случай, если нет ни отчества, ни имени
FEMALE_LAST_NAME_ENDINGS = (
    "ова", "ева", "ёва", "ина", "ына", "ская", "цкая", "ая", "яя"
)


class XmlError(Exception):
    """XML-файл не удалось построить или записать.

    Текст исключения показывается нотариусу строкой предупреждения в карточке
    дела: он объясняет причину (папка дела не создана, папку убрали, нет прав).
    """


def _text(value: str | None) -> str:
    """Значение без лишних пробелов; ``None`` — пустая строка."""
    return " ".join((value or "").split())


def format_date(value: date | None) -> str:
    """Дата в формате образца: ISO ``ГГГГ-ММ-ДД``; нет даты — пустой тег."""
    return value.isoformat() if value else ""


def split_document_number(raw: str | None) -> tuple[str, str]:
    """Серия и номер паспорта из поля «Серия и номер».

    В образце «1111 222222» → серия ``1111``, номер ``222222``. Значение
    очищается от пробелов и дефисов, буквы отбрасываются; серия — первые
    четыре цифры, номер — последние шесть. Короткое значение (меньше десяти
    цифр) делится по четвёртой цифре, чтобы серия и номер не повторялись.
    """
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) < 10:
        return digits[:4], digits[4:]
    return digits[:4], digits[-6:]


def detect_sex(
    middle_name: str | None = None,
    first_name: str | None = None,
    last_name: str | None = None,
) -> str:
    """Пол наследодателя буквой «ж» или «м» (в образце ``<n1:sex>ж</n1:sex>``).

    Отдельного поля «пол» в карточке дела нет, поэтому буква выводится из ФИО:
    сначала по отчеству («…овна»/«…ична» — ж, «…ович» — м), затем по имени
    (женские имена оканчиваются на «-а»/«-я», кроме Ильи, Никиты, Кузьмы
    и подобных), затем по фамилии («…ова»/«…ина» — ж). Если ничего не подошло,
    отвечаем «м»: мужских записей в реестре больше, а пустой тег ЕИС не примет.
    """
    patronymic = _text(middle_name).lower()
    if patronymic.endswith(FEMALE_PATRONYMIC):
        return "ж"
    if patronymic.endswith(MALE_PATRONYMIC):
        return "м"
    name = _text(first_name).lower()
    if name:
        if name.endswith(("а", "я")) and name not in MALE_FIRST_NAMES:
            return "ж"
        return "м"
    if _text(last_name).lower().endswith(FEMALE_LAST_NAME_ENDINGS):
        return "ж"
    return "м"


def build_file_name(case: "Case") -> str:
    """Имя файла по образцу: «Фамилия Имя Отчество.xml».

    Запрещённые Windows символы заменяются: файл должен лечь в любую папку.
    ``XmlError`` — у наследодателя не заполнены фамилия и имя.
    """
    parts = [
        _text(case.deceased_last_name),
        _text(case.deceased_first_name),
        _text(case.deceased_middle_name),
    ]
    name = clean_name(" ".join(part for part in parts if part))
    if not name:
        raise XmlError(
            "У наследодателя не указаны фамилия и имя: имя файла не построить"
        )
    return f"{name}{FILE_SUFFIX}"


def _tag(name: str, value: str) -> str:
    """Тег пространства имён ``n1`` со значением, экранированным для XML."""
    return f"<n1:{name}>{escape(value)}</n1:{name}>"


def build_xml(case: "Case") -> str:
    """Содержимое файла по образцу «образец.xml».

    Порядок тегов повторяет образец: ЕИС разбирает файл по схеме, поэтому
    переставлять элементы нельзя. Пустые реквизиты дают пустые теги — файл
    создаётся и для дела из Access, где документ наследодателя не заполнен.
    """
    series, number = split_document_number(case.document_number)
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<n1:importRightHolder xmlns:n1="{XML_NAMESPACE}" '
        f'xmlns:xsi="{XML_SCHEMA_INSTANCE}">',
        "<n1:person>",
        _tag("lastName", _text(case.deceased_last_name)),
        _tag("firstName", _text(case.deceased_first_name)),
        _tag("middleName", _text(case.deceased_middle_name)),
        _tag("birthDate", format_date(case.deceased_birth_date)),
        _tag("birthPlace", _text(case.deceased_birth_place)),
        _tag(
            "sex",
            detect_sex(
                case.deceased_middle_name,
                case.deceased_first_name,
                case.deceased_last_name,
            ),
        ),
        _tag("country", DEFAULT_COUNTRY),
        # СНИЛС в карточке дела не хранится: тег остаётся пустым
        _tag("snils", ""),
        _tag("address", _text(case.deceased_last_address)),
        "<n1:idDocument>",
        _tag("number", number),
        _tag("series", series),
        _tag("issuerOrgan", _text(case.document_issued_by)),
        _tag("date", format_date(case.document_issue_date)),
        _tag("type", DOCUMENT_TYPE),
        "</n1:idDocument>",
        "</n1:person>",
        "</n1:importRightHolder>",
    ]
    return "\n".join(lines) + "\n"


def create_xml_file(folder: str | None, file_name: str, xml_text: str) -> Path:
    """Пишет XML в папку наследственного дела и возвращает полный путь.

    ``XmlError`` — папка дела не задана (кнопка «Создать» папки ещё не
    нажималась), папки нет на диске (её переместили или удалили) или запись
    не удалась. Переводы строк — CRLF, как в образце: файл открывают и в
    «Блокноте» компьютера портала.
    """
    text = (folder or "").strip()
    if not text:
        raise XmlError(
            "Папка наследственного дела не создана: сначала нажмите «Создать» "
            "в строке «Папка наследственного дела»"
        )
    directory = Path(text)
    if not directory.is_dir():
        raise XmlError(
            f"Папка наследственного дела не найдена: {text}. "
            "Возможно, её переместили или удалили"
        )
    target = directory / file_name
    try:
        target.write_bytes(xml_text.replace("\n", "\r\n").encode("utf-8"))
    except OSError as exc:
        raise XmlError(
            f"Не удалось записать файл {target}: {exc.strerror or exc}"
        ) from None
    return target

