# Карта проекта

> Снимок на 12.12.2026, коммит `0ddc7c7` (ветка `main`). Правки 06–12.12.2026
> (PostgreSQL, «Наследственные дела», ответы Росреестра, «Папка наследственного
> дела») в коммит не вошли — они в рабочем дереве.
> Документ описывает фактическую структуру кода. Источник истины — код и
> `clinerules/`; при расхождении с `README.md` или `memory-bank/` ориентируйтесь
> на код.

## 1. Назначение и состав

Внутренний портал нотариальной конторы для локальной сети: серверный рендеринг
Jinja2, FastAPI и PostgreSQL. Клиентского фреймворка и сборщика нет — интерактивность
обеспечивают обычные ES5-скрипты из `app/static/js/`.

| Параметр | Значение |
| --- | --- |
| Точка входа | `app/main.py` → `app.main:app` |
| Python | 3.11+ (в окружении 3.12) |
| Веб-сервер | Uvicorn, обычно `http://127.0.0.1:8000` |
| ORM | SQLAlchemy 2.0 async + `asyncpg`, схема — Alembic (`alembic/versions/`) |
| БД | PostgreSQL по `DATABASE_URL` (локально — переносной кластер `%LOCALAPPDATA%\PortalPostgreSQL`) |
| Шаблоны | Jinja2, `app/templates/` |
| Статика | `app/static/`, монтируется на `/static`: адреса со `?v=N` кэшируются на год (`immutable`), без версии — `no-cache` |
| Авторизация | bcrypt + JWT HS256 в httpOnly-cookie `portal_token` |
| Функциональные модули | `auth`, `calculators`, `templates_db`, `tasks`, `settings` (внутри — почта и ответы Росреестра), `backup`, `inheritance_export` |
| Разделы вне `modules/` | `app/api/v1/` — JSON-API (`/api/v1/cases`, `/api/v1/rosreestr`); `app/web/` — страницы `/cases/` и `/rosreestr/`; `app/models/` — `case.py`, `rosreestr.py`; `app/services/` — логика дел, почты и файлов ответов |
| Клиентские скрипты | 19 файлов в `app/static/js/` |
| Jinja-шаблоны | 44 файла в `app/templates/` (включая `base.html` и эталон `_block_template.html`) |
| Внешние интеграции | Google Календарь (OAuth-клиент + Calendar API, `SetupCal.md`), почтовый ящик Росреестра (IMAP) и файлы ответов (`app/services/rosreestr_scheduler.py`) |

## 2. Слои и направление зависимостей

```mermaid
flowchart LR
    Browser["Браузер<br/>HTML + CSS + JS"]
    Static["app/static<br/>css, js, img"]
    Main["app/main.py<br/>FastAPI, lifespan, errors"]
    Render["core/templating.py<br/>render() и общий контекст"]
    Auth["modules/auth<br/>/auth/*"]
    Calc["modules/calculators<br/>/calculators/*"]
    TDB["modules/templates_db<br/>/templates-db/*"]
    Tasks["modules/tasks<br/>/tasks/*"]
    Settings["modules/settings<br/>/settings/*"]
    Backup["modules/backup<br/>/settings/backup/*"]
    GCal["modules/google_calendar<br/>service.py, OAuth + API"]
    Cases["web/routes.py, api/v1/cases.py<br/>/cases/*"]
    Rreestr["web/rosreestr_routes.py<br/>api/v1/rosreestr.py<br/>/rosreestr/*"]
    Google["Google Calendar API<br/>внешний сервис"]
    Services["service.py модулей<br/>бизнес-логика"]
    ORM["SQLAlchemy async<br/>AsyncSession"]
    DB[("PostgreSQL<br/>portal")]

    Browser -->|HTTP| Main
    Browser -.->|GET /static| Static
    Main --> Auth
    Main --> Calc
    Main --> TDB
    Main --> Tasks
    Main --> Settings
    Main --> Backup
    Main --> Cases
    Main --> Rreestr
    Settings --> GCal
    GCal -->|HTTPS| Google
    Auth --> Render
    Calc --> Render
    TDB --> Render
    Tasks --> Render
    Settings --> Render
    Backup --> Render
    GCal --> Render
    Render -->|HTML| Browser
    Auth --> Services
    Calc --> Services
    TDB --> Services
    Tasks --> Services
    Settings --> Services
    Backup --> Services
    Cases --> Services
    Rreestr --> Services
    Services --> ORM
    ORM --> DB
```

Ключевые правила:

- Роутеры подключаются только в `app/main.py`; префиксы задаются там же:
  `auth` — `/auth`, `calculators` — `/calculators`, `tasks` — `/tasks`,
  `templates_db` — `/templates-db`, JSON-API дел и Росреестра — `/api/v1`.
  У `settings`, `backup`, `app/web/routes.py` (`/cases/...`) и
  `app/web/rosreestr_routes.py` (`/rosreestr/...`) пути прописаны целиком,
  поэтому они подключаются без префикса.
- Разделы резервной копии регистрируются в реестре `modules/backup/registry.py`:
  ядро бэкапа не знает ни одной таблицы. Новый модуль добавляет
  `app/modules/<модуль>/backup.py` с `register(BackupSection(...))` и один
  импорт в `main.py` — `service.py` при этом не правится.
- Все страницы рендерятся через `render()` из `app/core/templating.py`, который
  добавляет `user`, `initials`, `role_label`, `role_labels`, `active_menu`,
  `tasks_badge`. Фрагменты для JavaScript (например, порция карточек
  «Базы знаний») рендерит `render_partial()` из того же файла — без шапки,
  меню и общего контекста.
