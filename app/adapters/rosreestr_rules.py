"""Правила Росреестра: тип документа по корню XML и человеческое имя.

Правила взяты из ``rosreestr_rules.md`` (schema_version = 1): девять схем
документов отображаются в пять типов по локальному имени корневого тега,
а выписки о правах — ещё в два вида по структуре XML (всего семь типов).
Константы ``DOC_TYPE_*`` — внутренние ключи: они лежат в БД
(``rosreestr_responses.doc_type``) и участвуют в фильтрации, поэтому их
значения не заменяются формулировками. Пользователю везде показываются
стандартные названия из ``DISPLAY_TITLES``: фильтр «Тип документа», карточка
ответа, вкладка «Росреестр» карточки дела и человеческое имя документа.

Схемы ``extract_base_params_*`` (выписки о правах) по корню неразличимы, но
приходят в трёх видах, поэтому для них тип уточняется по структуре XML:
выписка после регистрации нового формата (``group_lower_requisites`` или
``record_number``), выписка после регистрации старого формата (у корня нет
``guid``/``qr`` и нет ``registration_number``) и обычная выписка из ЕГРН
о правах. Структурные признаки собраны на архивах ``test-zip`` (каталоги
EGRN, RegOld, RegNew); имена файлов и тексты в классификации не участвуют.

В исходных правилах и в старых архивах «Справка о правах отд. л.» записана с
латинской ``C`` (U+0043). Внутренний ключ портала — кириллический, а в
``PREFIXES`` принимаются оба варианта, чтобы прежние файлы читались.
Сокращение «отд. л.» остаётся во внутреннем ключе и в именах файлов:
на экране тот же тип называется «Справка о правах отдельного лица».

Классификация не использует имя файла и текстовые значения — только
структуру XML. Имя файла нужно лишь для ``display_name`` (раздел 11
документа): заголовок типа плюс адрес или «Фамилия И.О.». Исключение —
справка о правах отдельного лица: её ФИО показывается полностью, без
сокращения до инициалов (из ``person_fio`` XML, иначе из хвоста имени).

Служебная фраза об ориентире («Местоположение установлено относительно
ориентира, расположенного в границах участка. Почтовый адрес ориентира:»)
в адрес не входит: её вырезает ``strip_address_prefix`` — и в имени
документа, и в поле адреса объекта.
"""
from __future__ import annotations

import re
from collections.abc import Collection

# Семь внутренних типов документов раздела (ключи БД, JSON-API и правил
# обработки). Порядок — как в фильтре «Тип документа»
DOC_TYPE_CADASTRAL = "Кадастр"
DOC_TYPE_EXTRACT = "Выписка"
DOC_TYPE_RIGHTS_EXTRACT = "Выписка рег. прав."
# Выписки о правах, выданные после регистрации: старый и новый форматы XML.
# Различаются структурой (см. AFTER_REG_* ниже), а не корнем.
DOC_TYPE_RIGHTS_AFTER_REG = "Выписка после регистрации"
# Новый формат: двоеточие в конце — так тип называется у заказчика.
# В имени файла двоеточие запрещено Windows и заменяется дефисом даты
# (см. mail_receiver._typed_head). Сотруднику оба формата показываются одним
# типом «Выписка после регистрации» (см. FILTER_DOC_TYPES ниже).
DOC_TYPE_RIGHTS_AFTER_REG_NEW = "Выписка после регистрации:"
DOC_TYPE_DOCUMENTS = "Справка о содержании документов"
DOC_TYPE_PERSON_RIGHTS = "Справка о правах отд. л."

DOCUMENT_TYPES: tuple[str, ...] = (
    DOC_TYPE_EXTRACT,
    DOC_TYPE_RIGHTS_EXTRACT,
    DOC_TYPE_RIGHTS_AFTER_REG,
    DOC_TYPE_RIGHTS_AFTER_REG_NEW,
    DOC_TYPE_PERSON_RIGHTS,
    DOC_TYPE_CADASTRAL,
    DOC_TYPE_DOCUMENTS,
)

