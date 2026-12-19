# Реестр «Наследственные дела» — состояние работы

## Сделано

### Модель и схема БД
- `app/models/case.py` — таблица `notary_probate.cases` (SQLAlchemy 2.0, `Mapped`):
  номер дела, даты начала/рождения/смерти/акта, ФИО наследодателя, место
  рождения, последний адрес, орган выдачи акта, примечание, флаг «открыто»,
  `created_at`/`updated_at`. Уникальный индекс номера, индекс по `opened_flag`.
- `alembic/versions/0002_probate_cases.py` — миграция: схема `notary_probate`,
  таблица `cases` и два индекса (без дочерних таблиц и каскадных FK).
- `alembic/env.py` — модель реестра подключена к `target_metadata`.
- `app/core/database.py` — движок asyncpg, апгрейд схемы при старте
  (`upgrade_postgres_schema` — это `alembic upgrade head`) и `sync_sequences`
  для подъёма последовательностей после восстановления копии.

### Слои приложения
- `app/schemas/case.py` — `CaseCreate`, `CaseUpdate` (частичное обновление,
  `null` очищает поле), `CaseRead`, `CaseShort`, `CaseListResponse`,
  `CaseListParams`; нормализация строк (обрезка пробелов), проверка дат.
- `app/repositories/case_repository.py` — только запросы: выборка по id,
  список с фильтром/поиском/пагинацией и общим числом, вставка, удаление.
- `app/services/case_service.py` — вся бизнес-логика: проверка дубликата
  номера (`CASE_NUMBER_DUPLICATE`), отсутствие дела (`CASE_NOT_FOUND`),
  сборка списка для API и HTML.
- `app/core/errors.py` — `AppError` и обработчики: единый формат ошибок API
  `{"detail", "code"}`, включая ошибки проверки запроса.
- `app/api/v1/cases.py` — JSON-API: `GET/POST /api/v1/cases`,
  `GET/PATCH/DELETE /api/v1/cases/{id}`; каждый эндпоинт требует `CurrentUser`
  (без сессии — 303 на `/auth/login`, как у `/tasks/state`).
- `app/web/routes.py` — HTML-раздел `/cases/`: список с поиском, фильтром
  «Только открытые» и пагинацией, форма создания, карточка, форма правки,
  удаление (POST), страница «Дело не найдено». Все маршруты объявляют
  `CurrentUser`, контекст собирает общий `render()` с `user` и
  `active_menu=MENU_PROBATE_CASES`, поэтому левое меню полное (профиль,
  настройки по роли, выход, метка «Задачи»). Маршруты карточки объявлены
  с числовым конвертером (`/cases/{case_id:int}`, `…/edit`, `…/delete`):
  путь вида `/cases/abc` даёт 404, а не 422 «case_id», и статические адреса
  (`/cases/export`) не могут случайно попасть в карточку.
- `app/templates/cases/{list,form,detail,not_found}.html` — страницы на
  портальном `base.html`; в `base.html` добавлен пункт меню
  «Наследственные дела».
- `app/main.py` — подключены оба роутера (`/api/v1`, `/cases/`), модель
  импортируется до `create_all`.

### Экспорт из файла базы Access
- `app/modules/inheritance_export/reader.py` — чтение `.mdb` библиотекой
  `access-parser` (чистый Python, ODBC не нужен): таблица `Inheritance`,
  отбор дел по году открытия (`CaseDate`), строки с `Deleted` и строки без
  номера/ФИО считаются и попадают в отчёт (`ReadResult`), реквизиты
  наследодателя берутся из XML-поля `Testator` (при битом XML — из колонок),
  а документ наследодателя — из XML-поля `AddTestatorInfo`: код вида документа
  (`DocType`) заменяется названием по справочнику `DOCUMENT_TYPES` («21» —
  паспорт гражданина РФ), `DocNumber`, `DocDist` и `DocDate` заполняют блок
  «Документ» карточки (0/00 — «документ не заполнен»),
  ошибка чтения — `MdbReadError` с русским текстом. Кодировка: база хранит
  текст в windows-1251, а библиотека читает не-UTF-8 байты как latin-1,
  поэтому все текстовые поля проходят обратное преобразование
  (`_readable_text`: latin-1 → cp1251) — иначе ФИО, орган акта, место
  рождения и адрес переносились как «×îïîâäà» вместо «Чоповда».
- `app/modules/inheritance_export/service.py` — `export_file_path()`: путь
  к копии `.mdb`, загруженной в «Настройки» → «Наследственные дела».
- `app/repositories/case_repository.py` — `list_case_identities(db, numbers)`:
  пары «номер + ФИО» уже заведённых дел одним запросом.
- `app/services/case_service.py` — `import_cases(db, cases)` пишет пачку одной
  транзакцией и возвращает `ImportResult` (`added`, `skipped_copied`,
  `skipped_conflict`): совпали номер и ФИО — пропуск, номер занят другим
  наследодателем — тоже пропуск (номер уникален в реестре), `CaseNumberDuplicate`
  откатывает пачку и просит повторить экспорт.
- `app/web/routes.py` — `GET/POST /cases/export` (кнопка «Импорт» в шапке
  реестра): год 1900–2100, разбор файла в `run_in_threadpool`, итог на той же
  странице; `app/templates/cases/export.html` — форма года, состояние файла,
  счётчики и пояснения к пропущенным строкам.
- `scripts/drop_mojibake_cases.py` — поиск и удаление дел, перенесённых
  с испорченной кодировкой (`--delete`; перед удалением пишет резервную копию
  `backups/cases-mojibake-*.json`). Без флага — только показывает список.
- `scripts/clear_cases.py` — очистка реестра перед повторным экспортом
  (`--delete`; все дела сначала сохраняются в `backups/cases-all-*.json`).
  Без флага — только показывает число дел.