- Метку «Задачи» в меню (числа «ничьи | мои в работе» и число срочных карточек
  сотрудника) считает HTTP-middleware `tasks_menu_badge` в `app/main.py`: кладёт
  `request.state.tasks_badge`, `render()` переносит его в шаблон.
- Модели (`modules/*/models.py`, `app/models/*.py`) импортируются в
  `app/main.py`, чтобы таблицы попали в `Base.metadata`: по нему работают
  миграции Alembic и модуль резервного копирования.
- Индексы объявлены в `__table_args__` моделей и создаются миграциями
  `alembic/versions/`; `create_all` в коде нет.
- Ответы сжимает `GZipMiddleware` (`minimum_size=1024`, `compresslevel=6`) —
  он добавлен последним и потому оказывается внешним слоем, поэтому сжимает
  в том числе `/static`. Мелкие ответы, которые приходят чанками (числа метки
  «Задачи» на `/tasks/state`), сжимаются в любом случае.
- `calculators` не имеет моделей и не пишет в БД: расчёты либо клиентские, либо
  выполняются чистой функцией в `service.py`.
- `templates_db` работает с БД через собственный `service.py`; его `models.py`
  не импортирует `auth.models`, а ссылается на таблицу `users` строкой.

## 3. Структура каталогов

```text
Portal/
├── app/
│   ├── main.py                  сборка FastAPI, статика, роутеры, /dashboard, метка меню
│   ├── core/
│   │   ├── config.py            Settings из .env (pydantic-settings)
│   │   ├── database.py          async engine, sessionmaker, get_db()
│   │   ├── folder_dialog.py     стандартное окно Windows «Выберите папку/файл» (PowerShell + IFileOpenDialog)
│   │   ├── security.py          bcrypt, JWT, cookie portal_token
│   │   ├── sync.py              версия раздела, SectionState, mark_fragment — синхронизация экранов
│   │   └── templating.py        render(), render_partial(), initials(), ROLE_LABELS, MENU_PANEL/USERS/PROFILE
│   ├── api/v1/                  JSON-API: cases.py (/api/v1/cases), rosreestr.py
│   ├── web/                     HTML-страницы вне modules/: routes.py — реестр
│   │                            наследственных дел (/cases/...), rosreestr_routes.py —
│   │                            ответы Росреестра (/rosreestr/...)
│   ├── models/                  case.py — notary_probate.cases, rosreestr.py — ответы и объекты
│   ├── services/                case_service, mail_settings, rosreestr_files,
│   │                            rosreestr_link_service, rosreestr_response_service,
│   │                            rosreestr_scheduler (опрос ящика)
│   ├── db/
│   │   └── base.py              единый DeclarativeBase
│   ├── modules/
│   │   ├── auth/                пользователи, вход, роли, профиль
│   │   ├── backup/              резервное копирование: реестр разделов и файл JSON
│   │   ├── calculators/         каталог и страницы калькуляторов
│   │   ├── google_calendar/     OAuth-клиент, токен, события Google Календаря
│   │   ├── inheritance_export/  путь к базе Access (.mdb) и резервная копия, чтение дел по году
│   │   ├── settings/            справочники и разделы настроек
│   │   ├── tasks/               раздел «Задачи»: карточки канбан-доски, корзина
│   │   │                        и справочник контактов (таблица contacts)
│   │   └── templates_db/        база знаний: разделы, теги, блоки
│   ├── templates/
│   │   ├── base.html            общий каркас, шапка, меню, блок scripts
│   │   ├── _macros.html         иконки и строки статуса
│   │   ├── _users_panel.html    раздел «Пользователи» внутри настроек
│   │   ├── _inheritance_tariff_panel.html   региональный тариф наследства
│   │   ├── _inheritance_cases_panel.html    наследственные дела: путь к базе, копия, папка по умолчанию
│   │   ├── _google_calendar_panel.html      связь с Google Календарём
│   │   ├── _card_templates_panel.html       шаблоны карточек (раздел настроек)
│   │   ├── _rosreestr_mail_panel.html       ящик Росреестра: адрес, папки, галки
│   │   ├── _backup_panel.html              резервное копирование
│   │   ├── auth/                login.html, profile.html
│   │   ├── dashboard/           index.html
│   │   ├── calculators/         index + 9 страниц + _block_template.html
│   │   ├── rosreestr/           list.html — ответы из писем, detail.html — карточка
│   │   │                        документа, письмо и привязка к делу
│   │   ├── cases/               list.html — реестр дел с кнопкой «Импорт»,
│   │   │                        export.html — импорт дел за год из файла .mdb,
│   │   │                        detail.html / form.html / not_found.html
│   │   ├── settings/            index.html — меню разделов настроек
│   │   ├── tasks/               index.html — доска с окнами создания и правки,
│   │   │                        trash.html — корзина, form.html — карточка,
│   │   │                        contacts.html — справочник «Контакты»,
│   │   │                        _board.html — столбцы доски (страница и фрагмент),
│   │   │                        _form_fields_main.html / _form_fields_extra.html
│   │   │                        — общие части полей
│   │   └── templates_db/        index, _cards, section_form, block_form, block_view
│   └── static/
│       ├── css/styles.css       рабочая копия дизайн-кода
│       ├── img/logo.jpg
│       └── js/                  19 клиентских скриптов (включая cases.js,
│                                rosreestr-mail.js, nasledstvo-*.js,
│                                udostoverenie-kopiy.js)
├── clinerules/
│   ├── 01-carcass.md            стек, структура, запреты
│   └── 02-calculators.md        правила и эталоны калькуляторов
├── memory-bank/                 справочник состояния проекта
├── alembic/                     миграции PostgreSQL: env.py, script.py.mako, versions/
│                                (7 миграций 0001–0007)
├── scripts/create_admin.py      создание администратора
├── scripts/check_pages.py       проверка страниц: код, размер, время (только GET)
├── scripts/seed_cases.py        демонстрационные дела для проверки реестра
├── scripts/drop_mojibake_cases.py  поиск/удаление дел с испорченной кодировкой
├── scripts/clear_cases.py       очистка реестра перед повторным экспортом
├── scripts/clear_rosreestr.py   очистка раздела «Ответы из Росреестра»
├── scripts/start_pg.bat         поднять переносной PostgreSQL (зовут run.bat/start.bat)
├── scripts/stop_pg.bat          штатно остановить переносной PostgreSQL
├── docs/                        справка: memory_map.md, progress.md, modules/, changelog-archive/
├── desktop/                     настольная сборка: launcher.py, build.py, portal.spec, portal.iss
├── tests/                       pytest: conftest (база <portal>_test, временные настройки почты без mail.env), test_cases, test_settings,
│                                test_inheritance_export (импорт из .mdb), test_mail_settings,
│                                test_rosreestr, test_clear_rosreestr,
│                                test_launcher_env (пароль PG и `.env` лаунчера)
├── alembic.ini                  конфиг Alembic (DSN берётся из настроек портала)
├── requirements.txt             зафиксированные зависимости
├── run.bat                      запуск: venv, зависимости, .env, админ, сервер
├── clear_bd.bat                 очистка реестра наследственных дел (clear_cases.py)
├── clear_rr.bat                 очистка раздела «Ответы из Росреестра» (clear_rosreestr.py)
├── README.md                    вход, роли, запуск, импорт наследственных дел
├── DB_ND.md                     поля базы наследственных дел Access (снимок 10.12.2026)
├── SetupCal.md                  инструкция подключения Google Календаря
├── config/google_calendar/      ключ OAuth-клиента и токен (не в git)
├── config/inheritance_cases/    файл .mdb с данными наследственных дел (не в git)
├── backups/                     резервные копии портала portal-backup-*.json (не в git)
├── .env.example                 шаблон настроек
├── uvicorn.log                  лог запуска (игнорируется)
└── uvicorn.err                  баннер запуска (игнорируется)
```

