# Правила расшифровки ZIP-архивов Росреестра

Документ описывает **самодостаточный набор правил** определения типа XML-документа,
упакованного в ZIP-архив. Правила не требуют кода этого проекта: достаточно JSON
(раздел 7) и любого XML-парсера.

Отдельно (раздел 11) разобраны **необязательные правила переименования результата**
(`displayName`) — «человеческое» имя документа для интерфейса. На классификацию они
не влияют, но без них выдача выглядит как имена архивов.

- Источник правил: `_analysis/rules.json` (генерируется `analyze.py` → `find_rules.py`).
- Версия схемы правил: `schema_version = 1`, сгенерировано `2026-11-10T03:59:38Z`.
- Обучающая выборка: **133** ZIP-архива, **9** схем (`root_tag`), **5** типов документов.
- Эталонная реализация из раздела 14 проверена на реальных архивах: результат полностью
  совпадает с `doc_type.classify_bytes()` проекта.

## Содержание

1. [Что лежит в ZIP-архиве](#1-что-лежит-в-zip-архиве)
2. [Контракт входа](#2-контракт-входа)
3. [Извлечение признаков (нормативно)](#3-извлечение-признаков-нормативно)
4. [Порядок применения правил](#4-порядок-применения-правил)
5. [Слой 1: карта корневых тегов](#5-слой-1-карта-корневых-тегов)
6. [Слой 2: резервные правила по путям](#6-слой-2-резервные-правила-по-путям)
7. [Формат `rules.json`](#7-формат-rulesjson)
8. [Справочник схем (по `root_tag`)](#8-справочник-схем-по-root_tag)
9. [Справочник типов документов](#9-справочник-типов-документов)
10. [Признаки, которые нельзя зашивать в правила](#10-признаки-которые-нельзя-зашивать-в-правила)
11. [Имя файла: подсказка, а не правило](#11-имя-файла-подсказка-а-не-правило)
    - [Правила переименования (отображаемое имя)](#правила-переименования-отображаемое-имя)
12. [Ошибки, предупреждения, edge-cases](#12-ошибки-предупреждения-edge-cases)
13. [Метрики качества](#13-метрики-качества)
14. [Эталонная реализация (только stdlib)](#14-эталонная-реализация-только-stdlib)
15. [Чек-лист интеграции в другой проект](#15-чек-лист-интеграции-в-другой-проект)
16. [Приватность](#16-приватность)
17. [Как обновлять правила](#17-как-обновлять-правила)
18. [Ограничения и известные риски](#18-ограничения-и-известные-риски)

---

## 1. Что лежит в ZIP-архиве

ZIP — это «конверт» выгрузки из ЕГРН/Росреестра. В проверенных архивах (4 шт.,
по одному на разные схемы) внутри ровно **4 элемента** с одинаковым базовым именем
`report-<uuid>-Vedomstvo-<дата>-<номер>-02-01[0]`:

| элемент | расширение | назначение | что делать |
| :--- | :--- | :--- | :--- |
| `report-…[0].xml` | `.xml` | сам документ (единственный источник признаков) | **читать** |
| `report-…[0].xml.sig` | `.sig` | отсоединённая подпись XML | игнорировать |
| `report-…[0] ЭП.pdf` | `.pdf` | печатная форма (человекочитаемая) | игнорировать |
| `report-…[0] ЭП.pdf.sig` | `.sig` | подпись PDF | игнорировать |

Правило выбора XML:

1. берутся элементы, у которых имя **заканчивается на `.xml`** (без учёта регистра);
2. каталоги (`is_dir()`) отбрасываются;
3. из оставшихся берётся **первый по алфавиту** (`sorted(..., key=filename)`);
4. если XML несколько — берётся первый, формируется предупреждение;
5. если XML нет — ошибка «в архиве нет XML-файлов».

> `report-…[0].xml.sig` оканчивается на `.sig`, поэтому под фильтр `.xml` не попадает —
> отдельная проверка на `.sig` не нужна.

Порядок элементов внутри ZIP произвольный, полагаться на него нельзя. Файлы `.sig`
не проверяются: подпись не валидируется, криптография в задачу не входит.

## 2. Контракт входа

| параметр | значение |
| :--- | :--- |
| вход | байты файла + имя файла (имя нужно для отчёта и для `displayName`, на `type` не влияет) |
| признак ZIP | первые два байта `0x50 0x4B` (`b"PK"`); иначе содержимое считается «голым» XML |
| кодировка XML | не перекодируется: байты отдаются парсеру (BOM и `<?xml encoding=?>`) |
| лимит файла (ZIP или XML целиком) | **64 МиБ** (`64 * 1024 * 1024`) — защита от zip-бомб |
| лимит XML внутри архива | **256 МиБ** по `ZipInfo.file_size` |
| лимит длины значения | **300** символов после нормализации |
| итог | `type` (строка типа), `method`, `rootTag`, `facts`, `matchedRules`, `member`, `warnings`, `displayName` (отображаемое имя, см. раздел 11) |

Проект отдаёт результат в таком виде (пример реального ответа, значения сокращены):

```json
{
  "type": "Cправка о правах отд. л.",
  "method": "root_tag",
  "methodLabel": "по корневому тегу",
  "rootTag": "extract_rights_individ_available_real_estate_objects",
  "facts": {"paths": 77, "attrs": 0, "pairs": 43, "rulesMatched": 1},
  "matchedRules": [{"description": "путь /extract_rights_individ_available_real_estate_objects"}],
  "rule": null,
  "ruleIndex": null,
  "ruleDescription": "",
  "fileName": "Cправка о правах отд. л._2025-09-11_<ФИО>.zip",
  "displayName": "Справка о правах <ФИО И.О.>",
  "member": "report-8831f775-…-Vedomstvo-2025-09-11-398296-02-01[0].xml",
  "memberCount": 1,
  "members": ["report-8831f775-…-Vedomstvo-2025-09-11-398296-02-01[0].xml"],
  "warnings": []
}
```

Минимально необходимые поля для потребителя: `type` + `method`. `type = null` означает
«не определён» — документ нельзя молча относить к ближайшему классу.

> В проекте список `members` ограничен первыми 50 именами (для отображения в UI),
> поэтому `memberCount` — длина этого списка, а не точное число XML в «многофайловых»
> архивах. На классификацию ограничение не влияет: тип определяется по первому XML.

## 3. Извлечение признаков (нормативно)

Разбирать XML обязательно нужно **так же**, иначе правила не совпадут. Все признаки —
множества (дубликаты схлопываются), индексов в путях нет.

| признак | как строится | пример |
| :--- | :--- | :--- |
| `root_tag` | локальное имя корневого элемента | `extract_cadastral_value_property` |
| `tag_paths` | `"/" + локальные имена через "/"` от корня; корень тоже входит | `/extract_about_property_room/status` |
| `tag_attrs` | путь + `"/@" + локальное имя атрибута` | `/extract_about_property_room/@guid` |
| `tag_values` | пара `(путь, значение)` **только для листовых** элементов | `("/…/params/common_property", "false")` |

Нормативные детали:

1. **Локальное имя** — часть после `}` для «кларковской» записи (`{urn:x}tag` → `tag`);
   для `lxml` это `tag.split("}", 1)[1]`, для `xml.etree` — `startswith("{")`.
2. **Пространства имён игнорируются** во всех путях. В выборке `xmlns` нет ни в одном файле,
   но при их появлении правила продолжат работать.
3. **Лист** — элемент, у которого нет дочерних *элементов*. Текст из одних пробелов
   и переводов строк листом его не делает — просто не даёт пары.
4. **Нормализация значения**: `" ".join(text.split())`, затем обрезка до 300 символов.
   Пустое значение в `tag_values` не попадает.
5. **Пропускаются** комментарии и processing instructions (`node.tag` не `str`);
   их текст в признаки не входит. `tail`-текст не собирается вообще.
6. **Порядок** для артефактов: все списки сортируются (`sorted`), но для проверки правил
   порядок не важен — это множества.

Псевдокод (полностью — в разделе 14):

```text
stack = [(root, "")]
while stack:
    node, prefix = stack.pop()
    name = local_name(node.tag)            # None → пропустить
    path = prefix + "/" + name
    paths.add(path)
    for attr in node.attrib: attrs.add(path + "/@" + local_name(attr))
    children = [c for c in node if local_name(c.tag) is not None]
    if not children:
        value = " ".join((node.text or "").split())[:300]
        if value: pairs.add((path, value))
    else:
        push children in reverse order
```

Семантика условий правила:

| `kind` | проверка | комментарий |
| :--- | :--- | :--- |
| `path` (по умолчанию) | `path ∈ tag_paths` | `if.value` игнорируется (`null`) |
| `attr` | `path ∈ tag_attrs` | `path` включает `"/@attr"` |
| `pair` | `(path, value) ∈ tag_values` | жёсткое сравнение строк после нормализации |

## 4. Порядок применения правил

`apply_order = "first_match_wins"`, три шага:

1. **`root_tag_map`** — если локальное имя корневого тега есть в карте, тип берётся оттуда
   (precision 1.00 на выборке). Остальные правила при этом не применяются.
2. **`rules`** — если `root_tag` неизвестен, перебираются правила **в порядке массива**;
   первое совпавшее правило (`path` / `pair` / `attr`) даёт тип.
3. Иначе `type = null` (`method = "none"`) — «не определён», документ уходит в ручную разметку.

Важные следствия:

- Совпадения по `rules` **вычисляются всегда** (для диагностики в `matchedRules`), но на
  итоговый тип влияют только при неизвестном `root_tag`.
- Порядок правил в массиве значим: специфичное правило должно стоять раньше общего.
  В текущем наборе все 8 правил построены по уникальным корневым путям — конфликтов нет.
- Неизвестный `root_tag` **не** должен автоматически попадать в «ближайший» тип: новый тип
  документа отдаётся на ручную разметку и затем добавляется в карту.

## 5. Слой 1: карта корневых тегов

Один корневой тег = одна схема документа. 9 схем → 5 типов, конфликтов **0**.

| `root_tag` | тип документа | файлов |
| :--- | :--- | ---: |
| `extract_cadastral_value_property` | Кадастр | 47 |
| `extract_about_property_room` | Выписка | 35 |
| `extract_about_contents_documents_title` | Справка о содержании документов | 21 |
| `extract_about_property_land` | Выписка | 8 |
| `extract_base_params_room` | Выписка рег. прав. | 7 |
| `extract_rights_individ_available_real_estate_objects` | Cправка о правах отд. л. | 6 |
| `extract_base_params_land` | Выписка рег. прав. | 6 |
| `extract_about_property_build` | Выписка | 2 |
| `extract_base_params_build` | Выписка рег. прав. | 1 |

Правило «один корневой тег — один тип» здесь **эмпирическое**, а не гарантия формата:
у одного типа (`Выписка`, `Выписка рег. прав.`) может быть несколько схем, но одна схема
не встречается у разных типов. При появлении нового тега карта расширяется вручную.

## 6. Слой 2: резервные правила по путям

Резервный слой включается только при **неизвестном** `root_tag`. Все 8 правил — проверка
наличия корневого пути, поэтому фактически это второй способ задать ту же карту
(«если корень называется так»). Нужен для случаев, когда локальное имя корня изменилось,
но структура документа осталась прежней.

| № | если присутствует путь | то тип | precision | recall | coverage | support |
| ---: | :--- | :--- | ---: | ---: | ---: | ---: |
| 1 | `/extract_cadastral_value_property` | Кадастр | 1.00 | 1.00 | 0.3534 | 47 |
| 2 | `/extract_about_property_room` | Выписка | 1.00 | 0.7778 | 0.2632 | 35 |
| 3 | `/extract_about_contents_documents_title` | Справка о содержании документов | 1.00 | 1.00 | 0.1579 | 21 |
| 4 | `/extract_about_property_land` | Выписка | 1.00 | 0.1778 | 0.0602 | 8 |
| 5 | `/extract_base_params_room` | Выписка рег. прав. | 1.00 | 0.5000 | 0.0526 | 7 |
| 6 | `/extract_base_params_land` | Выписка рег. прав. | 1.00 | 0.4286 | 0.0451 | 6 |
| 7 | `/extract_rights_individ_available_real_estate_objects` | Cправка о правах отд. л. | 1.00 | 1.00 | 0.0451 | 6 |
| 8 | `/extract_about_property_build` | Выписка | 1.00 | 0.0444 | 0.0150 | 2 |

- `precision` — доля файлов типа среди совпавших (все 1.00, ложных срабатываний нет).
- `recall` — доля файлов типа, пойманных этим правилом (низкая у редких схем — они
  покрываются своими правилами выше по списку).
- `coverage` — доля правила среди всех файлов (support / 133).

Схема `extract_base_params_build` (1 файл) в правила не попала из-за порога
`support ≥ 2`; её закрывает только `root_tag_map`. Если в другом проекте правила
применяются **без** карты корней, добавьте для неё правило в самое начало списка:

```json
{"if": {"kind": "path", "path": "/extract_base_params_build", "value": null},
 "then": "Выписка рег. прав.", "precision": 1.0, "recall": 1.0, "coverage": 0.0075,
 "support": 1, "matched_types": ["Выписка рег. прав."]}
```

Оценка без `root_tag_map` (только правила): in-sample 132/133, hold-out 27/27.
С `root_tag_map` (гибрид): 133/133.

## 7. Формат `rules.json`

Файл правил — обычный JSON (UTF-8). Поля:

| поле | тип | назначение |
| :--- | :--- | :--- |
| `schema_version` | int | версия формата (сейчас `1`) |
| `generated_at` | str | ISO-8601 UTC, когда правила пересобраны |
| `dataset` | str | имя датасета, на котором построены правила |
| `n_files` | int | число архивов в датасете |
| `apply_order` | str | всегда `"first_match_wins"` |
| `pipeline` | list[str] | текстовое описание шагов (для UI) |
| `types` | obj | тип → число файлов в датасете |
| `root_tag_map` | obj | `root_tag` → тип (слой 1) |
| `rules` | list | упорядоченные правила (слой 2) |
| `rules[].if` | obj | условие: `kind` (`path` / `pair` / `attr`), `path`, `value` |
| `rules[].then` | str | тип документа при совпадении |
| `rules[].precision` / `recall` / `coverage` / `support` | number | метрики правила на датасете |
| `rules[].matched_types` | list[str] | какие типы покрывает правило |
| `evaluation` | obj | метрики схем (`holdout`, `in_sample`, `hybrid`, `tree`) |

Требования к потребителю:

- `kind` может отсутствовать → считается `path`; неизвестный `kind` обрабатывать как `path`;
- `value` имеет смысл только при `kind = "pair"`;
- порядок массива `rules` **сохранять** (первое совпадение выигрывает);
- отсутствие `root_tag_map` не критично, но снижает качество (см. раздел 6).

Готовый файл для копирования (без ключа `pipeline` — он нужен только для отображения
шагов в UI, и без `tree`-метрик дерева, которое в правилах не используется):

```json
{
  "schema_version": 1,
  "generated_at": "2026-11-10T03:59:38Z",
  "dataset": "dataset.jsonl",
  "n_files": 133,
  "apply_order": "first_match_wins",
  "types": {
    "Кадастр": 47,
    "Выписка": 45,
    "Справка о содержании документов": 21,
    "Выписка рег. прав.": 14,
    "Cправка о правах отд. л.": 6
  },
  "root_tag_map": {
    "extract_cadastral_value_property": "Кадастр",
    "extract_about_property_room": "Выписка",
    "extract_about_contents_documents_title": "Справка о содержании документов",
    "extract_about_property_land": "Выписка",
    "extract_base_params_room": "Выписка рег. прав.",
    "extract_rights_individ_available_real_estate_objects": "Cправка о правах отд. л.",
    "extract_base_params_land": "Выписка рег. прав.",
    "extract_about_property_build": "Выписка",
    "extract_base_params_build": "Выписка рег. прав."
  },
  "rules": [
    {"if": {"kind": "path", "path": "/extract_cadastral_value_property", "value": null},
     "then": "Кадастр", "precision": 1.0, "coverage": 0.3534, "support": 47, "recall": 1.0,
     "matched_types": ["Кадастр"]},
    {"if": {"kind": "path", "path": "/extract_about_property_room", "value": null},
     "then": "Выписка", "precision": 1.0, "coverage": 0.2632, "support": 35, "recall": 0.7778,
     "matched_types": ["Выписка"]},
    {"if": {"kind": "path", "path": "/extract_about_contents_documents_title", "value": null},
     "then": "Справка о содержании документов", "precision": 1.0, "coverage": 0.1579,
     "support": 21, "recall": 1.0, "matched_types": ["Справка о содержании документов"]},
    {"if": {"kind": "path", "path": "/extract_about_property_land", "value": null},
     "then": "Выписка", "precision": 1.0, "coverage": 0.0602, "support": 8, "recall": 0.1778,
     "matched_types": ["Выписка"]},
    {"if": {"kind": "path", "path": "/extract_base_params_room", "value": null},
     "then": "Выписка рег. прав.", "precision": 1.0, "coverage": 0.0526, "support": 7,
     "recall": 0.5, "matched_types": ["Выписка рег. прав."]},
    {"if": {"kind": "path", "path": "/extract_base_params_land", "value": null},
     "then": "Выписка рег. прав.", "precision": 1.0, "coverage": 0.0451, "support": 6,
     "recall": 0.4286, "matched_types": ["Выписка рег. прав."]},
    {"if": {"kind": "path", "path": "/extract_rights_individ_available_real_estate_objects", "value": null},
     "then": "Cправка о правах отд. л.", "precision": 1.0, "coverage": 0.0451, "support": 6,
     "recall": 1.0, "matched_types": ["Cправка о правах отд. л."]},
    {"if": {"kind": "path", "path": "/extract_about_property_build", "value": null},
     "then": "Выписка", "precision": 1.0, "coverage": 0.015, "support": 2, "recall": 0.0444,
     "matched_types": ["Выписка"]}
  ],
  "evaluation": {
    "holdout": {"n": 27, "correct": 27, "unmatched": 0, "wrong": 0, "accuracy": 1.0, "coverage": 1.0},
    "in_sample": {"n": 133, "correct": 132, "unmatched": 1, "wrong": 0, "accuracy": 0.9925, "coverage": 0.9925},
    "hybrid": {"n": 133, "correct": 133, "unmatched": 0, "wrong": 0, "accuracy": 1.0, "coverage": 1.0}
  }
}
```

> Строки типов нужно сравнивать **побайтно**: в «Cправка о правах отд. л.» первый символ —
> латинская `C` (U+0043), а не кириллическая `С` (U+0421). Такое написание пришло из имён
> файлов и закреплено в правилах. Если в другом проекте типы нормализуются, сопоставление
> с `rules.json` должно это учитывать.

## 8. Справочник схем (по `root_tag`)

«Обязательные дочерние L1» — теги первого уровня, которые присутствуют **во всех** файлах
схемы. «Общих путей» — сколько путей совпадает у всех файлов схемы (устойчивая подпись).
Остальные дети встречаются не всегда — они перечислены отдельно.

| `root_tag` | тип | n | обязательные дети L1 | общих путей | корневые атрибуты |
| :--- | :--- | ---: | :--- | ---: | :--- |
| `extract_cadastral_value_property` | Кадастр | 47 | `base_data`, `date_available_information`, `details_request`, `details_statement` | 11 | — |
| `extract_about_property_room` | Выписка | 35 | `details_request`, `details_statement`, `recipient_statement`, `room_record`, `status` | 41 | `@guid`, `@qr` (32 из 35) |
| `extract_about_contents_documents_title` | Справка о содержании документов | 21 | `base_data`, `details_request`, `details_statement`, `legal_documents`, `recipient_statement` | 16 | — |
| `extract_about_property_land` | Выписка | 8 | `details_request`, `details_statement`, `land_record`, `recipient_statement`, `right_records`, `status` | 72 | `@guid`, `@qr` (8 из 8) |
| `extract_base_params_room` | Выписка рег. прав. | 7 | `details_request`, `details_statement`, `recipient_statement`, `right_records`, `room_record`, `status` | 89 | `@guid`, `@qr` (1 из 7) |
| `extract_base_params_land` | Выписка рег. прав. | 6 | `details_request`, `details_statement`, `land_record`, `recipient_statement`, `right_records`, `status` | 87 | — |
| `extract_rights_individ_available_real_estate_objects` | Cправка о правах отд. л. | 6 | `base_data`, `details_request`, `details_statement`, `recipient_statement` | 77 | — |
| `extract_about_property_build` | Выписка | 2 | `build_record`, `details_request`, `details_statement`, `recipient_statement`, `status` | 59 | `@guid`, `@qr` (1 из 2) |
| `extract_base_params_build` | Выписка рег. прав. | 1 | `build_record`, `details_request`, `details_statement`, `recipient_statement`, `right_records`, `status` | 111 | — |

Необязательные дети L1 (наблюдались хотя бы в одном файле схемы):

| `root_tag` | необязательные дети L1 |
| :--- | :--- |
| `extract_cadastral_value_property` | `cost` |
| `extract_about_property_room` | `right_records`, `restrict_records` |
| `extract_about_contents_documents_title` | — |
| `extract_about_property_land` | `restrict_records`, `deal_records`, `claim_records` |
| `extract_base_params_room` | `right_records` |
| `extract_base_params_land` | `claim_records` |
| `extract_rights_individ_available_real_estate_objects` | — |
| `extract_about_property_build` | `right_records` |
| `extract_base_params_build` | — (единственный файл схемы) |

Замечания по схеме:

- **Атрибуты есть только у корня** и только `guid` / `qr`. Значения — идентификаторы
  конкретной выдачи, поэтому в правилах используется лишь **факт наличия** атрибута
  (`kind = "attr"`), если это когда-нибудь понадобится.
- `extract_about_property_room` и `extract_about_property_land` содержат `restrict_records`
  (сведения об ограничениях), `extract_about_property_land` — ещё и координаты участка
  (`contours_location` — 6 из 8 файлов, `object_parts` — 4 из 8 → `ordinates`). Ветка
  `land_record` самая широкая: 183 пути из 307 в этой схеме (у `room_record` — 134 из 211).
- `extract_cadastral_value_property` — единственная схема, где `cost` лежит **на первом
  уровне** (`/{root}/cost`, 44 из 47) вместе с `date_available_information` (47 из 47);
  в остальных схемах стоимость лежит внутри записи — `…/room_record/cost`,
  `…/land_record/cost`, `…/build_record/cost`.
- `extract_about_contents_documents_title` — единственная схема с `legal_documents`
  (перечень правоустанавливающих документов) и `base_data/room_record/object/common_data`.
- Тип `Выписка` объединяет 3 схемы (`…_room`, `…_land`, `…_build`), тип
  `Выписка рег. прав.` — 3 схемы (`…_room`, `…_land`, `…_build`). Различие между типами —
  в префиксе корня: `extract_about_*` → «Выписка», `extract_base_params_*` → «Выписка рег. прав.».
  Это правило работает и для новых схем с теми же префиксами.

## 9. Справочник типов документов

Заголовки типов для интерфейса и правила переименования выдачи — в разделе 11.

### Кадастр — 47 файлов

- Схема: `extract_cadastral_value_property` (единственная).
- Подпись: корень + `date_available_information` (47/47) + `cost` на первом уровне (44/47);
  дети `cost` у присутствующих файлов: `application_date`, `approvement_document_date`,
  `approvement_document_number`, `determination_date`, `registration_date`, `value` (44/44).
- Внутри `base_data` лежит запись объекта: `room_record` (37), `land_record` (7),
  `build_record` (3).
- Коды `object/common_data/type/code`: `002001003000` «Помещение» — 37,
  `002001001000` «Земельный участок» — 7, `002001002000` «Здание» — 3.

### Выписка — 45 файлов

- Схемы: `extract_about_property_room` (35), `extract_about_property_land` (8),
  `extract_about_property_build` (2).
- Подпись: префикс `extract_about_` + `details_statement/group_top_requisites` (45/45)
  + одна из записей `room_record` / `land_record` / `build_record`.
- `room_record` (35/35): `params/common_property = false`, `params/purpose/value` («Жилое» 30,
  «Нежилое» 5), `location_in_build/level/floor_type/code = 01` и `floor_type/value = Этаж`,
  `cost/value`, `record_info`, `cad_links` (34/35), `type/code = 002001003000`.
- `land_record` (8/8): `params/area`, `params/category`, `params/permitted_use`,
  `address_location`, `cost/value`, `record_info`; координаты (`contours_location` /
  `object_parts` → `ordinates`) — в 6 из 8.
- `build_record` (2/2): `params/area`, `params/floors`, `params/year_built`,
  `address_location`, `cad_links`, `cost/value`, `record_info`.
- `status` (45/45): «…актуальные, ранее учтенные» (31 / 5 / 1) либо «…актуальные» (4 / 3 / 1)
  по схемам room / land / build.

### Справка о содержании документов — 21 файл

- Схема: `extract_about_contents_documents_title`.
- Подпись: `legal_documents/legal_document` (21/21) + `base_data` (21/21) + `recipient_statement`.
- Запись объекта лежит внутри `base_data`: `room_record` в 16 из 21, остальные —
  `build_record` (2), `land_record` (2), `construction_record` (1). У записи есть
  `object/common_data/type/code` и `type/value`, причём `type/value` здесь в **машинном**
  виде: `room_record`, `build_record`, `land_record`, `construction_record`.

### Выписка рег. прав. — 14 файлов

- Схемы: `extract_base_params_room` (7), `extract_base_params_land` (6),
  `extract_base_params_build` (1).
- Подпись: префикс `extract_base_params_` + `right_records/right_record` (7/7, 6/6, 1/1)
  + одна из записей `room_record` / `land_record` / `build_record`.
- `right_records/right_record` содержит `underlying_documents/underlying_document`
  (7/7, 6/6, 1/1); `right_holders/right_holder` встречается у room/land/build и содержит
  паспортные данные — в правила не берётся.
- `room_record` (7/7): `params/common_property = false`, `params/purpose/value` («Жилое» 7),
  `location_in_build/level/floor_type/code = 01`, `cad_links/old_numbers/old_number`
  (`number_type/value`: «Инвентарный номер» 7, «Условный номер» 6, «Кадастровый номер» 1),
  `cost/value`, `record_info`.
- `land_record` (6/6): `address_location`, `params/area`, `params/category`,
  `params/permitted_use`, `cost/value`, `record_info`; `cad_links` — 3/6, координаты — 3/6.
- `build_record` (1/1): `address_location`, `params/floors`, `params/year_built`,
  `cad_links`, `cost/value`, `record_info`.

### Cправка о правах отд. л. — 6 файлов

- Схема: `extract_rights_individ_available_real_estate_objects`.
- Подпись: `base_data/room_records/room_record` (6/6; множественное `room_records` —
  отличие от остальных схем) + `right_record` внутри записи (6/6).
- `room_record` (6/6): `params/common_property = false`, `params/purpose/value` («Жилое» —
  7 записей, «Нежилое» — 1), `record_info`, `type/code = 002001003000`.
- В одном файле встречаются все ветки сразу: `room_records`, `land_records`,
  `build_records`, `construction_records` (коды `002001003000`, `002001001000`,
  `002001002000`, `002001004000`); в остальных 5 — только `room_records`.
- `right_holders` в этой схеме нет — паспортных данных в выборке не встретилось.
- Класс самый маленький (6 файлов) — метрики по нему наименее устойчивы.

## 10. Признаки, которые нельзя зашивать в правила

Правила построены **только по структуре** (пути и коды), значения-«данные» запрещены.
Причины — на выборке из 133 файлов:

| категория | факт | почему нельзя |
| :--- | :--- | :--- |
| текстовые значения (адреса, ФИО, наименования) | 1792 пары с кириллицей из 12276 (14.6%) | меняются от документа к документу |
| высококардинальные пути | координаты `ordinates/ordinate/x` — 1489 значений, `y` — 1476, `num_geopoint` — 897 | уникальны, запоминание бессмысленно |
| даты и регистрационные номера | `details_request/date_received_request` — 40 значений на 133 файла, `registration_number` — 119 значений на 120 файлов | привязаны к конкретной выдаче |
| региональные значения | `region/code = 02`, `region/value = Республика Башкортостан`, `city/name_city = Салават`, `organ_registr_rights` — «Филиал публично-правовой компании „Роскадастр“ по Республике Башкортостан» (120) или «Управление Росреестра по Республике Башкортостан» (13), `recipient_statement = <нотариус>` | выборка собрана по одному региону |
| идентификаторы выдачи | `@guid`, `@qr` | уникальны; допустим только **факт наличия** атрибута |

Практические ограничения, зашитые в генератор правил:

- пара `(путь, значение)` участвует в отборе только если у пути **≤ 20** уникальных значений;
- правило должно иметь `support ≥ 2` и `precision ≥ 0.9`;
- поля с признаками персональных данных (ФИО, адреса) исключены из правил;
- значения в отчётах обрезаются до 200 символов, ФИО-подобные фрагменты заменяются на `<ФИО>`.

Допустимые значения-«коды» (их можно использовать как `kind = "pair"` в другом регионе):

| путь (сокращённо) | значение | документов |
| :--- | :--- | ---: |
| `…/object/common_data/type/code` | `002001003000` — помещение | 101 |
| `…/object/common_data/type/code` | `002001001000` — земельный участок | 24 |
| `…/object/common_data/type/code` | `002001002000` — здание | 9 |
| `…/object/common_data/type/code` | `002001004000` — сооружение | 2 |
| `…/room_record/params/common_property` | `false` | 48 (35 + 7 + 6) |
| `…/room_record/location_in_build/level/floor_type/code` | `01` | 42 (35 + 7) |
| `…/room_record/location_in_build/level/floor_type/value` | `Этаж` | 42 (35 + 7) |
| `…/room_record/cad_links/old_numbers/old_number/number_type/value` | `Инвентарный номер` | 40 (33 + 7) |

- Коды `type/code` устойчивы по всем схемам; сумма больше 133, потому что в одном файле
  бывает несколько записей (например, все 4 вида объектов).
- У `type/value` два стиля записи: машинный (`room_record`) и русский («Помещение»),
  поэтому как признак надёжнее именно `type/code`.
- `old_number` встречается не всегда (`number_type` — 33/35 и 7/7), остальные значения
  того же пути — «Условный номер» и «Кадастровый номер».

Даже эти значения стоит применять как **дополнительное** подтверждение, а не как
единственное условие: коды версий схемы могут меняться.

## 11. Имя файла: подсказка, а не правило

Шаблон имени архива в выборке: `<тип документа>_<дата ISO>_<объект>.zip`, например
`Кадастр_2025-10-17_Помещение_<адрес>.zip`, `Выписка рег. прав._2025-08-27_Квартира_<адрес>(1).zip`.

- Тип для разметки датасета извлекается как `basename.split("_", 1)[0].strip()`;
  если `_` нет — тип не определён.
- **Для классификации имя файла использовать нельзя**: это целевая переменная датасета
  (утечка). В другом проекте имя допустимо только как подсказка/фолбэк с явной пометкой
  «из имени», если других источников нет.
- Суффикс `(N)` означает копию: в выборке 4 таких архива — при обучении они завышают
  метрики, при инференсе на тип не влияют.
- В именах типов встречается смешанная раскладка: `Cправка о правах отд. л.` начинается
  с латинской `C`. При сравнении имён с типами из `rules.json` это надо учитывать
  (нормализация регистра не поможет — буквы визуально одинаковые).
- Адрес в имени сокращается: «Российская Федерация» не пишется (вместе с прилегающей
  запятой), «Республика» заменяется на «Респ.» без пробела после точки:
  `…_Комната_Российская Федерация, Республика Башкортостан, г.о. город Салават, …`
  → `…_Комната_Респ.Башкортостан, г.о. город Салават, …`. Сокращение наследует
  `displayName` — он собирается из имени файла («Выписка из ЕГРН о правах
  Респ.Башкортостан, …»). В портале правило реализовано в
  `app/adapters/mail_receiver.py` — `_short_address()`.

### Правила переименования (отображаемое имя)

Классификация и переименование — разные задачи. `displayName` — поле ответа «только для
интерфейса»: оно собирается из **имени файла** уже после того, как тип определён по XML,
и на результат классификации не влияет. Формула: `<заголовок типа> <хвост имени>`.

| тип (`type`) | заголовок | хвост | было → стало |
| :--- | :--- | :--- | :--- |
| `Кадастр` | Справка о стоимости | адрес | `Кадастр_2025-09-18_Помещение_ул. Ленина, д. 37, кв. 80.zip` → `Справка о стоимости ул. Ленина, д. 37, кв. 80` |
| `Выписка` | Выписка ЕГРН | адрес | `Выписка_2025-07-10_Квартира_ул. Бочкарева, д. 8, кв. 53.zip` → `Выписка ЕГРН ул. Бочкарева, д. 8, кв. 53` |
| `Выписка рег. прав.` | Выписка ЕГРН о правах | адрес | `…_Квартира_б-р. Юлаева, д. 23А, кв. 120(1).zip` → `Выписка ЕГРН о правах б-р. Юлаева, д. 23А, кв. 120` |
| `Справка о содержании документов` | Справка о документах | адрес | `…_Квартира_ул. Ленина, д. 48, кв. 26.zip` → `Справка о документах ул. Ленина, д. 48, кв. 26` |
| `Cправка о правах отд. л.` | Справка о правах | ФИО → «Фамилия И.О.» | `…_Миньков Владимир Александрович.zip` → `Справка о правах Миньков В.А.` |

Шаги:

1. отбросить расширение `.zip` / `.xml` (регистр не важен) и суффикс копии `(N)`:
   `…кв. 120(1).zip` → `…кв. 120`;
2. разбить по `_`; первый сегмент — «сырой» тип. Если он не из списка известных
   (`Кадастр`, `Выписка`, `Выписка рег. прав.`, `Справка о содержании документов`,
   `Cправка о правах отд. л.` — принимаются обе раскладки первой буквы), имя **не меняется**;
3. выбросить сегмент-дату (`YYYY-MM-DD`) и сегмент-тип объекта: `Квартира`, `Комната`,
   `Помещение`, `Здание`, `Дом`, `Сооружение`, `Земельный участок`, `Зем. участок`,
   `Зем. уч.`, `Зем.уч.`, `З. уч.`, `Объект незавершённого строительства`,
   `Машино-место`, `Машиноместо`, `Гараж`, `Гаражный бокс`;
4. склеить остаток через пробел, схлопнуть повторные пробелы, убрать пробел перед
   запятой/точкой с запятой и висящие `,` / `;` по краям;
5. если остаток похож на ФИО (2–3 слова только из букв и дефисов, каждое с заглавной
   буквы), сократить до «Фамилия И.О.»: первая буква имени и отчества + точка, между
   инициалами пробела нет (`Миньков Владимир Александрович` → `Миньков В.А.`);
6. приписать заголовок типа. Если хвост пуст — остаётся только заголовок.

Крайние случаи из выборки:

| имя файла | `displayName` | почему |
| :--- | :--- | :--- |
| `…_2025-11-26_Зем. уч._ул. Абсалямова, д. 10(1).zip` | Выписка ЕГРН о правах ул. Абсалямова, д. 10 | сняты `Зем. уч.` и `(1)` |
| `…_2025-12-03_Зем. уч._,.zip` | Выписка ЕГРН о правах | в хвосте были только объект и запятая |
| `…_2026-02-03_ г.о. г. Салават, …` | Выписка ЕГРН о правах г.о. г. Салават, … | лишний пробел в сегменте убран |
| `…_Квартира_улица  Вокзальная, гараж № 58, …` | … улица Вокзальная, гараж № 58, … | двойной пробел схлопнут |
| `scan_001.zip` | `scan_001.zip` | имя не по шаблону — не трогаем |
| пустое имя (`name=""`) | `""` | нечего разбирать |

Эталонная реализация (stdlib, без зависимостей):

```python
import re

DISPLAY_TITLES = {
    "Кадастр": "Справка о стоимости",
    "Выписка": "Выписка ЕГРН",
    "Выписка рег. прав.": "Выписка ЕГРН о правах",
    "Справка о содержании документов": "Справка о документах",
    "Cправка о правах отд. л.": "Справка о правах",   # латинская C — как в rules.json
}
PREFIXES = set(DISPLAY_TITLES) | {"Справка о правах отд. л."}
OBJECT_WORDS = {
    "квартира", "комната", "помещение", "здание", "дом", "сооружение",
    "земельный участок", "зем. участок", "зем. уч.", "зем.уч.", "з. уч.",
    "объект незавершенного строительства", "объект незавершённого строительства",
    "машино-место", "машиноместо", "гараж", "гаражный бокс",
}
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")     # дата выдачи в имени
COPY = re.compile(r"\s*\(\d+\)\s*$")          # копия: «… (1)»
FIO = re.compile(r"^[А-ЯЁ][а-яё-]+(?: [А-ЯЁ][а-яё-]+){1,2}$")


def display_name(file_name: str, doc_type: str | None) -> str:
    """Заголовок типа + адрес или «Фамилия И.О.»; имя не по шаблону не трогаем."""
    original = file_name.strip()
    if not original:
        return doc_type or ""
    title = DISPLAY_TITLES.get(doc_type or "", doc_type or "")
    base = COPY.sub("", re.sub(r"\.(?:zip|xml)$", "", original, flags=re.IGNORECASE))
    parts = [part.strip() for part in base.split("_") if part.strip()]
    if len(parts) < 2 or parts[0] not in PREFIXES:
        return original
    tail = " ".join(
        part for part in parts[1:]
        if not DATE.match(part) and part.lower() not in OBJECT_WORDS
    )
    tail = re.sub(r"\s+([,;])", r"\1", " ".join(tail.split())).strip(" ,;")
    if tail and FIO.match(tail):
        words = tail.split()
        tail = f"{words[0]} {''.join(word[0].upper() + '.' for word in words[1:3])}"
    return f"{title} {tail}".strip() if title else original
```

Заголовки и словари — единственное, что нужно править при переносе: `DISPLAY_TITLES`
(тип → заголовок) и `OBJECT_WORDS` (слова-типы объектов).

Так как источник — имя файла, это **не часть правил классификации**: при переносе в другой
проект поле можно не реализовывать, игнорировать или заменить своим форматированием.

## 12. Ошибки, предупреждения, edge-cases

| ситуация | поведение | сообщение / признак |
| :--- | :--- | :--- |
| пустой файл (0 байт) | ошибка, классификация не выполняется | `файл пустой` |
| файл больше 64 МиБ | ошибка до разбора | `файл слишком большой: N байт` |
| битый ZIP | ошибка | `не удалось открыть ZIP: <причина>` |
| ZIP без `.xml` | ошибка | `в архиве нет XML-файлов` |
| XML внутри ZIP больше 256 МиБ | ошибка по `file_size` до распаковки | `XML слишком большой: N байт` |
| несколько `.xml` в архиве | **не ошибка**: берётся первый по алфавиту | `warnings: ["В архиве несколько XML-файлов (N), взят первый: …"]` |
| битый/невалидный XML | ошибка | `не удалось разобрать XML: <тип>: <текст>` |
| XML без объявления кодировки в не-UTF8 | зависит от парсера; рекомендуется передавать байты как есть | — |
| XML с пространствами имён | работает: пути строятся по локальным именам | — |
| комментарии / PI в XML | пропускаются | — |
| пустые листовые теги | пара `(путь, "")` не создаётся | — |
| неизвестный `root_tag` и ни одного правила | `type = null`, `method = "none"` | «не определён» → ручная разметка |
| «голый» XML вместо ZIP | поддерживается: разбирается напрямую | `member = ""`, `memberCount = 1` |
| имя файла не по шаблону `<тип>_<дата>_…` | классификация не страдает | `displayName` = имя файла как есть |
| `type = null` («не определён») | переименование не применяется (нечем назвать) | `displayName` = имя файла как есть |
| в хвосте имени только дата/объект | ошибки нет | `displayName` = только заголовок типа |

Рекомендуемая политика для потребителя: ошибки разбора — отдельный статус (не «не определён»),
`type = null` без ошибки — очередь ручной разметки, предупреждения — в лог, но результат
классификации остаётся валидным.

## 13. Метрики качества

| схема оценки | n | верно | ошибок | не определено | accuracy | coverage |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| hold-out (20%, `stratify`, `random_state=42`), только `rules` | 27 | 27 | 0 | 0 | **1.000** | 1.000 |
| in-sample, только `rules` | 133 | 132 | 0 | 1 | 0.9925 | 0.9925 |
| гибрид (`root_tag_map` → `rules`) | 133 | 133 | 0 | 0 | **1.000** | 1.000 |

- Единственный файл, не покрытый правилами второго слоя, — архив схемы
  `extract_base_params_build` (1 экземпляр): его закрывает `root_tag_map`.
- Ложных срабатываний нет ни в одной схеме (`wrong = 0`), все ошибки — пропуски.
- Для сравнения: `DecisionTreeClassifier(max_depth=5)` на 3404 бинарных признаках даёт
  5-fold CV 0.977 ± 0.031 и hold-out 1.000. Дерево в правилах не используется —
  оно приведено как ориентир «потолка» качества.
- Классы с малым объёмом: `Cправка о правах отд. л.` — 6 файлов,
  `extract_base_params_build` — 1 файл, `extract_about_property_build` — 2 файла.
  Метрики по ним нестабильны, при расширении выборки правила нужно пересобрать.

## 14. Эталонная реализация (только stdlib)

Код ниже воспроизводит правила один в один: разбор ZIP (`zipfile`), построение признаков
(`xml.etree.ElementTree`), применение `root_tag_map` → `rules` → «не определён».
Переименование (`displayName`) в него не входит — отдельный сниппет в разделе 11.

```python
from __future__ import annotations

import io
import json
import zipfile
from typing import Any

MAX_ZIP_BYTES = 64 * 1024 * 1024        # общий размер файла
MAX_XML_BYTES = 256 * 1024 * 1024       # размер XML внутри архива
MAX_VALUE_LEN = 300                     # обрезка значения


def _local(tag: Any) -> str | None:
    """Локальное имя тега/атрибута без пространства имён."""
    if not isinstance(tag, str):
        return None
    return tag.split("}", 1)[1] if tag.startswith("{") else tag


def _read_zip(data: bytes) -> tuple[bytes, str, list[str]]:
    """Достать XML из ZIP: (байты, имя выбранного члена, все XML-члены)."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        members = sorted(
            (i for i in archive.infolist()
             if not i.is_dir() and i.filename.lower().endswith(".xml")),
            key=lambda i: i.filename,
        )
        if not members:
            raise ValueError("в архиве нет XML-файлов")
        member = members[0]
        if member.file_size > MAX_XML_BYTES:
            raise ValueError(f"XML слишком большой: {member.file_size} байт")
        return archive.read(member), member.filename, [m.filename for m in members]


def collect_features(xml: bytes) -> dict[str, Any]:
    """Признаки документа: rootTag, paths, attrs, pairs (как analyze.collect_features)."""
    import xml.etree.ElementTree as ET  # при наличии lxml можно использовать его

    root = ET.fromstring(xml)
    paths: set[str] = set()
    attrs: set[str] = set()
    pairs: set[tuple[str, str]] = set()

    stack: list[tuple[Any, str]] = [(root, "")]
    while stack:
        node, prefix = stack.pop()
        name = _local(node.tag)
        if name is None:                     # комментарии, processing instructions
            continue
        path = f"{prefix}/{name}"
        paths.add(path)
        for attr in node.attrib:
            attr_name = _local(attr)
            if attr_name is not None:
                attrs.add(f"{path}/@{attr_name}")
        children = [child for child in node if _local(child.tag) is not None]
        if not children:
            text = " ".join((node.text or "").split())[:MAX_VALUE_LEN]
            if text:
                pairs.add((path, text))
            continue
        for child in reversed(children):
            stack.append((child, path))
    return {"rootTag": _local(root.tag) or "", "paths": paths,
            "attrs": attrs, "pairs": pairs}


def _matches(cond: dict[str, Any], feats: dict[str, Any]) -> bool:
    """Проверить одно условие правила."""
    kind = cond.get("kind", "path")
    if kind == "pair":
        return (cond["path"], cond["value"]) in feats["pairs"]
    if kind == "attr":
        return cond["path"] in feats["attrs"]
    return cond["path"] in feats["paths"]


def classify(data: bytes, rules: dict[str, Any]) -> dict[str, Any]:
    """Определить тип документа по байтам ZIP (или «голого» XML)."""
    if not data:
        raise ValueError("файл пустой")
    if len(data) > MAX_ZIP_BYTES:
        raise ValueError(f"файл слишком большой: {len(data)} байт")
    if data[:2] == b"PK":
        xml, member, members = _read_zip(data)
        warnings = ([f"в архиве {len(members)} XML, взят первый: {member}"]
                    if len(members) > 1 else [])
    else:
        xml, member, members, warnings = data, "", [""], []

    feats = collect_features(xml)
    root_tag = feats["rootTag"]
    matched = [r for r in rules["rules"] if _matches(r.get("if", {}), feats)]

    mapped = rules["root_tag_map"].get(root_tag)
    if mapped is not None:
        doc_type, method = mapped, "root_tag"
    elif matched:
        doc_type, method = matched[0]["then"], "rule"
    else:
        doc_type, method = None, "none"

    return {
        "type": doc_type,
        "method": method,
        "rootTag": root_tag,
        "facts": {"paths": len(feats["paths"]), "attrs": len(feats["attrs"]),
                  "pairs": len(feats["pairs"]), "rulesMatched": len(matched)},
        "member": member,
        "memberCount": len(members),
        "warnings": warnings,
    }


if __name__ == "__main__":
    import sys

    with open("rules.json", encoding="utf-8") as fh:
        rules = json.load(fh)
    for path in sys.argv[1:]:                      # py classify.py <файл.zip> [...]
        with open(path, "rb") as fh:
            result = classify(fh.read(), rules)
        print(f"{path}: {result['type']} ({result['method']})")
```

Проверка этого кода на доступных архивах (4 шт.) против эталона проекта
`doc_type.classify_bytes()`:

| архив | тип | метод | paths | attrs | pairs | совпало |
| :--- | :--- | :--- | ---: | ---: | ---: | :--- |
| `Cправка о правах отд. л._2025-09-11_<ФИО>.zip` | Cправка о правах отд. л. | `root_tag` | 77 | 0 | 43 | да |
| `Выписка рег. прав._2025-08-27_Квартира_<адрес>(1).zip` | Выписка рег. прав. | `root_tag` | 136 | 0 | 92 | да |
| `Кадастр_2025-10-17_Помещение_<адрес>.zip` | Кадастр | `root_tag` | 54 | 0 | 31 | да |
| `Справка о содержании документов_2025-01-23_Квартира_<адрес>.zip` | Справка о содержании документов | `root_tag` | 55 | 0 | 29 | да |

Негативные сценарии (проверены): ZIP без XML → `ValueError: в архиве нет XML-файлов`;
не XML и не ZIP → ошибка парсера; XML с неизвестным корнем → `type=None`, `method="none"`;
XML с пространством имён → пути строятся по локальным именам, атрибут попал в `attrs`.

## 15. Чек-лист интеграции в другой проект

1. Положить JSON из раздела 7 рядом с кодом (имя любое, например `rules.json`);
   читать как UTF-8 (`ensure_ascii=False` при записи).
2. Реализовать чтение ZIP: фильтр `filename.lower().endswith(".xml")`, `not is_dir()`,
   сортировка по имени, первый элемент.
3. Реализовать построение признаков строго по разделу 3 (локальные имена, пути без индексов,
   пары только для листьев, нормализация пробелов, обрезка 300).
4. Применять в порядке: `root_tag_map` → `rules` (в порядке массива) → `None`.
5. Не использовать имя файла и текстовые значения как правила.
6. Отделять «ошибку разбора» от «не определён»: первое — алерт, второе — ручная разметка.
7. Если нужны «человеческие» имена — добавить `displayName` по разделу 11 (одна функция,
   необязательный шаг).
8. Логировать: `type`, `method`, `rootTag`, `facts`, `matchedRules`, `warnings`,
   длительность и размер файла.
9. Мониторить долю `method = "none"` и распределение типов; резкое изменение — сигнал
   о новой схеме (см. раздел 17).

Набор тестов, который стоит перенести (поведение проверено в этом проекте):

| тест | ожидание |
| :--- | :--- |
| реальные архивы всех 9 схем | `type` совпадает с ожидаемым, `method = "root_tag"` |
| ZIP без XML (только `.txt`) | ошибка «в архиве нет XML-файлов» |
| ZIP с двумя XML | предупреждение, берётся первый по алфавиту |
| XML с `xmlns` и теми же локальными именами | тот же результат, что без `xmlns` |
| XML с неизвестным корнем | `type = None`, `method = "none"`, без исключения |
| XML с пустыми листьями и `tail`-текстом | пустые пары не появляются, результат не меняется |
| файл 0 байт | ошибка «файл пустой» |
| HTML/PDF вместо ZIP | ошибка парсера, не «не определён» |
| `Кадастр_…_Помещение_<адрес>.zip` | `displayName = "Справка о стоимости <адрес>"` |
| `Cправка о правах отд. л._…_<ФИО>.zip` | `displayName = "Справка о правах <Фамилия И.О.>"` |
| имя не по шаблону (`scan.zip`) | `displayName` совпадает с именем файла |

## 16. Приватность

- Правила используют только **структуру** XML (имена тегов и пути), полные XML
  в артефакты не сохраняются.
- Значения попадают в артефакты только как статистика: обрезка до 300 символов
  в датасете и до 200 в отчёте; ФИО-подобные фрагменты в примерах заменяются на `<ФИО>`.
- В правила не попадают адреса, ФИО, кадастровые номера, номера регистрации,
  координаты и идентификаторы выдачи.
- `displayName` (раздел 11) собирается из **имени файла** и может содержать адрес или
  фамилию с инициалами. Это поле только для интерфейса: в правила, отчёты и внешние
  логи его писать не обязательно.
- Файлы `.sig` не проверяются и не интерпретируются; PDF не читается.
- Всё работает локально, внешних запросов нет.

## 17. Как обновлять правила

Порядок (в исходном проекте):

```bat
py analyze.py      :: обойти ZIP, собрать _analysis/dataset.jsonl + errors.log
py find_rules.py   :: пересобрать _analysis/rules.json и report.md
```

Требования к данным и логике пересборки:

- тип документа для обучения берётся **из имени архива** (`split("_", 1)[0].strip()`);
  архивы с нераспознаваемым именем попадают в `errors.log`;
- кандидаты правил: `precision ≥ 0.9`, `support ≥ 2`; пары — только при `≤ 20` значений на путь;
- жадный отбор: сортировка по precision → support → coverage, не более 4 правил на тип,
  стоп при покрытии типа 98%;
- в `root_tag_map` схема попадает, если она встречается хотя бы раз; при конфликте
  «один корень → разные типы» схема должна уходить в ручную разметку, а не в правило;
- после пересборки — сверить `evaluation` и обновить разделы 5, 6, 8, 13 этого файла.

Что делать при появлении нового типа документа:

1. собрать ≥ 3–5 архивов нового типа (не только один);
2. добавить `root_tag` в `root_tag_map`, даже если правило второго слоя не набирает `support`;
3. пересобрать правила и проверить, что старые типы не потеряли точность;
4. обновить таблицы и метрики в этом документе.

## 18. Ограничения и известные риски

- **Региональная выборка**: признаки указывают на один регион — `region/code = 02`
  (Республика Башкортостан); `organ_registr_rights` есть в 133/133 файлах и принимает
  только два значения: «Филиал публично-правовой компании „Роскадастр“ по Республике
  Башкортостан» (120) и «Управление Росреестра по Республике Башкортостан» (13).
  Текстовые значения и коды из разделов 9–10 нельзя переносить на другие регионы;
  структурные правила (пути и `root_tag`) переносятся.
- **Только 5 типов и 9 схем**: другие документы Росреестра (ЕГРН-выписки иных видов,
  уведомления, договоры) не распознаются — получат `type = null`.
- **Малые классы**: `Cправка о правах отд. л.` — 6 файлов, `extract_base_params_build` — 1,
  `extract_about_property_build` — 2. Метрики по ним нестабильны, правила могут не обобщаться.
- **Копии документов**: 4 архива с суффиксом `(N)` завышают метрики обучения.
- **Эвристика «один корень — один тип»**: справедлива для текущей выборки; при изменении
  схем со стороны источника возможны конфликты, которые нужно разрешать вручную.
- **Подписи не проверяются**: `.sig` игнорируются, целостность и авторство не подтверждаются.
- **PDF не используется**: если XML в архиве отсутствует, тип по PDF не определяется.
- **Лимиты**: файл > 64 МиБ или XML > 256 МиБ отвергаются; для больших выписок
  (земельные участки с координатами) лимит стоит проверить на практике.
- **Регистр символов в типах**: латинская `C` в `Cправка о правах отд. л.` — источник
  ошибок сравнения; при нормализации типов сохранять соответствие с `rules.json`.
- **Переименование зависит от имени файла**: у нестандартных имён `displayName` остаётся
  исходным, а заголовки типов (`DISPLAY_TITLES`) — «косметика» уровня UI. На классификацию
  это не влияет; при обновлении типа меняйте заголовок в одном месте (раздел 11).

---

Версия документа: 1.1 (соответствует `schema_version = 1`,
`generated_at = 2026-11-10T03:59:38Z`, датасет 133 архива).
Изменения 1.1: добавлены правила переименования результата — `displayName` (раздел 11),
обновлён контракт ответа (раздел 2), крайние случаи (раздел 12) и чек-лист (раздел 15).