- `clear_bd.bat` (корень проекта) — то же в один щелчок: спрашивает
  подтверждение (`Y`; `clear_bd.bat /yes` — без вопроса), поднимает
  PostgreSQL и вызывает `clear_cases.py --delete`. Остальные данные портала
  не трогаются.
- `scripts/clear_rosreestr.py` — очистка раздела «Ответы из Росреестра»
  (`--delete`; записи сначала сохраняются в `backups/rosreestr-all-*.json`).
  Удаляет ответы, их отпечатки (каскадом), архивы в `config/rosreestr` и
  историю проверки почты (`recent_links.json`, `recent_files.json`); ключ
  `--keep-files` оставляет архивы на диске. Без флага — только показывает
  счётчики. Дела и объекты недвижимости остаются (у объектов очищается
  `source_response_id`).
- `clear_rr.bat` (корень проекта) — то же в один щелчок: спрашивает
  подтверждение (`Y`; `clear_rr.bat /yes` — без вопроса), поднимает
  PostgreSQL и вызывает `clear_rosreestr.py --delete`.

### Тесты
- `tests/conftest.py` — приложение целиком на отдельной базе PostgreSQL
  `<portal>_test` (переопределяется `TEST_DATABASE_URL`): база создаётся
  `CREATE DATABASE`, миграции применяются один раз за прогон, перед каждым
  тестом таблицы чистятся `TRUNCATE … RESTART IDENTITY CASCADE`; подменяются
  `get_db` и фабрика сессий middleware, клиент — `httpx.AsyncClient`
  с `ASGITransport` (`follow_redirects=False`, чтобы видеть 303). Клиент `client`
  входит как сотрудник-нотариус (`POST /auth/login`), `anon_client` — без сессии.
- `tests/test_cases.py` — 20 тестов: создание (в том числе минимальный набор
  полей и проверка обязательных), дубликат номера, карточка и 404, частичное
  обновление, очистка `null`, PATCH в занятый номер, удаление, пагинация и
  сортировка, фильтр и поиск, а также HTML: список, форма создания, создание
  с 303 на карточку, дубликат в форме (200 + сообщение), пустой номер в форме,
  карточка с датой окончания и пометкой «Передано», нечисловой id в адресе
  (`/cases/abc`, `/cases/abc/edit` — 404, а не 422), правка, удаление с 303
  на список. Доступ и меню: без сессии страницы и API
  раздела ведут на `/auth/login` (303), а на `/cases/` левое меню полное —
  подсвечен пункт «Наследственные дела», есть «Мой профиль», «Настройки»,
  «Выйти» и метка «Задачи».
- `pytest.ini` — `testpaths = tests`, `asyncio_mode = auto`.
- `tests/test_inheritance_export.py` — 18 тестов: разбор `.mdb` (отбор по году,
  поля дела, XML наследодателя, кодировка windows-1251, битый XML — колонки,
  испорченные строки, отсутствующие колонки, пустой год, отсутствующий файл)
  и маршрут `/cases/export` (вход обязателен, страница, файла нет, плохой год,
  добавление, повторный экспорт пропускает скопированное, занятый номер — отказ).
- `requirements.txt` — добавлены `pytest`, `pytest-asyncio`, `httpx`.

### Проверки
- `pytest` — 48 тестов зелёные (`tests/test_inheritance_export.py` — 18 из них,
  `tests/test_cases.py` — 20, прогон 09.12.2026).
- PostgreSQL (06.12.2026): `alembic upgrade head` применяет `0001_initial` и
  `0002_probate_cases`, `alembic current` → `0002_probate_cases (head)`,
  `alembic check` → «No new upgrade operations detected»; `scripts/check_pages.py`
  — все 9 адресов 200; `GET /cases/` 200, реестр пуст.
- Smoke-тест на живом `uvicorn`: без cookie `GET /cases/` и `GET /api/v1/cases`
  → 303 на `/auth/login`; после входа `GET /cases/` → 200 (кириллица в
  разметке, полное левое меню), `GET /cases/new` → 200 с полем формы,
  `GET /api/v1/cases` → 200, `POST /api/v1/cases` → 201,
  `GET /cases/{id}` → 200, `GET /api/v1/cases/999999` → 404,
  `DELETE /api/v1/cases/{id}` → 204.
- Живой `uvicorn` на порту 8010 после перезапуска (09.12.2026): без cookie
  `GET /cases/export` → 303, `POST /cases/export` → 303 (до перезапуска
  старый процесс отдавал 405, а запрос уходил в карточку и давал 422
  «path.case_id»), `GET /cases/abc` → 404 благодаря числовому конвертеру.
- Кодировка экспорта (09.12.2026): в живом реестре было 235 дел с «×îïîâäà»
  (проверка `scripts/drop_mojibake_cases.py`), они удалены с копией
  `backups/cases-mojibake-20261209-123240.json`, затем повторный перенос
  за 2026 из исправленного `reader.py`: `added=237`, `skipped_copied=5`,
  `skipped_conflict=1`, в реестре 245 дел и ни одного с испорченной
  кодировкой; повторный запуск — `added=0` (дублей нет).
- Очистка реестра перед повторным экспортом (09.12.2026): демонстрационные
  дела мешали чистому переносу, поэтому реестр очищен
  `scripts/clear_cases.py --delete` — удалено 243 дела, копия
  `backups/cases-all-20261209-124613.json` (243 записи, все колонки),
  повторный запуск без флага сообщает «Реестр уже пуст». Портал на 8010
  отвечает: `/auth/login` 200, `/cases/` 303 на вход.
- Повторный экспорт после очистки (09.12.2026): пользователь сразу нажал
  «Экспорт» за 2026 — в реестре 243 дела (id 486–728, один проход,
  демонстрационных дел нет), `scripts/drop_mojibake_cases.py` показывает
  0 дел с испорченной кодировкой, 44075690-233/2026 — «Чоповда Виталий
  Михайлович», 44067022-232/2026 — «Комиссарова Анна Витальевна».

