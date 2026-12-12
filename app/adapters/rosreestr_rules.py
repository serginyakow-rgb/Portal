"""Правила Росреестра: тип документа по корню XML и человеческое имя.

Правила взяты из ``rosreestr_rules.md`` (schema_version = 1): девять схем
документов отображаются в пять типов по локальному имени корневого тега.
Тип сравнивается побайтно: в «Cправка о правах отд. л.» первая буква —
латинская ``C`` (U+0043), так она записана в исходных правилах и в именах
файлов; менять её на кириллическую нельзя.

Классификация не использует имя файла и текстовые значения — только
структуру XML. Имя файла нужно лишь для ``display_name`` (раздел 11
документа): заголовок типа плюс адрес или «Фамилия И.О.».
"""
from __future__ import annotations

import re
from collections.abc import Collection

# Пять типов документов раздела (значения совпадают с правилами побайтно)
DOC_TYPE_CADASTRAL = "Кадастр"
DOC_TYPE_EXTRACT = "Выписка"
DOC_TYPE_RIGHTS_EXTRACT = "Выписка рег. прав."
DOC_TYPE_DOCUMENTS = "Справка о содержании документов"
DOC_TYPE_PERSON_RIGHTS = "Cправка о правах отд. л."

DOCUMENT_TYPES: tuple[str, ...] = (
    DOC_TYPE_CADASTRAL,
    DOC_TYPE_EXTRACT,
    DOC_TYPE_RIGHTS_EXTRACT,
    DOC_TYPE_DOCUMENTS,
    DOC_TYPE_PERSON_RIGHTS,
)

# Слой 1: корневой тег → тип документа (9 схем)
ROOT_TAG_MAP: dict[str, str] = {
    "extract_cadastral_value_property": DOC_TYPE_CADASTRAL,
    "extract_about_property_room": DOC_TYPE_EXTRACT,
    "extract_about_contents_documents_title": DOC_TYPE_DOCUMENTS,
    "extract_about_property_land": DOC_TYPE_EXTRACT,
    "extract_base_params_room": DOC_TYPE_RIGHTS_EXTRACT,
    "extract_rights_individ_available_real_estate_objects": DOC_TYPE_PERSON_RIGHTS,
    "extract_base_params_land": DOC_TYPE_RIGHTS_EXTRACT,
    "extract_about_property_build": DOC_TYPE_EXTRACT,
    "extract_base_params_build": DOC_TYPE_RIGHTS_EXTRACT,
}

# Слой 2: резервные правила по корневым путям. Включаются, только если
# корневой тег неизвестен; порядок значим — первое совпадение выигрывает.
FALLBACK_RULES: tuple[tuple[str, str], ...] = (
    ("/extract_cadastral_value_property", DOC_TYPE_CADASTRAL),
    ("/extract_about_property_room", DOC_TYPE_EXTRACT),
    ("/extract_about_contents_documents_title", DOC_TYPE_DOCUMENTS),
    ("/extract_about_property_land", DOC_TYPE_EXTRACT),
    ("/extract_base_params_room", DOC_TYPE_RIGHTS_EXTRACT),
    ("/extract_base_params_land", DOC_TYPE_RIGHTS_EXTRACT),
    ("/extract_rights_individ_available_real_estate_objects", DOC_TYPE_PERSON_RIGHTS),
    ("/extract_about_property_build", DOC_TYPE_EXTRACT),
    ("/extract_base_params_build", DOC_TYPE_RIGHTS_EXTRACT),
)

# Отображаемые заголовки типов (раздел 11 правил)
DISPLAY_TITLES: dict[str, str] = {
    DOC_TYPE_CADASTRAL: "Справка о стоимости",
    DOC_TYPE_EXTRACT: "Выписка ЕГРН",
    DOC_TYPE_RIGHTS_EXTRACT: "Выписка ЕГРН о правах",
    DOC_TYPE_DOCUMENTS: "Справка о документах",
    DOC_TYPE_PERSON_RIGHTS: "Справка о правах",
}

# Принимаются обе раскладки первой буквы: латинская C и кириллическая С
PREFIXES: set[str] = set(DISPLAY_TITLES) | {"Справка о правах отд. л."}

# Сегменты имени файла, которые не являются частью адреса
OBJECT_WORDS: set[str] = {
    "квартира",
    "комната",
    "помещение",
    "здание",
    "дом",
    "сооружение",
    "земельный участок",
    "зем. участок",
    "зем. уч.",
    "зем.уч.",
    "з. уч.",
    "объект незавершенного строительства",
    "объект незавершённого строительства",
    "машино-место",
    "машиноместо",
    "гараж",
    "гаражный бокс",
}

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
COPY_RE = re.compile(r"\s*\(\d+\)\s*$")
FIO_RE = re.compile(r"^[А-ЯЁ][а-яё-]+(?: [А-ЯЁ][а-яё-]+){1,2}$")


def classify_document(
    root_tag: str, paths: Collection[str] = ()
) -> tuple[str | None, str]:
    """Тип документа и метод: ``root_tag``, ``rule`` или ``none``.

    Сначала карта корневых тегов; для неизвестного корня — резервные правила
    по путям в порядке массива. ``None`` означает «не определён»: документ
    нельзя молча относить к ближайшему типу.
    """
    mapped = ROOT_TAG_MAP.get(root_tag)
    if mapped is not None:
        return mapped, "root_tag"
    for path, doc_type in FALLBACK_RULES:
        if path in paths:
            return doc_type, "rule"
    return None, "none"


def display_name(file_name: str, doc_type: str | None) -> str:
    """Человеческое имя документа: заголовок типа и адрес или «Фамилия И.О.».

    Имя не по шаблону ``<тип>_<дата>_<объект>`` не трогаем: вернуть его как
    есть. Пустое имя и неизвестный тип тоже не переименовываются.
    """
    original = (file_name or "").strip()
    if not original:
        return doc_type or ""
    title = DISPLAY_TITLES.get(doc_type or "", doc_type or "")
    base = COPY_RE.sub(
        "", re.sub(r"\.(?:zip|xml)$", "", original, flags=re.IGNORECASE)
    )
    parts = [part.strip() for part in base.split("_") if part.strip()]
    if len(parts) < 2 or parts[0] not in PREFIXES:
        return original
    tail = " ".join(
        part
        for part in parts[1:]
        if not DATE_RE.match(part) and part.lower() not in OBJECT_WORDS
    )
    tail = re.sub(r"\s+([,;])", r"\1", " ".join(tail.split())).strip(" ,;")
    if tail and FIO_RE.match(tail):
        words = tail.split()
        tail = f"{words[0]} {''.join(word[0].upper() + '.' for word in words[1:3])}"
    return f"{title} {tail}".strip() if title else original