`venv/`, `__pycache__/`, `.env` и `*.log` исключены через `.gitignore`.

## 4. Функциональные модули

Детальные описания модулей, маршрутов, связки «шаблон → JavaScript», модели данных и технического долга перенесены в `docs/modules/`:

| Модуль | Файл с деталями |
| --- | --- |
| auth — вход и пользователи | docs/modules/auth.md |
| calculators — калькуляторы | docs/modules/calculators.md |
| templates_db — база знаний | docs/modules/templates_db.md |
| tasks — задачи | docs/modules/tasks.md |
| settings — настройки | docs/modules/settings.md |
| rosreestr — ответы из Росреестра | docs/modules/rosreestr.md |
| file_preview — просмотр PDF из сохранённого файла | docs/modules/file_preview.md |
| backup — резервное копирование | docs/modules/backup.md |
| inheritance_export — импорт из Access | docs/modules/inheritance_export.md |
| cases — наследственные дела | docs/modules/cases.md |
| google_calendar — Google Календарь | docs/modules/google_calendar.md |
| модель данных и БД (§7) | docs/modules/data-model.md |
| технический долг и особенности (§11) | docs/modules/tech-debt.md |

## 5. Маршруты

Обозначения доступа: **все** — без авторизации, **авторизован** — любой активный
сотрудник, **admin** — только роль `admin`.

Остальные маршруты (`§5.2`–`§5.8`) — в файлах модулей из таблицы §4 выше.

### 5.1. Корень и панель (`app/main.py`)

| Метод | Путь | Доступ | Обработчик | Результат |
| --- | --- | --- | --- | --- |
| GET | `/` | все | `root` | `303` на `/dashboard` |
| GET | `/dashboard` | авторизован | `dashboard` | `dashboard/index.html`; `?denied=1` — пояснение об отказе |
| GET | `/files/archive-pdf` | авторизован | `files_routes.archive_pdf` | PDF из сохранённого файла (`application/pdf`, `Content-Disposition: inline`) по подписанной ссылке `?token=…`; `404` — подделанная или истёкшая ссылка, файла нет, PDF в архиве нет, записи архива нет или он больше 32 МиБ |

Ссылку для `/files/archive-pdf` строит `services/file_preview.preview_url(path,
member="")` (токен: срок + абсолютный путь [+ запись ZIP], подпись HMAC-SHA256
на `SECRET_KEY`, TTL — час): раздел передаёт путь к своему файлу, подменить
его (и запись архива) в адресе нельзя. `pdf_links(path)` даёт пары «подпись,
адрес» на каждый PDF. Маршрут отдаёт PDF из `.pdf` или из ZIP (обычный
документ раньше служебного уведомления) и не знает, из какого раздела пришла
ссылка, — порядок подключения в `docs/modules/file_preview.md`.

Обработчики ошибок: `401` → `/auth/login`, `403` → `/dashboard?denied=1`.

Middleware `tasks_menu_badge` работает на каждый `GET` страницы, кроме
`/static`: определяет пользователя по cookie (та же логика, что
у `get_optional_user` — активный пользователь из `users`), считает
`count_menu_badge` и кладёт результат в `request.state.tasks_badge` — это три
числа: ничьи карточки, карточки сотрудника в работе и его карточки со сроком
на исходе (по третьему `base.html` показывает значок предупреждения).
Без сессии значение — `None`, поэтому страница входа и статика обходятся
без запросов к БД и лишней работы. Найденный пользователь кладётся ещё
и в `request.state.user`: зависимость маршрута (`auth.dependencies._resolve_user`)
берёт его оттуда и не читает ту же строку `users` второй раз. На путях,
которые middleware пропускает (`/static`, `/tasks/board`), атрибута нет —
там пользователя ищет сама зависимость.