### Значки меню настроек
- `app/templates/_macros.html` — новые макросы `icon_calculator`
  (Lucide «calculator») и `icon_probate_cases` (папка дела); на них переведён
  и `base.html`, поэтому значок в главном меню и в настройках — один и тот же
  SVG, а не две копии. Неиспользуемые после замены `icon_percent` и
  `icon_scale` удалены.
- `app/templates/settings/index.html` — «Региональный тариф для наследства»
  с иконкой калькулятора (как «Калькуляторы»), «Наследственные дела» —
  портфель дел (как одноимённый раздел), «Шаблоны карточек для раздела
  «Задачи»» — `icon_tasks` (как «Задачи»).
- Проверки: временный тест рендера трёх страниц настроек сравнил SVG значков
  с главным меню (3/3), `pytest` — 48 зелёных, `/` на 8010 — 200.

### Документ наследодателя (09.12.2026)
- `app/models/case.py` — четыре новых необязательных поля: `document_name`
  (`String(200)`), `document_number` (`String(50)`), `document_issued_by`
  (`Text`) и `document_issue_date` (`Date`).
- `alembic/versions/0004_case_documents.py` — миграция `add_column` для этих
  четырёх полей в схеме `notary_probate` (down_revision — `0003_case_end_transfer`).
- `app/schemas/case.py` — поля в `CaseCreate`, `CaseUpdate`, `CaseRead`;
  валидаторы: наименование и номер обрезают пробелы и проверяют длину,
  «Кем выдан» — многострочный текст с `NULL` на пустой строке, «Дата выдачи»
  принимает пустую строку как `None`.
- `app/web/routes.py` — `FORM_FIELDS` и `FIELD_LABELS` (порядок подписей для
  сообщений проверки), `_form_from_case()` и параметры `Form()` маршрутов
  `cases_create`/`cases_update`.
- `app/templates/cases/form.html` — блок «Документ» после акта о смерти и
  последнего адреса (одна сетка `cards` из четырёх полей);
  `app/templates/cases/detail.html` — строки «Документ», «Номер документа»,
  «Кем выдан», «Дата выдачи» (дата в формате `дд.мм.гггг`, пусто — «—»).
- `tests/test_cases.py` — `test_document_fields_create_patch_and_clear`
  (JSON-API: создание, обрезка пробелов, частичная правка, очистка) и
  `test_html_document_fields_in_form_and_card` (поля формы, сохранение,
  строки карточки, значения в форме правки); в `test_create_case_minimal` —
  проверка, что без документа все четыре поля `None`.

### Memo-поля базы Access (09.12.2026)
- Причина жалобы «у дел №44140397-241/2026, №44118702-238/2026,
  №44061180-231/2026 и других не импортирован документ наследодателя»:
  `access-parser` 0.0.6 берёт конец последней переменной колонки записи Jet 3
  из однобайтового `var_len_count` и не складывает с ним перенос через
  jump-таблицу, поэтому у записей базы длиннее 255 байт `AddTestatorInfo`
  приходил пустыми байтами — 210 записей из 23 024 (за 2026 год документ был
  у 167 дел вместо 239). Настоящий драйвер Jet (ADODB) показывает, что данные
  в базе есть; последняя версия библиотеки на PyPI — та же 0.0.6.
- `app/modules/inheritance_export/mdb_memo.py` — `enable_memo_fix()`
  оборачивает `AccessTable._parse_dynamic_length_data` (идемпотентно) и после
  разбора библиотеки дочитывает последнюю колонку, если её значение пустое:
  начало — смещение колонки с переносом jump-таблицы, конец —
  `len(record) - relative_metadata_end`. Вызов — в `reader._parse_table()`.
- `app/modules/inheritance_export/reader.py` — `_text()` декодирует Memo,
  пришедшее байтами (раньше из пустых байтов получалась строка «b''»),
  `_first_document()` берёт первый XML, если в поле склеены два документа
  (дело 31553385-154/2021: 1771 символ вместо 235).
- Проверки: `pytest -q` — 62 зелёных (30 в файле экспорта, +5 новых),
  `compileall` — 0; на живой базе за 2026 год документ заполнен у 239 дел
  из 243, у дел из жалобы — 8005 876696 / 8004 173178 / 8002 652308.
- Реестр перезаполнен 09.12.2026: `scripts/clear_cases.py --delete` (243 дела,
  копия `backups/cases-all-20261209-153520.json`), затем «Экспорт» за 2026 год —
  243 дела, документ у 239; карточка дела №44140397-241/2026 (id 1693) показывает
  «Паспорт гражданина Российской Федерации», 8004 173178, 20.05.2003,
  «УВД г. Салавата Респ. Башкортостан»; `scripts/check_pages.py` — все адреса 200.
- Настольную сборку не пересобирали (решение пользователя): установленный
  `Portal.exe` от 07.11.2026 не содержит раздела дел (порт 8000 — 404 на `/cases/`),
  поэтому дела с документами смотрим на dev-сервере `http://127.0.0.1:8010`.


## Путь к файлу базы вместо повторной загрузки
- `app/modules/inheritance_export/service.py` — `settings.json` (`source_path`,
  `checked_at`, `size`, `modified`, `rows`), `validate_source_path()`,
  `remember_source_path()`, `delete_source_path()`, `resolve_source()` →
  `SourceFile`, `copy_from_source()`, расширенный `get_status()` (`source_*`,
  `source_in_use` по `.ldb`, `copy_stale`). Резервная копия (`cases.mdb` +
  `cases.json`) осталась страховкой на случай, когда файл по пути недоступен.