# Слой 1: корневой тег → тип документа (9 схем). Для ``extract_base_params_*``
# значение — тип по умолчанию: classify_document уточняет его по структуре.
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

# Схемы «выписка о правах»: корень один, вид выписки различается структурой
BASE_PARAMS_ROOTS: frozenset[str] = frozenset(
    {"extract_base_params_room", "extract_base_params_land", "extract_base_params_build"}
)

# Слой 1а: уточнение для ``extract_base_params_*``. Пути — хвосты путей XML
# (``/details_statement/…``), поэтому подходят любой из трёх схем.
# Новый формат (выписка после регистрации): блок нижних реквизитов и/или
# номер записи в записи объекта; проверено на каталоге RegNew.
AFTER_REG_NEW_MARKERS: tuple[str, ...] = (
    "/details_statement/group_lower_requisites",
    "/room_record/record_info/record_number",
)
# Старый формат (выписка после регистрации, каталог RegOld): у корня нет
# реквизитов ``guid``/``qr`` и нет номера регистрации ``registration_number``.
# Отсутствие атрибутов само по себе не признак: у части выписок из ЕГРН
# (каталог EGRN и старые архивы) их тоже нет, но ``registration_number`` есть.
AFTER_REG_EGRN_ATTRS: frozenset[str] = frozenset({"guid", "qr"})
REGISTRATION_NUMBER_TAIL = "/details_statement/group_top_requisites/registration_number"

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

# Стандартные названия типов: фильтр, карточка ответа, вкладка дела и имена
# документов. Внутренний ключ «Справка о правах отд. л.» в БД и именах
# файлов не меняется — меняется только то, что видит сотрудник.
DISPLAY_TITLES: dict[str, str] = {
    DOC_TYPE_EXTRACT: "Выписка из ЕГРН об объекте",
    DOC_TYPE_RIGHTS_EXTRACT: "Выписка из ЕГРН о правах",
    DOC_TYPE_RIGHTS_AFTER_REG: "Выписка после регистрации",
    # Новый формат выглядит для сотрудника так же, как старый: «:» остаётся
    # только во внутреннем ключе, имени файла его заменяет дефис
    DOC_TYPE_RIGHTS_AFTER_REG_NEW: "Выписка после регистрации",
    DOC_TYPE_PERSON_RIGHTS: "Справка о правах отдельного лица",
    DOC_TYPE_CADASTRAL: "Справка о стоимости",
    DOC_TYPE_DOCUMENTS: "Справка о содержании документов",
}

# Один пункт фильтра «Тип документа» может объединять несколько внутренних
# ключей: старый и новый форматы «Выписки после регистрации» различаются
# правилами обработки архива, но сотруднику показываются одним типом.
# В DOCUMENT_TYPES, БД, JSON-API и именах файлов ключи остаются разными.
FILTER_DOC_TYPES: dict[str, tuple[str, ...]] = {
    DOC_TYPE_RIGHTS_AFTER_REG: (
        DOC_TYPE_RIGHTS_AFTER_REG,
        DOC_TYPE_RIGHTS_AFTER_REG_NEW,
    ),
}

# Видимые пункты фильтра: ключи, входящие только в объединённые типы, отдельным
# пунктом не выводятся; порядок остальных — как в DOCUMENT_TYPES
FILTER_DOCUMENT_TYPES: tuple[str, ...] = tuple(
    doc_type
    for doc_type in DOCUMENT_TYPES
    if doc_type in FILTER_DOC_TYPES
    or not any(doc_type in group for group in FILTER_DOC_TYPES.values())
)


def filter_doc_type(value: str | None) -> str | None:
    """Видимый пункт фильтра для значения из адреса, формы или API.

    Любой внутренний ключ объединённого типа сводится к его пункту фильтра:
    «Выписка после регистрации:» → «Выписка после регистрации». Остальные
    значения возвращаются как есть — вызывающий сверяет их со списком
    ``FILTER_DOCUMENT_TYPES``.
    """
    for visible, group in FILTER_DOC_TYPES.items():
        if value in group:
            return visible
    return value