## 8. Основные сценарии

Сценарии §8.1–§8.4 и §8.6–§8.8 (вход, калькуляторы, шаблоны, задачи, настройки,
Росреестр, резервные копии, импорт из Access, наследственные дела) — в файлах
модулей выше; здесь остаётся только общий сценарий отрисовки страницы.

### 8.5. Рендеринг страницы

```text
middleware tasks_menu_badge (GET, кроме /static) → request.state.tasks_badge
  → роут → render(request, "module/page.html", user=..., active_menu=...)
    → core/templating.py добавляет user, initials, role_label, role_labels,
      active_menu, tasks_badge
    → Jinja2: base.html + {% block content %} + {% block scripts %}
    → HTMLResponse
```

`active_menu` управляет подсветкой пункта меню: `templates_db`, `calculators`,
`users`, `profile`, `panel`, `tasks`, `settings`. `tasks_badge` — метка
«Задачи»: `base.html` выводит по ней два якоря — `span.menu__count[data-menu-badge]`
(текст `X | Y`, расшифровка в `title`) сразу после слова «Задачи» и значок
срока `span[data-menu-badge-due]` у правого края пункта (тот же
`icon_due_alert`, что в карточке доски). Порядок внутри кнопки меню:
иконка → `.menu__text` → `.menu__count` → значок срока. Раскладку задаёт
модификатор `menu__item--tasks`: `.menu__text` в нём не растягивается
(`flex: none`), поэтому счётчик стоит вплотную к слову, а свободное место
забирает `margin-left: auto` значка; в остальных пунктах `flex: 1` уводит
`.menu__count` вправо. Своего `display` у значка нет намеренно — правило
в авторском CSS перебило бы атрибут `hidden`, которым управляет шаблон и JS.
Оба якоря нужны `js/tasks.js`: после перетаскивания карточки текст и `title`
метки и видимость значка переписываются из ответа `/tasks/move/{id}`, без
перезагрузки страницы. На экранах ≤900px `.menu__count` скрыт общим
медиазапросом, поэтому значок срока стоит прямо после слова.

## 9. Где что менять

### Новый калькулятор

1. Добавить карточку в `CALCULATOR_BLOCKS` (`app/modules/calculators/service.py`)
   — в тот блок, где калькулятор должен стоять на странице списка.
2. Добавить `GET`-роут в `app/modules/calculators/routes.py`.
3. Создать шаблон в `app/templates/calculators/`.
4. Для клиентского расчёта создать `app/static/js/<slug>.js` и подключить его
   в `{% block scripts %}` вместе с `money-input.js`.
5. Для выпадающих списков добавить справочник `*_LABELS` в
   `app/modules/calculators/schemas.py` и передать его из роута.
6. Для серверного расчёта добавить схему ввода, функцию в `service.py` и
   `POST`-обработчик.
7. Проверить страницу и обновить эту карту и `memory-bank/`.

### Новый модуль

1. Создать `app/modules/<модуль>/` с `models.py`, `schemas.py`, `service.py`,
   `routes.py` (при необходимости `dependencies.py`).
2. Импортировать модели в `app/main.py` (`# noqa: F401`), чтобы таблицы попали
   в `Base.metadata`, и создать миграцию Alembic для новых таблиц.
3. Подключить роутер в `app/main.py` с нужным префиксом.
4. Добавить шаблоны в `app/templates/<модуль>/`.
5. При необходимости добавить пункт меню в `app/templates/base.html` и
   константу `MENU_*` в `core/templating.py` или роутере модуля.
6. Не добавлять новые зависимости без изменения правил проекта.

### Подключение нового раздела к резервной копии

1. Создать `app/modules/<модуль>/backup.py`: описать `BackupSection`
   (`key`, `title`, `order`, `export`, `import_`, при необходимости `clear`
   и `after_commit`) и вызвать `register(...)` при импорте модуля.
2. Выбрать `order` по зависимостям: раздел, чьи строки ссылаются на `users.id`,
   обязан идти после `users` (сейчас `users` 10, `inheritance` 20,
   `card_templates` 25, `templates_db` 30, `tasks` 40, `contacts` 45,
   `google_calendar` 50).
3. Добавить в `app/main.py` один импорт рядом с моделями:
   `from app.modules import <модуль> as <модуль>_backup  # noqa: F401`.
4. Ничего не менять в `app/modules/backup/service.py` — ядро о разделе не знает.
5. Проверить: раздел попал в `counts`, восстановление возвращает его данные,
   ошибка формы даёт `400` с русским текстом.

### Подключение внешнего сервиса (пример — Google Календарь)

1. Секреты (ключ OAuth-клиента, токен, почта аккаунта) держать в `config/`
   и в `.gitignore`, в шаблоны и логи их не выводить.
2. Состояние связи описывать неизменяемым `dataclass` и отдавать странице одним
   вызовом `get_status()`; исключения не должны ронять рендер.
3. Долгие операции (вход в Google) запускать в отдельном потоке и опрашивать
   состояние через `GET .../connect/status`.
4. Ошибки переводить в текст для нотариуса и подсказку «что проверить» —
   в `SetupCal.md` уже собран разбор типовых причин.
5. Инструкцию по настройке на стороне сервиса хранить в корне (`SetupCal.md`)
   и ссылаться на неё из `README.md`.