- `app/modules/inheritance_export/reader.py` — `probe_cases(path)`: чтение
  таблицы `Inheritance` для кнопки «Проверить и сохранить» (число строк);
  текст ошибки отсутствующего файла теперь нейтральный (путь или копия).
- `app/modules/settings/routes.py` + `_inheritance_cases_panel.html` — раздел
  «Файл на компьютере портала»: поле полного пути, кнопки «Проверить и
  сохранить», «Обновить копию из файла», «Забыть файл», статус (доступен,
  размер, дата изменения, строк в таблице, открыта ли база в Access).
- `app/web/routes.py` + `cases/export.html` — импорт берёт `resolve_source()`;
  при недоступном файле — копия с предупреждением; в итоге «Прочитан файл: …».
- Проверки: `pytest -q` — 84 зелёных (12 новых в `test_settings.py`, 11 в
  `test_inheritance_export.py`), `compileall` — 0, `check_pages.py` — 12 адресов
  200. Живая база `C:\Triasoft\Express\reg\Inheritance2024.mdb`: 23 025 строк,
  за 2026 год 271 дело, ошибок строк 0.
- Тесты не трогают рабочую папку: фикстура `export_dir` (в `tests/conftest.py`)
  подменяет `EXPORT_DIR` на временную папку.


## Пагинация реестра дел над таблицей
- Просьба пользователя: блок смены страниц реестра наследственных дел стоял под
  таблицей — теперь он в одной строке с кнопками «Сбросить фильтр» и «Найти»
  и прижат вправо, над столбцом «Открыто» (`app/templates/cases/list.html`:
  `registry-filters__actions` → `registry-filters__buttons` + `registry-pager`).
- `app/static/css/styles.css` — `.registry-filters__actions` получила
  `justify-content: space-between` и `flex-wrap: wrap`, новые
  `.registry-filters__buttons` и `.registry-pager` (`margin-left: auto`);
  на узком окне пагинация переносится под кнопки целиком. Под таблицей блок
  `.cards-more` из реестра убран (класс остался у «Базы знаний»).
- `app/templates/base.html` — версия статики `styles.css?v=24` → `?v=25`.
- Тест `tests/test_cases.py::test_html_list_pager_above_table` (21 дело, две
  страницы): пагинация внутри строки действий, до `<table`, ссылки несут
  фильтры (`page=2&sort=…`), под таблицей её нет.
- Проверки: `pytest -q` — 85 зелёных, `compileall` — 0, живой реестр на
  `http://127.0.0.1:8010/cases/` — «Стр. 1 из 13» в строке кнопок
  (позиция блока до `<table`), `check_pages.py` — все 12 адресов 200.


## Ответы из Росреестра (12.12.2026)

Раздел принимает ZIP/XML ответов Росреестра из почтового ящика, разбирает
XML и связывает выгрузку с наследственным делом — автоматически по ФИО или
кадастровому номеру, либо вручную номером дела.

Росреестр присылает документы не только вложением, но и ссылкой на
`lk.rosreestr.ru/filestorage/download` в HTML-письме. Раньше такие письма
помечались прочитанными без импорта; теперь ссылка скачивается, архив
разбирается как обычный ответ, а при ошибке скачивания письмо остаётся
непрочитанным и повторяется при следующей проверке.

### Хранение и настройки
- `app/models/rosreestr.py` — две таблицы в схеме `notary_probate`:
  `rosreestr_responses` (письмо, файл, путь к архиву, тип документа, корневой
  тег, наследодатель, первый объект, `case_id` с `ON DELETE SET NULL`,
  `link_source`, `error`) и `properties` (объект недвижимости дела:
  кадастровый номер, тип, адрес, доля, `source`, `source_response_id` с
  `SET NULL`). `message_id` уникален — повторный импорт письма пропускается.
- `alembic/versions/0007_rosreestr_responses.py` — миграция обеих таблиц и
  индексов (`received_at`, `case_id`, `doc_type`, `properties.case_id`,
  `properties.cadastral_number`); `down_revision = "0006_case_folder"`.
- `app/core/config.py` — `MAIL_HOST`, `MAIL_PORT` (993), `MAIL_USER`,
  `MAIL_PASSWORD`, `MAIL_FOLDER` (INBOX), `MAIL_POLL_INTERVAL_MINUTES` (30),
  `STORAGE_DIR` (`config/rosreestr`); второй файл настроек `mail.env`
  подключён к `Settings` (`env_file=(".env", "mail.env")`). `mail.env`,
  папка архивов и обучающая выборка `Test/` (133 ZIP с персональными
  данными) — в `.gitignore`, значения-образцы — в `.env.example`.
  В рабочем ящике mail.ru папка Росреестра — вложенная: `Work/Rosreestr`
  (разделитель `/`; вариант `Work.Rosreestr` сервер отвергает как
  несуществующую папку).
- `app/adapters/rosreestr_rules.py` — 9 корневых тегов → 5 типов
  (`Кадастр`, `Выписка`, `Выписка рег. прав.`, `Справка о содержании
  документов`, `Cправка о правах отд. л.`); первая буква последнего типа —
  латинская `C`, как в исходных правилах. Резервные правила по путям и
  `display_name`: заголовок типа + адрес или «Фамилия И.О.».
- `app/adapters/rosreestr_parser.py` — ZIP (защита от path traversal, лимиты
  размера и числа файлов) и «голый» XML; ФИО/дата рождения из
  `details_request/right_holder` или `right_records/.../individual`; объекты
  из `room_record|land_record|build_record|construction_record`, доля из
  `share_description` или `shares/share/{numerator,denominator}`.