# Прежние заголовки: по ним названы уже скачанные архивы
LEGACY_PREFIXES: set[str] = {
    "Выписка ЕГРН",
    "Выписка ЕГРН о правах",
    "Справка о документах",
    "Справка о правах",
    # Латинская C (U+0043) — так записаны старые архивы и исходные правила
    "\u0043правка о правах отд. л.",
}

# Префиксы имён файлов: внутренние ключи (так называет файлы портал),
# стандартные названия и прежние варианты
PREFIXES: set[str] = (
    set(DOCUMENT_TYPES) | set(DISPLAY_TITLES.values()) | LEGACY_PREFIXES
)

# Типы, оканчивающиеся на «:»: двоеточие в именах файлов Windows запрещено,
# поэтому в имени файла тип пишется без него, а дата отделяется дефисом:
# «Выписка после регистрации-2026-12-16_Помещение_…zip».
COLON_PREFIXES: set[str] = {prefix for prefix in PREFIXES if prefix.endswith(":")}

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

# Служебная фраза в адресе участка: «Местоположение установлено относительно
# ориентира, расположенного в границах участка. Почтовый адрес ориентира:».
# В имени файла под Windows двоеточие уже заменено дефисом («ориентира- …»),
# поэтому после «ориентира» допускаются «:», «.» или «-». Фраза ищется в
# любом месте строки: в имени документа перед адресом стоят тип и объект.
ADDRESS_PREFIX_RE = re.compile(
    r"Местоположение\s+установлено\s+относительно\s+ориентира"
    r"(?:\s*,\s*расположенного\s+[^.]*?)?"
    r"\s*[.:-]\s*"
    r"Почтовый\s+адрес\s+ориентира\s*[.:-]?\s*",
    re.IGNORECASE,
)


def strip_address_prefix(value: str) -> str:
    """Адрес без служебной фразы об ориентире.

    Росреестр для земельных участков пишет перед адресом «Местоположение
    установлено относительно ориентира, расположенного в границах участка.
    Почтовый адрес ориентира:». Фраза отбрасывается везде, где показывается
    адрес: в поле «Адрес объекта», в имени документа и в имени файла при
    скачивании. Краевые запятые и точки с запятой снимаются; если кроме
    фразы ничего не было, возвращается пустая строка.
    """
    text = ADDRESS_PREFIX_RE.sub("", value or "", count=1)
    return text.strip(" ,;")


def _has_tail(paths: Collection[str], tail: str) -> bool:
    """Есть ли в документе элемент с таким концом пути.

    ``paths`` — пути всех элементов XML вида ``/root/child/leaf``, ``tail`` —
    путь без корня (``/details_statement/…``): так признак не зависит от того,
    какая из схем ``extract_base_params_*`` пришла.
    """
    return any(path.endswith(tail) for path in paths)


def _after_registration_type(
    root_tag: str, paths: Collection[str], attributes: Collection[str]
) -> str | None:
    """Вид выписки о правах по структуре XML; ``None`` — обычная выписка ЕГРН.

    Корень у всех выписок о правах один (``extract_base_params_*``), поэтому
    вид определяется структурой: новый формат (после регистрации) выдаёт блок
    ``group_lower_requisites`` или ``record_number`` в записи объекта; старый
    формат — отсутствие у корня ``guid``/``qr`` и отсутствие
    ``registration_number``; иначе — обычная «Выписка рег. прав.».
    """
    if root_tag not in BASE_PARAMS_ROOTS:
        return None
    if any(_has_tail(paths, marker) for marker in AFTER_REG_NEW_MARKERS):
        return DOC_TYPE_RIGHTS_AFTER_REG_NEW
    has_egrn_attrs = any(attr in AFTER_REG_EGRN_ATTRS for attr in attributes)
    if not has_egrn_attrs and not _has_tail(paths, REGISTRATION_NUMBER_TAIL):
        return DOC_TYPE_RIGHTS_AFTER_REG
    return None