### Новая страница или пункт меню

- Страница: роут → `render()` → шаблон, наследующий `base.html`.
- Меню: форма/ссылка в `base.html` + сравнение `active_menu`.
- Доступ: `CurrentUser` для сотрудников, `AdminUser`/`require_role("admin")`
  для административных разделов.

### Ссылка в карточку наследственного дела из другого раздела

- Карточка дела (`/cases/{id}`) открывает вкладку по параметру `tab`: без
  параметра — «Подробно», `tab=requests` — «Запросы», `tab=rosreestr` —
  «Росреестр»; неизвестное значение даёт «Подробно».
- Переход из раздела «Ответы из Росреестра» несёт `?tab=rosreestr`: столбец
  «Дело» в списке (`rosreestr/list.html`) и кнопка «Открыть дело» в карточке
  ответа (`rosreestr/detail.html`).
- Другие разделы, ведущие в карточку дела, добавляют свой `tab` так же —
  `cases_detail` менять не нужно.

### Просмотр файла раздела (PDF во вкладке)

1. В обработчике карточки получить путь к сохранённому файлу и ссылки:
   `preview_files = file_preview.pdf_links(path)` (`app/services/file_preview.py`)
   — у ZIP сервис сам находит все PDF (обычный документ раньше служебного
   уведомления), отдельный `.pdf` берётся целиком; нет PDF или файла — пустой
   список. Одна ссылка — `file_preview.preview_url(path)` (адрес или `None`).
2. Передать список в `render()` и вывести ссылку на общий маршрут
   `/files/archive-pdf` (`btn btn--ghost btn--icon`, макрос `icon_eye`,
   `target="_blank" rel="noopener"`, `href` — адрес первого PDF) только когда
   ссылки есть. PDF больше одного — кнопке `data-pdf-list="<id скрытого
   списка>"`, рядом скрытый `ul.case-files[id]` со ссылками на каждый PDF,
   на странице одно окно `dialog.modal.modal--pdf#pdf-list-dialog`
   (`ul[data-pdf-list-items]`) и `js/pdf-list.js`: окно встаёт в левый верхний
   угол кнопки (не помещается вниз — над кнопкой), строка открывает свой PDF
   в новой вкладке. В карточке ответа Росреестра кнопка стоит перед подписью
   «Тип документа» внутри её колонки (`case-field__label--action`, flex): ввод
   поля не сдвигается и начинается на одной вертикали с остальными значениями.
3. В списке ссылки считают один раз на страницу — словарём `preview_files`
   (id строки → пункты «подпись, адрес») в `asyncio.to_thread`: оглавление
   каждого архива читается один раз, а строки без PDF получают тире вместо
   кнопки. Пример — `rosreestr_list` (`app/web/rosreestr_routes.py`):
   `rosreestr_response_service.preview_files`, кнопка выводится первым
   столбцом, перед «Получено», без заголовка (`<th aria-label="Просмотр">`).
   В блоке «Наследственное дело» поле «№ дела» шире на 40% (`case-field--num-40`).
4. Свой маршрут разделу не нужен: путь и запись архива защищены подписью
   в токене (`SECRET_KEY`, срок 60 минут), доступ проверяет `CurrentUser`
   в `app/web/files_routes.py`.

### Стили

- Единственный файл стилей — `app/static/css/styles.css`, его отдают шаблоны.
- Корневой `styles.css` (архив утверждённого дизайн-кода) удалён 11.12.2026
  по решению пользователя: расхождение двух копий больше не поддерживается.
- Новые классы — БЭМ-подобные, токены цветов и шрифтов уже заданы в `:root`.

### Изменение схемы БД

- Схему меняет только миграция Alembic: `alembic revision --autogenerate -m "…"`
  (проверить файл), затем `alembic upgrade head`; портал выполняет
  `upgrade head` и сам при следующем старте.
- `create_all` не используется: он не добавляет колонки в существующую таблицу,
  поэтому даже для новой колонки нужна миграция.
- Последовательности `id` после восстановления копии поднимает
  `core.database.sync_sequences`: строки приходят с явными `id`, а счётчик сам
  не растёт.
- После изменения модели обновить `schemas.py`, `service.py`, формы и шаблоны.

## 10. Запуск и проверка

### Запуск

```powershell
run.bat
# или
venv\Scripts\Activate.ps1
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Портал: <http://127.0.0.1:8000/auth/login>.

Первый администратор:

```powershell
python scripts/create_admin.py
python scripts/create_admin.py --name "Иванов Иван Иванович" --password "..."
```

### Настольная сборка (установщик)

`desktop/` — отдельный слой доставки: он не импортируется порталом и не меняет
`app/`. `desktop/launcher.py` поднимает тот же `app.main:app` через `uvicorn`
в фоновом потоке, открывает браузер и держит значок в трее (pystray). Каталог
программы — рабочий каталог процесса, поэтому относительные пути портала
(`backups/`, `.env`, `config/google_calendar/`) указывают рядом
с `Portal.exe`; `.env` создаётся при первом запуске со случайным `SECRET_KEY`
и строкой подключения к PostgreSQL, а если в базе ещё нет сотрудников, тогда же
добавляется нотариус «Админ» с паролем `111111` (`seed_default_admin`: пакет
ставится «под ключ», данные существующей установки не меняются).

```text
desktop/launcher.py            сервер + трей (ключи --autostart, --no-browser,
                               --port, --create-admin)