- `app/adapters/mail_receiver.py` — IMAP, только UNSEEN, вложения `.zip`/
  `.xml` и документы по ссылке `lk.rosreestr.ru/filestorage/download`
  (чужие адреса игнорируются) до 64 МиБ; скачивание — системным `curl.exe`
  с браузерными заголовками (Python-TLS сервер отклоняет), `httpx` —
  резерв; письмо импортируется целиком и помечается прочитанным только после
  успешного скачивания всех ссылок. Имя скачанного файла — по шаблону правил:
  `<тип документа>_<дата ISO>_<объект>.zip` (дата из `Vedomstvo-<дата>` в
  имени XML, иначе из письма), поэтому `display_name` даёт «Справка о правах
  Фамилия И.О.» или «Выписка ЕГРН <адрес>». Если XML не разобрать — имя из
  `Content-Disposition`, иначе тема письма и номер КУВД; идентификатор —
  Message-ID (иначе UID) с индексом файла.

### Логика и интерфейс
- `app/services/rosreestr_files.py` — UUID-имена архивов, проверка, что путь
  остаётся внутри `STORAGE_DIR`.
- `app/services/rosreestr_response_service.py` — импорт вложения (ошибка
  разбора не отменяет сохранение: архив остаётся, причина — в `error`),
  проверка почты, выборки, удаление ответа (строка и архив удаляются, объекты
  недвижимости остаются в деле — у них очищается `source_response_id`);
  `rosreestr_link_service.py` — автопривязка
  (кадастр важнее ФИО), ручная привязка, отвязка (удаляет только строки
  `properties` этого ответа; сама строка ответа и архив остаются историей),
  `autolink_all`.
- `app/services/rosreestr_scheduler.py` — APScheduler раз в
  `MAIL_POLL_INTERVAL_MINUTES`; выключается при нулевом интервале, пустой
  почте или отсутствии пакета (ленивый импорт). `app/main.py` — старт/стоп
  в lifespan.
- `app/api/v1/rosreestr.py` — `GET /api/v1/rosreestr` (фильтры, поиск,
  пагинация), `POST .../sync`, `POST .../autolink`, `GET .../{id}`,
  `POST .../{id}/link`, `POST .../{id}/unlink`, `GET .../{id}/download`,
  `DELETE .../{id}` (удаляет ответ и архив); доступ — `CurrentUser`.
- `app/web/rosreestr_routes.py` — HTML-раздел `/rosreestr/`: список с
  фильтрами и итогом действий (PRG), карточка, привязка номером дела или
  кандидатом по ФИО, отвязка и удаление с подтверждением, скачивание архива.
- Шаблоны `rosreestr/{list,detail,not_found}.html`, пункт меню в
  `base.html`, значок `icon_rosreestr` в `_macros.html`, вкладка
  «Росреестр» в карточке дела (`cases/detail.html`, `web/routes.py`).

### Привязка ответа: без дубля объекта и с копией архива (12.12.2026)
- `app/services/rosreestr_link_service.py` — `LinkOutcome` (`response`,
  `file_path`, `file_error`); `link_response` и `link_manual` возвращают итог.
  Объект добавляется, только если кадастрового номера ещё нет **среди всех
  объектов дела** (номер сравнивается без учёта регистра и лишних пробелов),
  поэтому повторный ответ по той же недвижимости не создаёт вторую строку.
- `app/services/rosreestr_files.py` — `copy_to_case_folder()` копирует архив
  ответа в `case.case_folder`: имя из письма очищается от каталогов и
  запрещённых Windows символов, запись идёт через временный файл и
  `os.replace`, поэтому обрыв не оставляет недописанный ZIP/XML. Тот же файл
  по содержимому не копируется второй раз, при занятом имени другим
  документом появляется суффикс ` (2)`. Ошибка копирования не отменяет
  привязку: она возвращается в `file_error`.
- `app/web/rosreestr_routes.py` и `app/templates/rosreestr/detail.html` —
  после привязки карточка показывает зелёное сообщение с полным путём копии
  либо предупреждение «Файл ответа не скопирован…» (папка не создана, путь
  устарел, нет прав).
- `tests/test_rosreestr.py` — 39 тестов: добавлены проверки, что ручная
  привязка не дублирует уже существующий объект дела, архив копируется в
  папку дела, повторная привязка не создаёт второй файл, одинаковые имена
  получают суффикс.

### Отвязка ответа сохраняет архив (12.12.2026)
- `app/services/rosreestr_link_service.py` — `unlink_response()` удаляет
  только объекты `properties`, созданные ответом, и сбрасывает `case_id` /
  `link_source`. Сохранённый архив и `stored_path` не очищаются, поэтому
  запись ответа остаётся историей, а файл доступен для скачивания и после
  отвязки.
- `app/templates/rosreestr/detail.html` — подтверждение и сообщение об
  отвязке больше не обещают удаление архива; кнопка «Скачать архив»
  остаётся в карточке, так как `stored_path` заполнен.
- `app/api/v1/rosreestr.py`, `app/web/rosreestr_routes.py`,
  `app/models/rosreestr.py` — docstring’и приведены к новому поведению.
- `tests/test_rosreestr.py` — после отвязки проверяются существование файла,
  сохранённый `stored_path`, скачивание через API (200, `PK`) и наличие
  ссылки «Скачать архив» в HTML-карточке.
- Портал перезапущен на `127.0.0.1:8010`: вход отдаёт 200, раздел без сессии
  перенаправляет на форму входа (303).

### Повторная привязка сохраняет долю наследодателя (12.12.2026)
- Причина: у `rosreestr_responses` нет поля `share` — в сводных полях хранится
  только первый объект (`cadastral_number`, `object_type`, `address`). После
  отвязки строки `properties` удалялись, и ручная/автоматическая привязка
  собирала объект из этих полей без доли.
- `app/services/rosreestr_link_service.py` — `_properties_for_link()` сначала
  берёт уже созданные строки ответа, а после отвязки заново разбирает
  сохранённый ZIP/XML через `parse_attachment()`. Сводные поля используются
  только как резерв, если архив не удалось прочитать. Так возвращаются доля и
  все объекты документа, а не только первый.