def classify_document(
    root_tag: str,
    paths: Collection[str] = (),
    attributes: Collection[str] = (),
) -> tuple[str | None, str]:
    """Тип документа и метод: ``root_tag``, ``structure``, ``rule`` или ``none``.

    Сначала карта корневых тегов; для ``extract_base_params_*`` тип уточняется
    структурой XML (``structure``); для неизвестного корня — резервные правила
    по путям в порядке массива. ``paths`` — пути всех элементов XML
    (``/root/child/…``), ``attributes`` — имена атрибутов корня. ``None``
    означает «не определён»: документ нельзя молча относить к ближайшему типу.
    """
    mapped = ROOT_TAG_MAP.get(root_tag)
    if mapped is not None:
        refined = _after_registration_type(root_tag, paths, attributes)
        if refined is not None:
            return refined, "structure"
        return mapped, "root_tag"
    for path, doc_type in FALLBACK_RULES:
        if path in paths:
            return doc_type, "rule"
    return None, "none"


def _known_head(head: str) -> bool:
    """Заголовок имени файла: префикс типа или ``<тип без «:»>-<дата>``.

    Второй вариант — имя файла с типом, оканчивающимся на «:»: двоеточие
    заменено дефисом перед датой («Выписка после регистрации-2026-12-16»).
    """
    if head in PREFIXES:
        return True
    return any(
        head.startswith(f"{prefix[:-1]}-") and DATE_RE.match(head[len(prefix) :])
        for prefix in COLON_PREFIXES
    )


def display_name(
    file_name: str, doc_type: str | None, person_fio: str | None = None
) -> str:
    """Человеческое имя документа: заголовок типа и адрес или ФИО.

    Хвост имени файла — адрес объекта, а у справки о правах отдельного лица
    ФИО. Здесь оно показывается полностью: из ``person_fio`` (XML), если
    передано, иначе как записано в имени файла. Если ФИО есть, а имя файла
    произвольное (не по шаблону), имя документа всё равно собирается из
    заголовка и ФИО. Остальные типы с хвостом-ФИО сокращают его до
    «Фамилия И.О.» по правилам раздела 11.

    Имя не по шаблону ``<тип>_<дата>_<объект>`` не трогаем: вернуть его как
    есть (кроме справки о правах с известным ФИО, см. выше). Пустое имя
    и неизвестный тип тоже не переименовываются. У типа с «:» в конце
    (новый формат выписки после регистрации) дата в имени файла отделена
    дефисом: «Выписка после регистрации-2026-12-16_…» — такой заголовок
    тоже узнаётся. Служебная фраза об ориентире в хвосте-адресе
    отбрасывается (``strip_address_prefix``), даже если имя сохранено
    прежним импортом.
    """
    original = (file_name or "").strip()
    title = DISPLAY_TITLES.get(doc_type or "", doc_type or "")
    full_fio = " ".join((person_fio or "").split())
    person_rights = doc_type == DOC_TYPE_PERSON_RIGHTS
    if person_rights and full_fio:
        return f"{title} {full_fio}".strip()
    if not original:
        return doc_type or ""
    base = COPY_RE.sub(
        "", re.sub(r"\.(?:zip|xml)$", "", original, flags=re.IGNORECASE)
    )
    parts = [part.strip() for part in base.split("_") if part.strip()]
    if len(parts) < 2 or not _known_head(parts[0]):
        return original
    tail = " ".join(
        part
        for part in parts[1:]
        if not DATE_RE.match(part) and part.lower() not in OBJECT_WORDS
    )
    tail = re.sub(r"\s+([,;])", r"\1", " ".join(tail.split())).strip(" ,;")
    tail = strip_address_prefix(tail)
    if tail and FIO_RE.match(tail) and not person_rights:
        words = tail.split()
        tail = f"{words[0]} {''.join(word[0].upper() + '.' for word in words[1:3])}"
    return f"{title} {tail}".strip() if title else original