desktop/make_icon.py           logo.jpg -> portal.ico (16…256)
desktop/portal.spec            PyInstaller: onedir, console=False, hiddenimports
desktop/portal.iss             Inno Setup: %LOCALAPPDATA%\Programs\NotaryPortal,
                               автозапуск HKCU\...\Run, портативный PostgreSQL 17
                               (bin, lib, share) в %LOCALAPPDATA%\PortalPostgreSQL,
                               initdb/pg_ctl/psql в [Code], удаление по задаче
desktop/build.py               сборка одной командой (pip -> icon -> exe -> setup),
                               поиск PostgreSQL 17 (--pg-dir), библиотеки Visual C++
                               для него (/DVcDir) и проверка asyncpg
```

Порядок сборки: `desktop/build.py` → `dist/Portal/Portal.exe` (+ рядом копии
`app/templates`, `app/static`, `alembic.ini` с папкой `alembic/`,
`scripts/create_admin.py`, `portal.ico`) →
`output/Portal-Setup-<версия>.exe`. Шаблоны и статика кладутся рядом с exe
намеренно: `app/main.py` монтирует их относительными путями от рабочего
каталога, а не от `_internal`. Версию задаёт `desktop/build.py` (`--version`,
по умолчанию `1.4.6`) ключом `/DAppVersion`, запасное значение —
`#define AppVersion` в `portal.iss`; выпуск 1.2.0 (07.11.2026): 773 файла,
`Portal.exe` 13 474 999 байт, установщик 34 933 640 байт; выпуск 1.4.0
(19.12.2026): установщик с портативным PostgreSQL — 63 541 870 байт; выпуск
1.4.1 (20.12.2026): замена `.env` прошлых версий со строкой SQLite — 63 537 943 Б;
выпуск 1.4.2 (20.12.2026): окно выбора файла открывается с владельцем —
окном переднего плана, `Portal.exe` 15 308 830 байт, установщик 63 536 969 Б;
выпуск 1.4.3 (20.12.2026): библиотеки Visual C++ 2015–2022 для портативного
PostgreSQL (`/DVcDir` → `pgsql\bin`), `alembic.ini` без кириллицы, `.env` с
`CHANGE-ME` лечится по `credentials.txt` — установщик 64 042 916 Б;
выпуск 1.4.4 (22.12.2026): существующий кластер без `credentials.txt`
принимается установщиком (`AdoptExistingCluster`, порт из настроек кластера),
`credentials.txt` и рабочий `.env` при обновлении не перезаписываются —
`Portal.exe` 15 333 532 Б, установщик 64 538 870 Б;
выпуск 1.4.5 (22.12.2026): каталог архивов ответов Росреестра `STORAGE_DIR`
по записям базы (`StorageDirFromDb`, `UpdateStorageDirInEnv`), `.env` пишется
в UTF-8 без BOM (`SaveTextUtf8`), файл архива ищется по имени внутри
`STORAGE_DIR` (`resolve_path`) — `Portal.exe` 15 333 993 Б, установщик
64 551 789 Б;
выпуск 1.4.6 (22.12.2026): исправлен валидатор пунктов шаблона карточки
(`CardTemplateInput.validate_checks` возвращает очищенный список) —
`Portal.exe` 15 310 559 Б, установщик 64 048 596 Б.

Готовый установщик в git не хранится (`desktop/dist/`, `desktop/build/`,
`desktop/output/` — в `.gitignore`): сборка выкладывается вложением к
GitHub-релизу `v<версия>` публичного репозитория
`https://github.com/serginyakow-rgb/Portal` (образец — `v1.4.3` от 21.12.2026,
`Portal-Setup-1.4.3.exe`, 64 040 554 Б); тег аннотированный, ставится на коммит
«Память проекта» после основного. Порядок выпуска (версия → сборка → проверка
установкой → коммит и `git push origin main` → тег и `git push origin v<версия>`
→ релиз с описанием «Что нового» и вложением exe → хеш и тег в память) —
`README.md`, раздел «Выпуск релиза на GitHub».