- Разбор выполняется в `asyncio.to_thread`; в поток передаются путь, имя файла
  и id, а не ORM-объект. `autolink_response()` и `link_manual()` используют
  общий помощник.
- `tests/test_rosreestr.py` — 40 тестов: добавлен сценарий «отвязка → ручная
  привязка → отвязка → Автопривязка», где после обеих повторных привязок
  проверяется доля `1/2`; доля также проверяется при ручной (`1/3`) и
  автоматической (`1/2`) привязке.
- Проверки: `pytest tests/test_rosreestr.py -q` — 40 зелёных (exit 0);
  `pytest -q` — 152 зелёных (exit 0).

### Тесты
- `tests/test_rosreestr.py` — 40 тестов: правила и `display_name` (включая
  латинскую `C`), разбор синтетических ZIP/XML и реальных архивов `Test/`,
  импорт и идемпотентность, автопривязка по ФИО и кадастру (кадастр
  приоритетнее), ручная привязка/отвязка с каскадом `properties` (после
  отвязки архив остаётся и скачивается), удаление ответа из карточки и через
  API (строка и архив удаляются, объект остаётся в деле с пустым
  `source_response_id`), сохранение
  ошибки разбора, API (список, фильтры, поиск, карточка, 404, скачивание),
  HTML (список, карточка, вкладка дела, формы привязки, проверка почты и
  автопривязка), доступ без сессии, подмена IMAP; ссылки писем (берутся
  только с хранилища Росреестра, без повторов), имя скачанного файла по
  шаблону правил (тип, дата из XML, адрес или ФИО; серверное имя — только
  запасной вариант), отметка `Seen` только после успешного скачивания,
  письмо с ошибкой ссылки остаётся непрочитанным и при повторе импортируется
  целиком.
- Проверки: `python -m compileall -q app` — без ошибок; `import app.main` —
  119 маршрутов; разбор всех 43 шаблонов Jinja2 — без ошибок;
  `pytest tests/test_rosreestr.py` — 39 зелёных, `pytest -q` — 151 зелёный;
  миграция применена к
  рабочей PostgreSQL (`alembic current` → `0007_rosreestr_responses (head)`),
  `alembic check` — «No new upgrade operations detected». Живой прогон
  12.12.2026: 3 письма со ссылками скачаны (`curl` + браузерный UA) и
  разобраны, боевой `sync_mailbox` добавил 3 ответа без ошибок, UNSEEN
  после проверки — 0, портал отвечает 200.

### Один тип «Выписка после регистрации» для двух форматов (19.12.2026)
- `app/adapters/rosreestr_rules.py` — `DISPLAY_TITLES` для нового формата
  (`DOC_TYPE_RIGHTS_AFTER_REG_NEW`, внутренний ключ с «:») теперь
  «Выписка после регистрации»; добавлены `FILTER_DOC_TYPES`
  (`Выписка после регистрации` → оба внутренних ключа),
  `FILTER_DOCUMENT_TYPES` (6 видимых пунктов фильтра, ключ с «:» скрыт) и
  `filter_doc_type()` (любой ключ объединённого типа → видимый пункт).
  `DOCUMENT_TYPES` (7), классификация, разбор и переименование архивов не
  менялись.
- `app/services/rosreestr_response_service.py` — `list_responses` нормализует
  `doc_type` и передаёт `doc_types` в репозиторий;
  `app/repositories/rosreestr_repository.py` — `_conditions(..., doc_types)`
  даёт `doc_type IN (…)` для объединённого пункта, иначе прежнее `==`.
- `app/web/rosreestr_routes.py` — фильтр HTML-списка сверяется с
  `FILTER_DOCUMENT_TYPES`, старые ссылки с «:» подсвечивают объединённый
  пункт; `app/api/v1/rosreestr.py` — JSON-API понимает оба ключа так же и
  возвращает документы обоих форматов, в строках `doc_type` остаётся
  внутренним ключом.
- `alembic/versions/0013_rosreestr_after_reg_title.py` — у сохранённых строк
  нового формата префикс `display_name` «Выписка после регистрации:» заменён
  на «Выписка после регистрации» (адрес сохранён, повторный запуск безопасен,
  `downgrade` возвращает двоеточие); `file_name`, архивы и имена скачивания
  не меняются.
- `tests/test_rosreestr.py` — новые `test_filter_doc_types_merge_after_reg_formats`
  и `test_filter_after_registration_returns_both_formats` (HTML и API);
  ожидания `display_name` нового формата обновлены (без «:»).

## Настройки почты Росреестра и две галки обработки (12.12.2026)

Ящик раздела настраивается в портале: **Настройки → Ответы из Росреестра**
(`/settings/rosreestr-mail`, только `admin`). Сохранённые ящики лежат в
`config/rosreestr/mail.json` (каталог в `.gitignore`: в файле пароль),
`mail.env` остаётся значениями по умолчанию.

- `app/services/mail_settings.py` — список ящиков, основной ящик,
  `effective_account()` (сохранённый основной или `MAIL_*` из `mail.env`
  с обеими галками включёнными), `add_account`/`update_account`/
  `delete_account`/`set_active`/`seed_from_env`, `is_configured()`,
  `autolink_enabled()`. Запись атомарная, пароль при пустом поле не меняется.
- Две галки обработки ответов у каждого ящика:
  - **«Привязывать ответ к наследственному делу автоматически»** —
    `rosreestr_link_service.autolink_response()` не связывает ответ, если
    выключена; кнопка «Автопривязка» в разделе при этом не запускается
    (`/rosreestr/?autolink_disabled=1`);
  - **«Скачивать файл ответа в папку наследственного дела»** — передаётся как
    `link_response(copy_file=…)` и действует при авто- и ручной привязке;
    без первой галки не сохраняется (сервер снимает, `MailAccountInput`).