Установщик 1.4.0 ставит базу «под ключ»: в архив входят `bin`, `lib` и
`share` портативного PostgreSQL 17 из `{#PgDir}` (`/DPgDir`, по умолчанию
`desktop/pgsql`, затем `%LOCALAPPDATA%\PortalPostgreSQL\pgsql`,
`C:\Program Files\PostgreSQL\17`; `find_pg_dir` проверяет `initdb.exe`,
`pg_ctl.exe`, `postgres.exe`, `psql.exe`, `libpq.dll`, `lib/plpgsql.dll`,
`share/postgres.bki`; без `doc`, `include`, pgAdmin 4 и StackBuilder).
Выпуск 1.4.3 добавил библиотеки Visual C++ для PostgreSQL: в дистрибутиве EDB
их нет (лежат только в pgAdmin 4\python), а на чистой Windows без пакета
«Visual C++ Redistributable 2015-2022» их нет и в System32 — `initdb`
падал с 0xC0000135 (STATUS_DLL_NOT_FOUND, код 1073741515), кластер не
создавался, установщик писал `.env` с заглушкой `CHANGE-ME`, и портал
показывал «Не указан пароль PostgreSQL». `stage_vc_runtime()` в `build.py`
берёт `vcruntime140.dll`, `vcruntime140_1.dll`, `msvcp140.dll` и ещё семь
библиотек из System32 машины сборки в `desktop\build\vcredist`, проверяет
разрядку PE (0x8664) и падает, если обязательной библиотеки нет; `portal.iss`
кладёт `{#VcDir}\*.dll` в `pgsql\bin` (Windows ищет DLL сначала рядом с exe).
Отдельно `alembic.ini` держится в чистом ASCII: alembic читает его в
кодировке локали (`encoding="locale"`), и русские комментарии давали
`UnicodeDecodeError` при старте на компьютере с нерусской локалью.
Секция `[Code]` в `portal.iss` при `ssPostInstall` (если нет
`data\PG_VERSION`): `initdb -U postgres -A scram-sha-256 --pwfile -E UTF8
--locale=C` со случайным паролем, дописывает в `postgresql.conf`
`listen_addresses='127.0.0.1'`, `port=5432`, `max_connections=60`,
`timezone='UTC'`, поднимает сервер `pg_ctl -w -t 60 start`, через `psql`
создаёт роль `portal` (случайный пароль) и базу `portal`, проверяет вход
ролью `portal`, пишет `credentials.txt` и `{app}\.env` (`DATABASE_URL`,
`SECRET_KEY` 64 hex — только если файла нет, в нём `CHANGE-ME` или строка
подключения SQLite `sqlite+aiosqlite`/`sqlite://`: `.env` от версии до
06.12.2026 заменяется — драйвера `aiosqlite` в сборке нет, и `Portal.exe` с
таким файлом падал с «No module named 'aiosqlite'»). Если кластер уже есть,
пароль роли `portal` читается из `credentials.txt`
(`PortalPasswordFromCredentials`) и `.env` пишется по нему (`WriteEnvFile`) —
обновление с ручной установки запускается без правки настроек руками.
С 1.4.4 это работает и для кластера, заведённого вручную по README (тогда
`credentials.txt` нет): `ClusterPort()` берёт порт из `postgresql.auto.conf` /
`postgresql.conf` (`PortFromConfFile`, значение по умолчанию 5432) — у
кластера по README это 5433, раньше `.env` писался с `PG_PORT = 5432` и портал
не находил базу; `AdoptExistingCluster()` задаёт роли `portal` новый случайный
пароль: дописывает первыми строками `pg_hba.conf` блок `trust` для 127.0.0.1 и
::1 с меткой `TRUST_MARK` (`portal-installer`), `PgReloadOrStart()`
перечитывает конфигурацию (или поднимает остановленный сервер), `PsqlRun()`
выполняет SQL через `psql -f` (SQL во временном файле, `-w` — пароль не
спрашивать) ролью-суперпользователем кластера (`postgres`, затем `portal`):
`ALTER ROLE portal … PASSWORD` → при неудаче `CREATE ROLE portal …` →
`CREATE DATABASE portal` (ошибка «уже существует» допустима) → проверка
`SELECT 1` ролью `portal`; затем `pg_hba.conf` возвращается в исходном виде
(`StripInstallerTrust()` убирает и блок прерванной прошлой установки), сервер
снова получает `reload`, пароль пишется в `credentials.txt`
(`SavePortalPassword()`: строку `portal=…` не перезаписывает, недостающую
дописывает, сохраняя `postgres=…`). Не вышло — окно с причиной, путями к
`pg_ctl.out`/`psql.out` и готовой строкой `DATABASE_URL` (раньше был только
`Log`, невидимый пользователю, и портал падал с «Не указан пароль PostgreSQL»).
Правило для будущих выпусков: параметры доступа (`credentials.txt`) и рабочий
`.env` установщик только читает; нового пароля/`SECRET_KEY` при обновлении
существующей установки не генерирует.
С 1.4.5 установщик ещё и прописывает в `.env` каталог архивов ответов
Росреестра (`STORAGE_DIR`). `StorageDirFromDb(порт, пароль)` читает `psql`
(`-X -w -q -t -A -f`, `SET client_encoding TO 'UTF8'`) `stored_path` из
`notary_probate.rosreestr_responses` (свежие по `id DESC LIMIT 200`), выводит
пути в `Utf8Decode` (в путях кириллица — имя пользователя) и берёт папку
первого существующего файла вида `C:\…`: у базы, заведённой в папке
репозитория или перенесённой с другого компьютера, `stored_path` абсолютные, и
с относительным `STORAGE_DIR=config/rosreestr` (папка рядом с `Portal.exe`)
кнопка «Просмотр документа» пропадала. Рабочий `.env` правится построчно
(`UpdateStorageDirInEnv`: заменяется только относительный `STORAGE_DIR=`,
абсолютный путь и `.env` с базой на другом компьютере не трогаются,
недостающая строка дописывается); `.env` не ASCII — возвращает False, и файл
переписывает `WriteEnvFile` с сохранением `SECRET_KEY`. `.env` пишется в
UTF-8 без BOM (`SaveTextUtf8` → `SaveStringsToUTF8FileWithoutBOM`):
`SaveStringToFile` пишет в кодировке локали, а pydantic читает `.env` как
UTF-8. В существующем кластере `InitDatabase` перед этим поднимает сервер
(`PgReloadOrStart` — после `StopPostgres` в `ssInstall` он бывает остановлен).
Вторая линия защиты — в приложении: `rosreestr_files.resolve_path`, не найдя
файл по пути из базы (вне `STORAGE_DIR` или файла там нет), ищет файл с тем же
именем внутри `STORAGE_DIR` (имена на диске — UUID) и всё равно проверяет
вложенность в `STORAGE_DIR`; `remove_file` и `copy_to_case_folder` работают
через него, поэтому чужие файлы с тем же именем не трогаются.
`launcher.is_sqlite_url()` до старта сервера показывает причину с путём к
`.env`, если SQLite-строка всё же осталась.
Перед копированием файлов и при удалении `[Code]` останавливает портал
(`taskkill`) и кластер (`pg_ctl stop -m fast`). `[UninstallDelete]`:
`PortalPostgreSQL\pgsql` удаляется всегда, кластер и `{app}` — по задаче
`removedata`. `verify_bundle()` в `build.py` требует в
`_internal\asyncpg` модули `protocol`/`pgproto` (libpq приложению не нужна).

Особенности, которые нельзя ломать при правках:

- приложение оконное (`console=False`), поэтому `stdout`/`stderr` перенаправляются
  в `portal-desktop.log`, а `uvicorn` запускается с `log_config=None` — иначе
  записи уходят в несуществующую консоль;
- повторный запуск ловится мьютексом `Local\NotaryPortalDesktopTray`, порт
  берётся первый свободный (по умолчанию `PORTAL_PORT` из `.env`);
- перед стартом uvicorn launcher проверяет PostgreSQL (`database_endpoint`,
  `ensure_local_postgres`): если строка подключения ведёт на этот компьютер,
  а порт закрыт, поднимает кластер `%LOCALAPPDATA%\PortalPostgreSQL` командой
  `pg_ctl start` (как `scripts\start_pg.bat`; сначала переносная сборка
  `pgsql\bin\pg_ctl.exe`, затем установленный PostgreSQL 17). Пароль-заглушка
  `CHANGE-ME` в `.env` и недоступная база дают окно с причиной и путём к `.env`
  до запуска сервера — вместо общего «сервер не поднялся на порту 8000».
  С 1.4.3 `ensure_env_file()` сам подставляет пароль роли `portal` из
  `credentials.txt` (`postgres_password_from_credentials`) и в новый `.env`,
  и в оставшийся от неудачной установки файл с заглушкой, поэтому окно
  появляется только когда пароля нет вовсе (база не создана);
  `alembic/env.py` зовёт `fileConfig` только при запуске из командной строки,
  чтобы миграции при старте не гасили файловый журнал `portal-desktop.log`;
- `--create-admin` вызывает `scripts/create_admin.py` через `importlib` и сам
  создаёт консоль (`AllocConsole`), потому что у оконной сборки её нет;
- меню трея — ровно четыре пункта: «Открыть в браузере» (он же пункт по
  умолчанию, двойной щелчок по значку), «Адрес подключения для локальных ПК:
  `http://<адрес>:<порт>`» (щелчок копирует адрес через `clip.exe` и показывает
  уведомление; без сети пункт неактивен и сообщает «сеть не найдена»),
  «Открыть папку с данными» (каталог программы) и «Выход». Пунктов про
  автозапуск, брандмауэр, резервные копии, журнал и создание администратора
  в меню нет: автозапуск включает установщик (задача `autostart` в `portal.iss`),
  разрешение в брандмауэре спрашивает сам Windows при первом запуске (ручная
  команда `netsh` — в README), а администратора заводят ярлыком из «Пуска»;
- адрес для других компьютеров считает `lan_portal_url`: адрес основного
  интерфейса (UDP-сокет с фиктивным подключением, иначе `lan_addresses`);
- учётная запись «Админ»/`111111` создаётся только в собранном приложении
  (`sys.frozen`) и только если таблица `users` пуста; импорт `app.*` идёт
  внутри функции, после `os.chdir(app_dir())`, а движок после вставки
  освобождается (`engine.dispose()`), иначе uvicorn получает соединения из
  чужого цикла событий.

### Проверки

Автотесты — `pytest` в `tests/` (приложение целиком на базе `<portal>_test`).
Рабочие приёмы рядом:

| Что проверяется | Команда / способ |
| --- | --- |
| Автотесты | `python -m pytest -q` (все), `python -m pytest tests/test_inheritance_export.py -q` (экспорт дел) |
| Синтаксис JS | `node --check app/static/js/<файл>.js` |
| Синтаксис Python | `python -m py_compile <файл>` |
| Компиляция всего пакета | `python -m compileall -q app` |
| Компиляция шаблонов | Jinja2 `Environment.get_template()` по всем `app/templates/**/*.html` |
| Пробелы в diff | `git diff --check` |
| Схема PostgreSQL | `python -m alembic upgrade head`, затем `python -m alembic current` → `0007_rosreestr_responses (head)`; `python -m alembic check` → «No new upgrade operations detected» (сверка моделей со схемой, включая таблицы схемы `notary_probate`) |
| Перенос данных в PostgreSQL | восстановление из резервной копии портала: `POST /settings/backup/restore` или файл `backups/portal-backup-*.json` |
| HTTP и наличие элементов | `python scripts/check_pages.py` — коды, размер ответа, медиана времени; вход от первого активного admin, только GET. Разовые проверки — одноразовый Python-скрипт с cookie `portal_token` |
| Клиентский расчёт | Node + DOM-заглушка, загрузка реального JS |
| Вёрстка | headless Chrome, сравнение `getBoundingClientRect()` |
| Статика | `GET /static/...` → `200`, актуальное содержимое; `?v=N` → `Cache-Control: public, max-age=31536000, immutable`, без версии — `no-cache` |

Для HTTP-проверок сервер должен быть запущен. Одноразовые скрипты и скриншоты
держат вне репозитория (например, в `%TEMP%`).

## 11. Технический долг и особенности

Все пункты технического долга и особенности (автотесты, кэши справочников,
SQLite/PostgreSQL, пароли в копии, папка `backups/`) — в `docs/modules/tech-debt.md`.

## 12. Поддержание карты

Карту нужно обновлять при:

- добавлении или удалении модуля, роута, шаблона или JS-файла;
- изменении модели данных или схемы БД;
- изменении способа расчёта калькулятора;
- изменении меню, ролей или правил доступа;
- изменении команд запуска и проверки.

При расхождении карты и кода приоритет у кода. После правок проверяйте ссылки,
Mermaid-блоки и таблицы, затем выполняйте `git diff --check`.