- `app/adapters/mail_receiver.py` — `Mailbox` и
  `fetch_attachments(mailbox=None)`; сервис проверки почты собирает ящик из
  настроек, планировщик запускается при `is_configured()`.
- Имя папки можно писать по-русски: `_modified_utf7()`/`_folder_candidates()`
  кодируют его для команды `SELECT` в modified UTF-7 (RFC 3501, §5.1.3) —
  `imaplib` отправляет строковые аргументы как ASCII и падал с
  `UnicodeEncodeError`. Проверка на `imap.mail.ru` показала: папку
  «Работа/Rosreestr» сервер открывает только именем в UTF-8 (на UTF-7 отвечает
  `NO [NONEXISTENT]`), поэтому `_select_folder()` повторяет `SELECT` байтами
  UTF-8. Недоступная папка и сбой кодировки возвращаются `MailError`
  (`UnicodeError` тоже ловится): раздел показывает сообщение, а не страницу 500.
  Группа не-ASCII в UTF-7 начинается с «&» — как в имени, которое сервер
  отдаёт в `LIST` (`&BCAEMAQxBD4EQgQw-/Rosreestr`).
  Тесты: `test_modified_utf7_encodes_russian_folder`,
  `test_modified_utf7_matches_name_from_server`,
  `test_fetch_selects_russian_folder`, `test_fetch_reports_unavailable_folder`,
  `test_folder_candidates_try_utf7_then_utf8`, `test_fetch_retries_folder_as_utf8`,
  `test_create_account_with_russian_folder`,
  `test_sync_reports_mail_error_instead_of_crashing`.
- Страница: партиал `_rosreestr_mail_panel.html` (список ящиков, действующий
  ящик, форма с двумя галками), `js/rosreestr-mail.js` связывает галки и
  показывает поле «Имя другой папки» только для своей папки; без скрипта
  сервер проверяет то же правило сам.
- Тесты: `tests/test_mail_settings.py` — 26 (файл настроек, схема формы,
  страница, галки в импорте: без автопривязки ответ не связывается, без копии
  файл не появляется в папке дела, с копией — появляется); в `tests/conftest.py`
  добавлены автофикстура `mail_settings_dir` и общая `storage`.
  `pytest tests/test_mail_settings.py tests/test_settings.py
  tests/test_rosreestr.py -q` — 85 зелёных, полный `pytest -q` — 178 зелёных.

## Проверка папки при сохранении ящика (12.12.2026)

Форма **Настройки → Ответы из Росреестра** больше не сохраняет ящик вслепую:
перед записью `mail.json` портал входит в ящик и открывает указанную папку
только на чтение. Если вход не удался (логин/пароль), сервер не отвечает или
папки нет, раздел показывает причину, а настройки не меняются. Кнопка
«Сохранить без проверки» (`skip_check=1`) сохраняет ящик, когда проверить
нельзя — например, почтовый сервер временно недоступен.

- `app/adapters/mail_receiver.py` — `MailFolderStatus(folder, messages)` и
  блокирующий `check_mailbox(mailbox)`: `IMAP4_SSL` с отдельным таймаутом
  `MAIL_CHECK_TIMEOUT = 15` (страница ждёт ответа), `login`,
  `_select_folder(..., readonly=True)`, `logout`. `_select_folder` теперь
  возвращает число писем в папке (`_folder_count`), потому что то же число
  показывает проверка почты. `MailError` различает неверный пароль,
  недоступный сервер и отсутствующую папку; пароль в текст ошибки не попадает.
- `app/modules/settings/routes.py` — `_mailbox_for_check()` собирает ящик из
  данных формы, `_mail_access_error()` вызывает проверку через
  `run_in_threadpool` (IMAP блокирующий). Проверка стоит перед
  `create_account`/`update_account` и пропускается при `skip_check`; при правке
  с пустым паролем берётся сохранённый. Отказ — 400 и форма с введёнными
  значениями; успешная проверка добавляет `checked=1` к редиректу
  (`?created=1&checked=1`, `?updated=1&checked=1`), и раздел показывает
  «Проверка пройдена». «Взять ящик из mail.env» проверку не запускает.
- `app/templates/_rosreestr_mail_panel.html` — блок об успешной проверке,
  кнопка `name="skip_check" value="1"` «Сохранить без проверки» рядом
  с основной кнопкой формы, обновлённые подсказки формы и правки.
- Тесты: `tests/test_mail_settings.py` — фикстура `mail_check_ok` подменяет
  `check_mailbox` и запоминает переданные ящики; новые
  `test_create_requires_available_folder` (400, причина в HTML, файл пуст),
  `test_create_without_check_saves_account` (`skip_check` сохраняет),
  `test_update_requires_available_folder` (файл не меняется), плюс проверки
  `checked=1`, пароля и папки в существующих тестах. `tests/test_rosreestr.py` —
  `test_check_mailbox_opens_folder_readonly` (readonly=True, имя в UTF-7,
  число писем), `test_check_mailbox_reports_bad_login`,
  `test_check_mailbox_reports_unavailable_folder`,
  `test_check_mailbox_reports_unreachable_server`.
- Проверки: `pytest tests/test_mail_settings.py -q` — 31 зелёный,
  `pytest tests/test_rosreestr.py -q` — 50 зелёных,
  `python -m compileall -q app tests` — без ошибок.

## Поле «Проверять письма от адресата» (12.12.2026)

В разделе **Настройки → Ответы из Росреестра** появилось поле «Проверять
письма от адресата». Новый ящик открывается с адресом
`noreply-site@rosreestr.ru`; пока поле заполнено, «Проверить почту»
и планировщик читают только письма этого отправителя, а письмо от другого
адреса не скачивается и остаётся непрочитанным. Пустое поле — читаются все
письма папки.

- `app/services/mail_settings.py` — `DEFAULT_SENDER_FILTER` и
  `MAX_SENDER_FILTER_LEN`, поле `sender_filter` в `MailAccount`
  и `MailAccountView`, чтение и запись записи, `add_account`/
  `update_account`. Ящик из `mail.env` тоже получает значение по умолчанию,
  поэтому форма нового ящика заполнена адресом Росреестра.
- `app/modules/settings/schemas.py` — `MailAccountInput.sender_filter`
  и проверка: не длиннее 300 символов, без кавычек и пробелов (фильтр уходит
  в команду `SEARCH FROM` IMAP), обязательна «@»; пустое значение разрешено.
- `app/modules/settings/routes.py` — поле проходит через `_mail_form_values`,
  `_mail_form_from_post` и `_mail_account_input`. В параметрах `Form()`
  значения по умолчанию нет: FastAPI подставляет его и для пустой строки,
  поэтому «читать все письма» стереть поле было бы нельзя — адрес по
  умолчанию даёт сама форма, а пустое поле сохраняется как пустое.
  `_mailbox_for_check` фильтр не передаёт: проверке доступа к папке он
  не нужен.
- `app/services/rosreestr_response_service.py` — передаёт `sender_filter`
  в `Mailbox` при проверке почты.
- `app/adapters/mail_receiver.py` — `Mailbox.sender_filter`, `_search_from()`
  (критерий `FROM "<адрес>"` в `uid("search", ...)`) и `_sender_matches()`
  (сравнение адреса из `parseaddr`, без учёта регистра). Заголовок `From`
  проверяется ещё раз: даже если сервер вернул чужое письмо, оно
  не импортируется и остаётся непрочитанным.
- `app/templates/_rosreestr_mail_panel.html` — поле
  `id="mail_sender_filter"` с подсказкой, стоит после папки и перед
  галками обработки ответов.
- Тесты: `tests/test_mail_settings.py` — значение по умолчанию у нового
  ящика и в `mail.env`, сохранение своего и пустого адреса, старая запись
  без поля, проверки схемы, поле и его значение на странице, передача
  адреса в `Mailbox` при проверке почты; `tests/test_rosreestr.py` —
  `FakeImap` запоминает критерии `SEARCH`,
  `test_sender_matches_ignores_case_and_display_name`,
  `test_fetch_reads_only_letters_from_sender_filter`,
  `test_fetch_without_sender_filter_searches_all_unread`.
- Документация: `README.md` (пункт о поле), `PROJECT_MAP.md` (§4.4).


## Письма-уведомления Росреестра: прочитано без разбора (12.12.2026)

Росреестр присылает вместе с ответами письма «Уведомление о приеме запроса»
и «Уведомление об изменении плановой даты». Документов в них нет, поэтому
теперь «Проверить почту» и планировщик только помечают их прочитанными:
ссылки в тексте не ищутся, файлы не скачиваются, в списке ответов такие
письма не появляются.

- `app/adapters/mail_receiver.py` — `NOTIFICATION_SUBJECTS` (две темы)
  и `_is_notification()`: тема сравнивается без учёта регистра по вхождению,
  поэтому номер обращения и другие слова вокруг не мешают. В
  `fetch_attachments()` после проверки отправителя такое письмо помечается
  прочитанным (`uid("store", uid, "+FLAGS", "\Seen")`) и пропускается:
  ссылки не ищутся, вложения не собираются, файлы не скачиваются. Письма
  чужого отправителя по-прежнему остаются непрочитанными.
- Тесты: `tests/test_rosreestr.py` — у `html_letter()` параметр `subject`,
  `test_fetch_marks_notice_read_without_processing` (тема с номером КУВД
  и тема в верхнем регистре): письмо прочитано, `_download_link`
  не вызывался, вложений нет.
- Документация: `README.md` (раздел «Ответы из Росреестра: почтовый ящик»),
  `PROJECT_MAP.md` (§4.4).
- Проверки: `pytest tests/test_rosreestr.py -k "fetch or collect_links or
  download_file_name or decode or sender" -q` — 17 зелёных;
  `pytest tests/test_rosreestr.py -k notice -q` — 2 зелёных;
  `pytest tests/test_mail_settings.py -q` — 39 зелёных;
  `python -m compileall -q app tests` — без ошибок.


## Письма «Уведомление о приеме …»: расширенное исключение (12.12.2026)

Росреестр присылает не только «Уведомление о приеме запроса», но и другие
письма о приёме («…о приеме заявления», «…о приеме документов»). Прежнее
исключение срабатывало на полной фразе, и такие письма попадали в разбор.

- `app/adapters/mail_receiver.py` — в `NOTIFICATION_SUBJECTS` осталась короткая
  фраза «Уведомление о приеме»: она покрывает любое продолжение, сравнение
  по вхождению без учёта регистра (`_is_notification()`), поэтому номер
  обращения и слова вокруг не мешают. Поведение для известных тем не
  изменилось: после проверки отправителя письмо помечается прочитанным
  и пропускается.
- Тесты: `tests/test_rosreestr.py` — в `test_fetch_marks_notice_read_without_processing`
  добавлен случай «Уведомление о приеме заявления № 1234567».
- Документация: `README.md`, `PROJECT_MAP.md` (§4.4).
- Проверки: `pytest tests/test_rosreestr.py -k notice -q`,
  `pytest tests/test_rosreestr.py -q`, `python -m compileall -q app tests`.


## Осталось
- Ничего: миграция `0002_probate_cases` прогнана на реальном PostgreSQL
  (06.12.2026, переносная сборка 17.5 в `%LOCALAPPDATA%\PortalPostgreSQL`;
  подробности — `memory-bank/progress.md`, запись 73).

## Отложено
- Дочерние сущности дела (наследники, документы, движения по делу) — по
  требованиям не создавались.
- Аудит изменений и мягкое удаление (`deleted_at`) — не требовались.
