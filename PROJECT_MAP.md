# Карта проекта

> Снимок на 28.10.2026, коммит `a37b0f5` (ветка `main`). В него вошли правки
> 28.10.2026 — значок срока у метки «Задачи» и новая раскладка пункта меню
> (счётчик сразу за словом, значок у правого края).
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
| Функциональные модули | `auth`, `calculators`, `templates_db`, `tasks`, `settings`, `google_calendar` |
| Клиентские скрипты | 14 файлов в `app/static/js/` |
| Jinja-шаблоны | 33 файла в `app/templates/` (включая `base.html` и эталон `_block_template.html`) |
| Внешние интеграции | Google Календарь (OAuth-клиент + Calendar API), настройка — `SetupCal.md` |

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
    Services --> ORM
    ORM --> DB
```

Ключевые правила:

- Роутеры подключаются только в `app/main.py`; префиксы задаются там же:
  `auth` — `/auth`, `calculators` — `/calculators`, `tasks` — `/tasks`,
  `templates_db` — `/templates-db`. У `settings` и `backup` пути прописаны
  целиком (`/settings/...`), поэтому они подключаются без префикса.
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
- Модели импортируются в `app/main.py` до `Base.metadata.create_all`, иначе
  SQLAlchemy не создаст их таблицы.
- Индексы, добавленные в модели позже, досоздаёт `_ensure_indexes()`
  в `app/main.py` (`index.create(checkfirst=True)` по всем таблицам метаданных):
  `create_all` пропускает уже существующую таблицу целиком, вместе с её новыми
  индексами. Запуск повторяем — готовые индексы пропускаются, схема не меняется.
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
│   │   ├── folder_dialog.py     стандартное окно Windows «Выберите папку» (PowerShell + WinForms)
│   │   ├── security.py          bcrypt, JWT, cookie portal_token
│   │   ├── sync.py              версия раздела, SectionState, mark_fragment — синхронизация экранов
│   │   └── templating.py        render(), render_partial(), initials(), ROLE_LABELS, MENU_PANEL/USERS/PROFILE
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
│   │   ├── _backup_panel.html              резервное копирование
│   │   ├── auth/                login.html, profile.html
│   │   ├── dashboard/           index.html
│   │   ├── calculators/         index + 9 страниц + _block_template.html
│   │   ├── cases/               list.html — реестр дел с кнопкой «Импорт»,
│   │   │                        export.html — экспорт дел за год из файла .mdb,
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
│       └── js/                  16 клиентских скриптов
├── clinerules/
│   ├── 01-carcass.md            стек, структура, запреты
│   └── 02-calculators.md        правила и эталоны калькуляторов
├── memory-bank/                 справочник состояния проекта
├── alembic/                     миграции PostgreSQL: env.py, script.py.mako, versions/
├── scripts/create_admin.py      создание администратора
├── scripts/check_pages.py       проверка страниц: код, размер, время (только GET)
├── scripts/seed_cases.py        демонстрационные дела для проверки реестра
├── scripts/drop_mojibake_cases.py  поиск/удаление дел с испорченной кодировкой
├── scripts/clear_cases.py       очистка реестра перед повторным экспортом
├── scripts/start_pg.bat         поднять переносной PostgreSQL (зовут run.bat/start.bat)
├── scripts/stop_pg.bat          штатно остановить переносной PostgreSQL
├── tests/                       pytest: conftest (база <portal>_test), test_cases,
│                                test_settings, test_inheritance_export (экспорт из .mdb)
├── styles.css                   утверждённый дизайн-код (корневая копия)
├── alembic.ini                  конфиг Alembic (DSN берётся из настроек портала)
├── requirements.txt             зафиксированные зависимости
├── run.bat                      запуск: venv, зависимости, .env, админ, сервер
├── clear_bd.bat                 очистка реестра наследственных дел (clear_cases.py)
├── README.md                    вход, роли, запуск, экспорт наследственных дел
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

### 4.1. `app/modules/auth` — вход и пользователи

| Файл | Назначение |
| --- | --- |
| `models.py` | модель `User` (таблица `users`) |
| `schemas.py` | `LoginForm`, `UserCreate`, `AdminUserUpdate`, `PasswordChange`, `name_key()` |
| `service.py` | поиск, создание, переименование, смена пароля, удаление, аутентификация |
| `dependencies.py` | `CurrentUser`, `OptionalUser`, `require_role()` |
| `routes.py` | `APIRouter(prefix="/auth")`: вход, выход, пользователи, профиль |

Модель `User`:

- `id` — первичный ключ;
- `full_name` — ФИО, оно же логин (только русские буквы, пробел и дефис);
- `name_key` — нормализованное имя без учёта регистра, уникально;
- `hashed_password` — bcrypt-хеш;
- `password_plain` — пароль в открытом виде для просмотра администратором;
- `role` — `admin` («Нотариус») или `user` («Сотрудник»);
- `is_active` — активность учётной записи;
- `created_at` — дата создания.

Механика доступа:

1. `POST /auth/login` проверяет имя и пароль через `authenticate_user()`.
2. При успехе `create_access_token(subject=str(user.id), role=user.role)`
   подписывает JWT HS256.
3. Токен кладётся в httpOnly-cookie `portal_token` (`SameSite=Lax`, срок
   `ACCESS_TOKEN_EXPIRE_MINUTES`, по умолчанию 480 минут).
4. `get_current_user()` декодирует токен, читает пользователя по `id` и
   проверяет `is_active`; в токене нет имени, поэтому переименование не рвёт
   сессию.
5. `require_role("admin")` ограничивает раздел «Пользователи».
6. Неавторизованный запрос (`401`) перенаправляется на `/auth/login`, запрос без
   прав (`403`) — на `/dashboard?denied=1`.

### 4.2. `app/modules/calculators` — калькуляторы

| Файл | Назначение |
| --- | --- |
| `routes.py` | каталог, страницы калькуляторов, серверный расчёт госпошлины |
| `schemas.py` | валидация госпошлины и справочники подписей `*_LABELS` |
| `service.py` | `CALCULATOR_BLOCKS`, тарифы, `calculate_gosposhlina()`, `format_money()` |

Моделей БД у модуля нет. Каталог карточек задаётся кортежем `CALCULATOR_BLOCKS`
в `service.py` (блоки разделены линиями на странице списка); чтобы добавить
калькулятор, нужно добавить карточку в нужный блок, роут, шаблон и (для
клиентского расчёта) JS-файл. Карточка каталога — ссылка `a.card` на страницу
расчёта: щелчок по любой её части открывает калькулятор, отдельной кнопки
«Открыть» нет (вид карточки — без синего цвета и подчёркивания — задаёт правило
`a.card` в `styles.css`); калькулятор без `url` выводится карточкой
`article.card` без ссылки.

Страницы раздела:

| Калькулятор | Где считается | Ключевая логика |
| --- | --- | --- |
| Расчет и сдача | браузер | `raschet-i-sdacha.js`, пятнадцать сумм и поле «Итого» |
| Купля-продажа, обязательная форма | браузер | `calculators.js`, тариф 0,5 %, минимум 300 ₽, максимум 20 000 ₽ |
| Удостоверение ДКП, необязательная форма | браузер | `udostoverenie-dkp.js`, категории получателя |
| Удостоверение дарения недвижимости | браузер | `udostoverenie-dareniya.js`, категории получателя |
| Выделение долей по МСК | браузер | `vydelenie-doley-msk.js`, подбор доли, стоимость, нотариальный тариф и льгота |
| Госпошлина | сервер | `POST /calculators/gosposhlina` → `GosposhlinaInput` → `calculate_gosposhlina()` |

Клиентские калькуляторы:

- обновляют показатели при каждом `input`;
- перехватывают `submit` и не отправляют форму;
- хранят введённые значения в `localStorage`;
- форматируют суммы через `money-input.js`;
- не пишут данные на сервер.

Серверный калькулятор госпошлины:

- принимает форму с суммой, типом сделки и категорией плательщика;
- валидирует данные Pydantic-схемой;
- считает чистую функцию `calculate_gosposhlina()`;
- возвращает тот же шаблон с результатом или сообщением об ошибке.

### 4.3. `app/modules/templates_db` — база знаний

| Файл | Назначение |
| --- | --- |
| `models.py` | `Section`, `Tag`, `TemplateBlock`, ассоциативная таблица `block_tags` |
| `schemas.py` | валидация разделов, заготовок, тегов, превью |
| `service.py` | CRUD, поиск, теги, порционная выдача заготовок, преобразование ORM в схемы чтения |
| `routes.py` | `APIRouter(tags=["templates_db"])`: разделы, заготовки, поиск, догрузка порции карточек |

Модели:

- `Section` — раздел базы (`name` уникально, `description`, `sort_order`);
- `Tag` — тег в нижнем регистре (`name` уникально);
- `TemplateBlock` — заготовка (`section_id`, `title`, `body`, `created_by`,
  `created_at`, `updated_at`);
- `block_tags` — связь многие ко многим между заготовками и тегами с
  каскадным удалением связей.

Особенности:

- автор хранится как `users.id`; `models.py` не импортирует `auth.models`
  (в роутах `User` используется только для аннотаций);
- связь автора загружается жадно (`lazy="joined"`), потому что ленивая
  загрузка в async-сессии запрещена;
- новые теги создаются автоматически при сохранении заготовки;
- удалить непустой раздел нельзя — `SectionNotEmptyError`;
- после успешных действий выполняется `303 RedirectResponse` с флагом
  `?saved=1`, `?created=1`, `?updated=1` или `?deleted=1`;
- правка и удаление карточки возвращают сотрудника туда, откуда он её открыл:
  форма окна правки несёт скрытое поле `return_to` (адрес страницы из
  `_db_return_url`, без флагов результата), `_redirect_after_change`
  принимает только адреса с префиксом `/templates-db` и добавляет к ним
  `?saved=1` или `?deleted=1`; чужой или пустой адрес заменяется на
  `/templates-db/?saved=1` (`?deleted=1`).
- карточки на странице базы отдаются порциями: `list_blocks_page()` возвращает
  `(карточки, всего найдено)`, страница берёт первые `BLOCKS_PAGE_SIZE` (30),
  остальные догружает кнопка «Загрузить ещё…» — `GET /templates-db/blocks/more`
  отдаёт только разметку карточек (`templates_db/_cards.html`), а
  `render_partial()` рендерит её без шапки и меню.

### 4.4. `app/modules/settings` — справочники и разделы настроек

| Файл | Назначение |
| --- | --- |
| `models.py` | `InheritanceTariff` (таблица `inheritance_tariffs`: `asset_type`, `rate`); `CardTemplate` (таблица `card_templates`: `title`, `checks` JSON) |
| `schemas.py` | `InheritanceTariffInput`: вид имущества до 200 символов, тариф — целое больше нуля; `CardTemplateInput`: название до 200 символов и до 10 пунктов проверки (`MAX_TEMPLATE_CHECKS`); `MailAccountInput`: ящик Росреестра — сервер, порт 1–65535, логин, пароль, папка (`inbox`/`custom`, без кавычки в имени) и две настройки обработки ответов (вторая без первой снимается) |
| `service.py` | список, чтение, создание, правка и удаление строк справочника; `list_card_templates()`, `get_card_template()`, `create_card_template()`, `update_card_template()`, `delete_card_template()` — шаблоны карточек раздела «Задачи» |
| `routes.py` | `APIRouter(tags=["settings"])`: пользователи, тариф, наследственные дела (путь к базе, папка по умолчанию), шаблоны карточек, Google Календарь, почта Росреестра (`/settings/rosreestr-mail`) |

Особенности:

- доступ ко всем маршрутам закрыт `require_role("admin")` (`AdminUser`);
- страница `settings/index.html` — общее меню разделов слева (`?section`), справа
  подключается партиал `_users_panel.html`, `_backup_panel.html`,
  `_inheritance_tariff_panel.html`, `_inheritance_cases_panel.html`,
  `_card_templates_panel.html`, `_google_calendar_panel.html` или
  `_rosreestr_mail_panel.html`;
- значки пунктов меню настроек повторяют главное меню: «Региональный тариф
  для наследства» — `icon_calculator` (как «Калькуляторы»), «Наследственные
  дела» — `icon_probate_cases` (как одноимённый раздел), «Шаблоны карточек
  для раздела «Задачи»» — `icon_tasks` (как «Задачи»); эти же макросы
  использует `base.html`, поэтому значки главного меню и настроек
  не расходятся;
- `_render_settings()`, `_render_tariffs_section()` и
  `_render_card_templates_section()` собирают контекст страницы,
  ошибки валидации возвращаются с кодом `400` без редиректа;
- раздел «Шаблоны карточек для раздела «Задачи» хранит шаблоны в таблице
  `card_templates`; список идёт в алфавитном порядке названий
  (`list_card_templates()` — `ORDER BY title, id`, как у списков сотрудников
  и контактов), поэтому новый шаблон встаёт на своё место, а не в конец;
  тот же список читают формы раздела «Задачи» (`tasks/routes.py`:
  `_card_type_options`), поэтому поле «Тип задачи» идёт в том же алфавитном
  порядке, что и список в настройках (§5.6);
  в разделе два окна с одинаковыми полями: «Добавить шаблон»
  (`#card-template-modal`, кнопка «Добавить») и «Редактирование шаблона»
  (`#card-template-edit-modal`, ссылка «Изменить» в строке списка) — оба
  открывает `js/card-templates.js`. Ссылка «Изменить» несёт JSON шаблона
  (`data-template`) и адреса сохранения и удаления, поэтому окно заполняется
  сохранёнными данными и открывается без перезагрузки страницы; без скрипта
  она работает как переход на `?edit=<id>`, и сервер отдаёт окно уже
  заполненным. Форма обоих окон отправляет `title`, `checks_on` (номера
  отмеченных строк) и `checks_text` (все десять описаний по порядку строк) —
  маршрут оставляет описания только отмеченных строк, поэтому сохранённые
  пункты идут подряд; шаблон без пунктов разрешён;
- столбца «Пунктов» в таблице нет: сколько пунктов у шаблона, видно по списку
 в правом столбце страницы. Кнопка-глаз (`btn btn--ghost btn--icon`, иконка
 `icon_eye(16)` из `_macros.html` — как у «Задачи по сотрудникам» в «Задачах»)
 в строке списка показывает пункты шаблона только на чтение: `js/card-templates.js`
 собирает список в блоке `data-template-view-panel` из того же `data-template`
 (чек-боксы отмечены и заблокированы), без окна и без перезагрузки страницы;
 без скрипта кнопка ничего не открывает, а пункты по-прежнему видны при переходе
 на `?edit=<id>`;
- кнопки окна правки шаблона — как у окна «Редактирование карточки» раздела
  «Задачи»: «Сохранить изменения» (`btn--primary`), «Отмена» (`btn--ghost`)
  и «Удалить шаблон» (`btn btn--ghost btn--danger`); удаление отправляет ту же
  форму на `/{id}/delete` через `formaction`, а подтверждение спрашивает своё
  окно `#template-confirm` (как у форм с `data-confirm` в других разделах);
- шаблоны карточек входят в резервную копию отдельным разделом
  `card_templates` (§4.6): у таблицы `card_templates` нет внешних ключей ни в
  одну сторону, поэтому восстановление — обычная замена строк с сохранением
  `id`, а пункты (`checks`) переносятся в исходном порядке; шаблон без пунктов
  допустим, пробелы в описаниях схлопываются, пустые описания выбрасываются;
- успешные действия завершаются `303` с флагом `?created=1`, `?updated=1`,
  `?deleted=1`, `?uploaded=1`, `?disconnected=1`;
- раздел «Наследственные дела» (`/settings/inheritance-cases`) хранит источник
  дел: полный путь к файлу базы Access (`.mdb`) на компьютере портала — поле
  «Полный путь к файлу базы Access» и кнопка «Проверить и сохранить» — и
  резервную копию файла (`config/inheritance_cases/cases.mdb`). Путь проверяет
  и хранит модуль `inheritance_export` (§4.7): расширение, размер, сигнатура
  и чтение таблицы `Inheritance`; кнопка «Обновить копию из файла» копирует
  базу на сервере без браузера, «Забыть файл» убирает путь. Из этого файла
  реестр дел переносит дела за выбранный год — см. §5.8;
- третья панель раздела — **«Директорий по умолчанию»**: поле «Выбор папки»
  только для чтения (`id="inheritance_default_directory"`) и кнопка
  «Выбрать папку», которая открывает стандартное окно Windows на компьютере
  портала (`app/core/folder_dialog.py`, §4.8) и записывает в поле полный путь
  выбранной папки. Рядом — «Очистить поле» (кнопка `formaction`), она убирает
  настройку. Окно открывается в сохранённой папке, а пока её нет — в папке
  файла базы. Загрузка файла через браузер (`type="file"`, `multipart/form-data`)
  из раздела убрана: копия обновляется только из файла по пути;
- раздел «Резервное копирование» живёт в отдельном модуле — см. §4.6;
- раздел **«Ответы из Росреестра»** (`/settings/rosreestr-mail`) хранит ящики
  в `config/rosreestr/mail.json` через `services/mail_settings.py` (каталог
  исключён из git: в файле пароль). У каждого ящика сервер, порт, логин, пароль,
  папка с письмами, поле `sender_filter` — «Проверять письма от адресата»
  (по умолчанию `noreply-site@rosreestr.ru`; заполненное поле ограничивает
  чтение письмами этого отправителя, пустое — все письма папки) — и две
  настройки обработки ответов: `auto_link` —
  «Привязывать ответ к наследственному делу автоматически» (проверяется в
  `rosreestr_link_service.autolink_response`) и `auto_copy_to_case` —
  «Скачивать файл ответа в папку наследственного дела» (передаётся в
  `link_response(copy_file=…)` при авто- и ручной привязке). Вторая настройка
  без первой не сохраняется: без автопривязки архиву некуда попасть в папку
  дела. Один ящик отмечен основным — его читают кнопка «Проверить почту» и
  планировщик; пока сохранённых ящиков нет, действуют `MAIL_*` из `mail.env`
  с обеими настройками включёнными, а кнопка «Взять ящик из mail.env»
  переносит их в настройки портала. Пароль в форме не показывается: пустое
  поле при правке означает «не менять». Связку галок на странице держит
  `js/rosreestr-mail.js`, но сервер проверяет то же правило сам. Поле
  «Проверять письма от адресата» (`sender_filter`, по умолчанию
  `noreply-site@rosreestr.ru`) уходит в `fetch_attachments`: `Mailbox`
  добавляет к поиску критерий `FROM "<адрес>"`, а заголовок `From` проверяет
  ещё раз через `parseaddr` (регистр не важен) — письмо от другого адреса
  не импортируется и остаётся непрочитанным. Пустое поле — читаются все
  письма папки. Письма, в теме которых есть «Уведомление о приеме» (дальше
  может идти «запроса», «заявления», «документов»), или «Уведомление
  об изменении плановой даты» (`NOTIFICATION_SUBJECTS`) портал
  не разбирает: `_is_notification()` сравнивает тему без учёта регистра
  по вхождению, письмо сразу помечается прочитанным
  (`uid("store", uid, "+FLAGS", "\Seen")`), поэтому ссылки в тексте
  не ищутся, вложения не собираются и файлы не скачиваются. Имя папки
  может быть на русском: `adapters/mail_receiver.py` кодирует его в modified
  UTF-7 (RFC 3501, §5.1.3), потому что `imaplib` отправляет строковые
  аргументы команд как ASCII. Если сервер отверг UTF-7 (проверено на
  `imap.mail.ru`: `NO [NONEXISTENT]` при имени в UTF-7 и `OK` при UTF-8),
  `_select_folder` повторяет `SELECT` байтами UTF-8 — `imaplib` пропускает
  их без перекодировки. Недоступная папка возвращается сообщением `MailError`,
  а не страницей 500. Сохранение ящика проверяется там же (`check_mailbox`):
  портал входит в ящик и открывает папку только на чтение
  (`_select_folder(..., readonly=True)`), поэтому проверка не помечает письма
  прочитанными и ничего не скачивает. Причина отказа (логин/пароль, сервер
  не отвечает, папки нет) показывается в разделе, а ящик не сохраняется;
  кнопка `skip_check` («Сохранить без проверки») обходит проверку, когда
  сервер временно недоступен. При правке с пустым паролем проверка идёт
  с сохранённым паролем.

### 4.5. `app/modules/google_calendar` — связь с Google Календарём

| Файл | Назначение |
| --- | --- |
| `service.py` | состояние связи, загрузка ключа, вход в Google, проверка токена, тестовое событие |
| `__init__.py` | пустой: модуль используется как `from app.modules.google_calendar import service` |

Ключевые константы `service.py`:

| Константа | Значение | Смысл |
| --- | --- | --- |
| `CONFIG_DIR` | `config/google_calendar` | каталог ключа и токена (в `.gitignore`) |
| `CREDENTIALS_PATH` | `.../credentials.json` | ключ OAuth-клиента, загруженный нотариусом |
| `TOKEN_PATH` | `.../token.json` | токен доступа, полученный после входа |
| `ACCOUNT_PATH` | `.../account.txt` | почта подключённого аккаунта |
| `SCOPES` | `https://www.googleapis.com/auth/calendar` | полный доступ к календарю |
| `MAX_CREDENTIALS_SIZE` | 64 КБ | предел размера загружаемого файла ключа |
| `CONNECT_TIMEOUT_SECONDS` | 300 | ожидание кода подтверждения от Google |
| `LOOPBACK_HOSTS` | `localhost`, `127.0.0.1`, `::1` | вход разрешён только на самом сервере |
| `DEFAULT_EVENT_TIME` | `09:00` | время события из карточки, если поле времени пустое |
| `EVENT_DURATION_MINUTES` | 60 | длительность события, созданного из карточки |

Публичные функции: `get_status()` → `GoogleCalendarStatus` (`libraries_installed`,
`has_credentials`, `has_token`, `connected`, `account`, `message`),
`save_credentials()`, `delete_credentials()`, `disconnect()`, `start_connect()`,
`connect_state()`, `create_test_event()`, `create_task_event()`, `last_test_event()`,
`is_connected()`, `is_loopback_host()`, `libraries_available()`.

Как работает:

1. Нотариус загружает JSON OAuth-клиента типа **Desktop app**; файл проверяется
   по размеру и содержимому (`installed`/`web`, `client_id`) и кладётся в
   `config/google_calendar/credentials.json`.
2. `start_connect()` поднимает фоновый поток: `InstalledAppFlow.run_local_server()`
   слушает loopback-порт, поэтому вход выполняется только на компьютере с
   порталом. Состояние опрашивает `google-calendar.js` через
   `/settings/google-calendar/connect/status`.
3. Полученный токен сохраняется в `token.json`; при истечении он обновляется по
   refresh-токену без участия пользователя.
4. `create_test_event()` создаёт событие «Проверка связи с Google Календарём» на
   завтра, 10:00, в часовом поясе сервера и возвращает ссылку на событие.
5. `create_task_event(title, due_date, start_time)` создаёт событие из карточки
   задачи: заголовок — «Заголовок карточки», дата — «Срок», время — поле
   `GoogCalTime` (пустое или некорректное — `DEFAULT_EVENT_TIME`), длительность —
   `EVENT_DURATION_MINUTES`. Вызывается из `tasks.routes.task_create` через
   `run_in_threadpool`, уже после сохранения карточки.
6. Ошибки входа переводятся в понятный текст функциями `_connect_error_message()`
   и `_connect_error_hint()` (тестовые пользователи, статус Testing, доступ к
   scope, `redirect_uri_mismatch`).

### 4.6. `app/modules/backup` — резервное копирование

| Файл | Назначение |
| --- | --- |
| `registry.py` | контракт раздела `BackupSection`, реестр `SECTIONS`, `register()`, `ordered_sections()`, `sections_by_key()`, ошибка `BackupValidationError`, флаги выгрузки `export_options()`/`options()`, накопитель предупреждений `collect_warnings()`/`warn()` |
| `sections.py` | семь разделов портала (`users`, `inheritance`, `card_templates`, `templates_db`, `tasks`, `contacts`, `google_calendar`) и `register_sections()` |
| `schemas.py` | `BackupEnvelope` (оболочка файла), `BackupFile` (файл в папке), `RestoreReport` (отчёт), константы формата, имя файла и предел загрузки 20 МБ |
| `service.py` | `build_backup`, `dumps`, `load`, `restore_backup`, `save_to_disk`, `list_backups`, `read_backup_file` |
| `routes.py` | `APIRouter(tags=["backup"])`: страница раздела, создание копии, список файлов, скачивание, восстановление |
| `models.py` | таблиц нет — файл с docstring для единообразия структуры модуля |
| `__init__.py` | регистрирует разделы при импорте: единственная «точка подключения» в `main.py` |

Контракт раздела — `registry.BackupSection`:

| Поле | Смысл |
| --- | --- |
| `key` | ключ раздела в файле копии и в отчёте (`users`, `tasks`, ...) |
| `title` | подпись раздела для сообщений нотариусу |
| `order` | место в порядке зависимостей: вставка по возрастанию, очистка по убыванию |
| `export(db)` | выгрузка plain-данных (даты — ISO-строки), пригодных для `json.dumps` без своих кодировщиков |
| `import_(db, data)` | восстановление через ORM с сохранением `id`; при несоответствии формы — `BackupValidationError` с русским текстом |
| `clear(db)` | удаление своих строк перед вставкой; `None` — таблиц у раздела нет |
| `after_commit` | раздел пишет файлы: `import_` вызывается после commit БД, а сбой попадает в предупреждения |

Порядок разделов (`order`): `users` 10 → `inheritance` 20 → `card_templates` 25 →
`templates_db` 30 → `tasks` 40 → `contacts` 45 → `google_calendar` 50 (файлы,
после commit). Раздел, чьи строки ссылаются на `users.id`, обязан идти после
`users`; очистка таблиц идёт в обратном порядке — от «детей» к «родителям».
У `contacts` и `card_templates` внешних ключей нет, поэтому 45 и 25 — просто
места: контакты между «Задачами» и файлами Google, шаблоны карточек сразу
за региональными тарифами.

Формат файла — один JSON: `format` = `notary-portal-backup`, `format_version`
= 1, `created_at` (UTC без пояса), `app_commit`, `counts` и `sections`. Имя
файла — `portal-backup-YYYYMMDD-HHMMSS.json` (время сервера; при совпадении
секунды добавляется `-2`, `-3`…). Папка — `BACKUP_DIR` из настроек
(`backups/`), создаётся в `lifespan` (`app/main.py`).

Секреты в копии:

- `hashed_password` и `password_plain` попадают в файл только с флагом
  «Включить открытые пароли». Без него восстановление сохраняет прежние
  пароли существующих сотрудников, а новых импортирует неактивными и пишет
  предупреждение в отчёт: пароль им выдаёт нотариус.
- Ключ и токен Google — только с флагом «Включить ключ и токен Google
  Календаря» (`google_calendar.export_state()` / `import_state()`). Файлы,
  которых в копии нет, не удаляются: старая копия не рвёт настроенную связь.

Что важно при правках:

- ядро (`service.py`) не знает конкретных таблиц: всё про данные — в разделах;
- восстановление всегда «заменить всё» и всегда одной транзакцией: ошибка
  раздела откатывает БД, файл пользователя на диск не пишется;
- перед восстановлением портал собирает автобэкап текущего состояния
  (с паролями и секретами Google), поэтому даже отклонённый файл оставляет
  свежую копию;
- имя файла проверяется (`portal-backup-*.json`, без `../` и абсолютных
  путей), предел загрузки — 20 МБ, в журнал попадают только имена и счётчики.

### 4.7. `app/modules/inheritance_export` — данные для импорта дел из базы Access

| Файл | Назначение |
| --- | --- |
| `service.py` | путь к файлу базы Access на компьютере портала, его проверка и хранение; папка по умолчанию; резервная копия файла; выбор источника для импорта |
| `reader.py` | чтение таблицы `Inheritance` и отбор дел выбранного года; проверка файла для настроек (`probe_cases`) |
| `mdb_memo.py` | дочитывание Memo-полей, которые теряет `access-parser` (см. §5.8) |
| `__init__.py` | модуль используется как `from app.modules.inheritance_export import service` |

Ключевые константы `service.py`:

| Константа | Значение | Смысл |
| --- | --- | --- |
| `EXPORT_DIR` | `config/inheritance_cases` | каталог настроек и копии (в `.gitignore`) |
| `EXPORT_FILE_NAME` | `cases.mdb` | фиксированное имя копии: разбор не зависит от имени файла нотариуса |
| `META_FILE_NAME` | `cases.json` | сведения о копии: имя файла, дата, размер и время источника |
| `SETTINGS_FILE_NAME` | `settings.json` | путь к файлу базы на компьютере портала и сведения о его проверке |
| `DEFAULT_DIRECTORY_KEY` | `default_directory` | ключ `settings.json`: полный путь к папке по умолчанию |
| `MAX_EXPORT_SIZE` | 64 МБ | предел размера файла базы |
| `EXPORT_SUFFIX` | `.mdb` | допустимое расширение (база Access 97–2003) |
| `ACCESS_SIGNATURE` | `Standard Jet DB` | сигнатура базы Access после четырёх служебных байт |

Ключевые константы `reader.py`:

| Константа | Значение | Смысл |
| --- | --- | --- |
| `CASES_TABLE` | `Inheritance` | таблица наследственных дел в базе Access |
| `REQUIRED_COLUMNS` | `Fio`, `CaseNumber`, `CaseDate`, `CaseCloseDate`, `Deleted` | без них таблицу не разобрать |
| `COLUMN_TESTATOR` | `Testator` | XML с реквизитами наследодателя |
| `COLUMN_ADD_TESTATOR_INFO` | `AddTestatorInfo` | XML с документом наследодателя (вид, номер, кем и когда выдан) |
| `DOCUMENT_TYPES` | код → название | справочник видов документов, удостоверяющих личность (коды ФНС: `21` — паспорт РФ, `22` — загранпаспорт и т. д.) |
| `UNKNOWN_DOCUMENT_TEMPLATE` | `Документ, код {code}` | незнакомый код вида документа не теряется: так он попадает в карточку |
| `MAX_ERRORS` | 20 | сколько пояснений к пропущенным строкам показывает отчёт |
| `EMPTY_DATE_YEAR` | 1900 | пустая дата Access (`1899-12-30`) — «дата не задана» |

Публичные функции: `get_status()` → `InheritanceExportStatus` (`uploaded`,
`file_name`, `size_text`, `uploaded_at` — копия; `source_path`,
`source_available`, `source_size_text`, `source_modified_at`, `source_rows`,
`source_in_use`, `source_error`, `copy_stale` — файл по пути;
`default_directory` — папка по умолчанию),
`get_source_path()`, `validate_source_path(raw) -> (путь, ошибка)`,
`remember_source_path(path, rows=None)`, `delete_source_path()`,
`get_default_directory()`, `remember_default_directory(path)` (ошибка или
`None`), `delete_default_directory()`,
`resolve_source()` → `SourceFile` (`path`, `file_name`, `size_text`,
`modified_at`, `from_path`) или `None`, `copy_from_source()` (ошибка или `None`),
`save_export(raw, file_name)` (текст ошибки или `None`), `delete_export()`,
`probe_cases(path)` → число строк таблицы `Inheritance`, `read_cases(path, year)`
→ `ReadResult` (`year`, `cases`, `total_rows`, `year_rows`, `deleted_rows`,
`invalid_rows`, `errors`), `build_cases(table, year)` (то же на обычном словаре —
для тестов). Ошибка чтения — `MdbReadError` с русским текстом для нотариуса.

Как работает:

1. Страница `/settings/inheritance-cases` показывает путь к базе, его состояние
   (доступен, размер, дата изменения, число строк при проверке, открыта ли база
   в Access) и состояние резервной копии; без источника — предупреждение
   «Данные для экспорта не загружены».
2. `validate_source_path()` проверяет полноту пути, расширение, размер и
   сигнатуру `Standard Jet DB`, затем маршрут читает таблицу `Inheritance`
   (`reader.probe_cases`) и только после этого `remember_source_path()` пишет
   `settings.json`. Так нотариус сразу видит, что путь ведёт к базе дел.
3. `resolve_source()` отдаёт странице `/cases/export` файл: сначала базу по
   сохранённому пути (актуальные данные), а если она недоступна — резервную
   копию. Копия пишется во временный файл и подменяет прежнюю атомарно
   (`os.replace`) — и при копировании с диска (`copy_from_source`), и при
   загрузке через браузер (`save_export`: маршрут сохранён, но кнопки загрузки
   в разделе настроек больше нет — см. ниже).
4. `reader.read_cases()` разбирает таблицу `Inheritance` библиотекой
   `access-parser` (чистый Python, драйвер ODBC не нужен) — подробности
   и правила отбора в §5.8.
5. «Копия отстала» (`copy_stale`) сравнивает размер и время изменения файла,
   сохранённые при копировании; для копии, загруженной через браузер, эти
   сведения неизвестны — ответ `None` («неизвестно», а не «устарела»).
6. Папка по умолчанию (`default_directory`) — настройка окна выбора папки,
   а не источник дел: маршрут `/settings/inheritance-cases/directory/pick`
   открывает окно Windows (`app/core/folder_dialog.py`, §4.8) и пишет
   выбранный путь целиком в `settings.json`. Пока настройки нет, окно
   открывается в папке файла базы (`get_source_path()`).

### 4.8. `app/core/folder_dialog.py` — стандартное окно Windows «Выберите папку»

| Имя | Назначение |
| --- | --- |
| `pick_folder(*, description, start_dir)` | открывает окно; возвращает полный путь, `None` — окно закрыли, `FolderDialogError` — окно не открылось |
| `decode_result(raw)` | читает путь из ответа дочернего процесса (base64 UTF-8), пустой ответ — `None` |
| `FolderDialogError` | исключение с русским текстом причины для строки статуса |
| `TIMEOUT_SECONDS` | 600 — сколько ждём закрытия окна, дольше — ошибка |
| `DESCRIPTION_ENV`, `START_ENV` | переменные окружения дочернего процесса: описание окна и стартовая папка |
| `CREATE_NO_WINDOW` | `0x08000000`: консоль PowerShell не мелькает поверх портала |

Почему так: браузер не отдаёт полный путь выбранной папки (File System Access
API возвращает только дескриптор, поле `type="file"` — имя файла). Портал
запускается на компьютере нотариуса, поэтому окно рисует серверная часть:
`powershell.exe -NoProfile -NonInteractive -STA -EncodedCommand <base64 UTF-16LE>`
с `System.Windows.Forms.FolderBrowserDialog`. Скрипт приходит в base64 —
кириллица в описании окна не зависит от кодовой страницы консоли, — а путь
уходит обратно base64 от UTF-8, поэтому читается одинаково при любой
кодировке. Вызов идёт через `run_in_threadpool`, цикл uvicorn не блокируется;
новых зависимостей нет — PowerShell и .NET Framework есть в Windows.
Ограничение: на не-Windows (или если PowerShell недоступен) окно не
откроется — маршрут вернёт редирект с флагом `?directory_failed=1`,
а раздел покажет предупреждение; при запуске портала службой без рабочего
стола Windows окно тоже не покажется.

## 5. Маршруты

Обозначения доступа: **все** — без авторизации, **авторизован** — любой активный
сотрудник, **admin** — только роль `admin`.

### 5.1. Корень и панель (`app/main.py`)

| Метод | Путь | Доступ | Обработчик | Результат |
| --- | --- | --- | --- | --- |
| GET | `/` | все | `root` | `303` на `/dashboard` |
| GET | `/dashboard` | авторизован | `dashboard` | `dashboard/index.html`; `?denied=1` — пояснение об отказе |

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

### 5.2. Аутентификация (`app/modules/auth/routes.py`)

| Метод | Путь | Доступ | Обработчик | Результат |
| --- | --- | --- | --- | --- |
| GET | `/auth/login` | все | `login_form` | `auth/login.html`; уже вошедшего ведёт на `/dashboard` |
| POST | `/auth/login` | все | `login` | проверка пароля, cookie `portal_token`, `303` на `/dashboard` |
| POST | `/auth/logout` | авторизован | `logout` | удаление cookie, `303` на `/auth/login` |
| GET | `/auth/profile` | авторизован | `profile_page` | `auth/profile.html` |
| POST | `/auth/profile/password` | авторизован | `profile_password_change` | смена своего пароля, `303` на `?updated=1` |
| POST | `/auth/profile/marker-color` | авторизован | `profile_marker_color_change` | смена цвета своей метки, `303` на `?color=1` |

### 5.3. Калькуляторы (`app/modules/calculators/routes.py`)

| Метод | Путь | Доступ | Обработчик | Шаблон / результат |
| --- | --- | --- | --- | --- |
| GET | `/calculators/` | авторизован | `index_page` | `calculators/index.html` |
| GET | `/calculators/raschet-i-sdacha` | авторизован | `raschet_i_sdacha_page` | `calculators/raschet_i_sdacha.html` |
| GET | `/calculators/kuplya-prodazha` | авторизован | `kuplya_prodazha_page` | `calculators/kuplya_prodazha.html` |
| GET | `/calculators/udostoverenie-dkp` | авторизован | `udostoverenie_dkp_page` | `calculators/udostoverenie_dkp.html` |
| GET | `/calculators/udostoverenie-dareniya` | авторизован | `udostoverenie_dareniya_page` | `calculators/udostoverenie_dareniya.html` |
| GET | `/calculators/vydelenie-doley-msk` | авторизован | `vydelenie_doley_msk_page` | `calculators/vydelenie_doley_msk.html` |
| GET | `/calculators/gosposhlina` | авторизован | `gosposhlina_page` | `calculators/gosposhlina.html` |
| POST | `/calculators/gosposhlina` | авторизован | `gosposhlina_calculate` | тот же шаблон с результатом или ошибкой (400) |

### 5.4. База знаний (`app/modules/templates_db/routes.py`)

| Метод | Путь | Доступ | Обработчик | Шаблон / результат |
| --- | --- | --- | --- | --- |
| GET | `/templates-db/` | авторизован | `index_page` | `templates_db/index.html` |
| GET | `/templates-db/search` | авторизован | `search_page` | `templates_db/index.html` с фильтрами `section_id`, `tag`, `q`; флаги `saved`, `deleted` — сообщения после правки из окна |
| GET | `/templates-db/sections/new` | авторизован | `section_new_form` | `templates_db/section_form.html` |
| POST | `/templates-db/sections/new` | авторизован | `section_new` | создание раздела, `303` на `?saved=1` |
| GET | `/templates-db/sections/{section_id}/edit` | авторизован | `section_edit_form` | `templates_db/section_form.html` |
| POST | `/templates-db/sections/{section_id}/edit` | авторизован | `section_edit` | сохранение, `303` на `?saved=1` |
| POST | `/templates-db/sections/{section_id}/delete` | авторизован | `section_delete` | удаление пустого раздела, `303` на `?deleted=1` |
| GET | `/templates-db/blocks/new` | авторизован | `block_new_form` | `templates_db/block_form.html`; нужен хотя бы один раздел |
| POST | `/templates-db/blocks/new` | авторизован | `block_new` | создание заготовки, `303` на `?saved=1` |
| GET | `/templates-db/blocks/{block_id}` | авторизован | `block_view` | `templates_db/block_view.html` |
| GET | `/templates-db/blocks/{block_id}/edit` | авторизован | `block_edit_form` | `templates_db/block_form.html` |
| POST | `/templates-db/blocks/{block_id}/edit` | авторизован | `block_edit` | сохранение, `303` в раздел из `return_to` с `?saved=1` (без `return_to` — `/templates-db/?saved=1`) |
| POST | `/templates-db/blocks/{block_id}/delete` | авторизован | `block_delete` | удаление, `303` в раздел из `return_to` с `?deleted=1`; тело формы читается через `request.form()`, пустое — не ошибка |
| GET | `/templates-db/blocks/more` | авторизован | `blocks_more` | только разметка карточек `templates_db/_cards.html` (для кнопки «Загрузить ещё…»); параметры `section_id`, `tag`, `q`, `offset`; всего найдено — в заголовке `X-Blocks-Total` |

### 5.5. Настройки (`app/modules/settings/routes.py`)

| Метод | Путь | Доступ | Обработчик | Шаблон / результат |
| --- | --- | --- | --- | --- |
| GET | `/settings` | admin | `settings_page` | `settings/index.html` — меню разделов настроек |
| GET | `/settings/users` | admin | `settings_users_page` | `settings/index.html` + `_users_panel.html`; `?edit=<id>` — форма правки |
| POST | `/settings/users` | admin | `settings_users_create` | создание сотрудника, `303` на `?created=1` |
| POST | `/settings/users/{user_id}/update` | admin | `settings_users_update` | смена имени и пароля, `303` на `?updated=1` |
| POST | `/settings/users/{user_id}/delete` | admin | `settings_users_delete` | удаление, кроме себя, `303` на `?deleted=1` |
| GET | `/settings/inheritance-tariff` | admin | `settings_inheritance_tariff_page` | `settings/index.html` + `_inheritance_tariff_panel.html`; `?edit=<id>` — форма правки |
| POST | `/settings/inheritance-tariff` | admin | `settings_inheritance_tariff_create` | добавление строки, `303` на `?created=1` |
| POST | `/settings/inheritance-tariff/{tariff_id}/update` | admin | `settings_inheritance_tariff_update` | правка строки, `303` на `?updated=1` |
| POST | `/settings/inheritance-tariff/{tariff_id}/delete` | admin | `settings_inheritance_tariff_delete` | удаление строки, `303` на `?deleted=1` |
| GET | `/settings/inheritance-cases` | admin | `settings_inheritance_cases_page` | `settings/index.html` + `_inheritance_cases_panel.html`; флаги `?uploaded=`, `?deleted=`, `?source_saved=`, `?source_deleted=`, `?directory_saved=`, `?directory_deleted=`, `?directory_cancelled=`, `?directory_failed=` |
| POST | `/settings/inheritance-cases/source` | admin | `settings_inheritance_cases_source` | проверка пути к базе Access (формат, сигнатура, таблица `Inheritance`), `303` на `?source_saved=1` или `400` с текстом ошибки |
| POST | `/settings/inheritance-cases/source/copy` | admin | `settings_inheritance_cases_copy_source` | копирование базы по сохранённому пути без браузера, `303` на `?uploaded=1` или `400` |
| POST | `/settings/inheritance-cases/source/delete` | admin | `settings_inheritance_cases_forget_source` | «Забыть файл»: путь убирается, копия остаётся, `303` на `?source_deleted=1` |
| POST | `/settings/inheritance-cases/export` | admin | `settings_inheritance_cases_upload` | приём резервной копии `.mdb` (multipart), `303` на `?uploaded=1` или `400` с текстом ошибки (маршрут сохранён, кнопки в разделе нет) |
| POST | `/settings/inheritance-cases/export/delete` | admin | `settings_inheritance_cases_delete` | удаление резервной копии и сведений о ней, `303` на `?deleted=1` (маршрут сохранён, кнопки в разделе нет) |
| POST | `/settings/inheritance-cases/directory/pick` | admin | `settings_inheritance_cases_pick_directory` | окно Windows «Выберите папку» (`core/folder_dialog.py`), полный путь в `settings.json`, `303` на `?directory_saved=1`, при отмене — `?directory_cancelled=1`, при сбое окна — `?directory_failed=1`, при ошибке записи — `400` с текстом |
| POST | `/settings/inheritance-cases/directory/delete` | admin | `settings_inheritance_cases_clear_directory` | «Очистить поле»: папка по умолчанию убирается, путь к базе и копия остаются, `303` на `?directory_deleted=1` |
| GET | `/settings/card-templates` | admin | `settings_card_templates_page` | `settings/index.html` + `_card_templates_panel.html`; список из `card_templates`, `?edit=<id>` — окно «Редактирование шаблона» открыто и заполнено (устаревший `id` — `404` и сообщение), `?created=1`/`?updated=1`/`?deleted=1` — баннеры |
| POST | `/settings/card-templates` | admin | `settings_card_templates_create` | сохранение шаблона из окна «Добавить шаблон», `303` на `?created=1`; ошибка проверки — `400` с открытым окном и введёнными значениями |
| POST | `/settings/card-templates/{template_id}/update` | admin | `settings_card_templates_update` | сохранение правки из окна «Редактирование шаблона», `303` на `?updated=1`; ошибка проверки — `400` с открытым окном и введёнными значениями |
| POST | `/settings/card-templates/{template_id}/delete` | admin | `settings_card_templates_delete` | удаление шаблона (подтверждение спрашивает `#template-confirm`), `303` на `?deleted=1` |
| GET | `/settings/rosreestr-mail` | admin | `settings_rosreestr_mail_page` | `_rosreestr_mail_panel.html`: список ящиков, действующий ящик, форма; `?edit=<id>` — форма правки заполнена, `?created=1`/`?updated=1`/`?deleted=1`/`?activated=1`/`?seeded=1` — баннеры, `?error=` — предупреждение |
| POST | `/settings/rosreestr-mail` | admin | `settings_rosreestr_mail_create` | добавление ящика (сервер, порт, логин, пароль, папка, две галки), `303` на `?created=1`; ошибка проверки или пустой пароль — `400` с формой |
| POST | `/settings/rosreestr-mail/{account_id}/update` | admin | `settings_rosreestr_mail_update` | правка ящика; пустой пароль не меняет сохранённый, `303` на `?updated=1`, неизвестный ящик — `404` |
| POST | `/settings/rosreestr-mail/{account_id}/delete` | admin | `settings_rosreestr_mail_delete` | удаление ящика, `303` на `?deleted=1` |
| POST | `/settings/rosreestr-mail/{account_id}/active` | admin | `settings_rosreestr_mail_activate` | сделать ящик основным, `303` на `?activated=1` |
| POST | `/settings/rosreestr-mail/from-env` | admin | `settings_rosreestr_mail_from_env` | перенос ящика из `mail.env` в `mail.json`, `303` на `?seeded=1`; пустой `mail.env` — `400` с подсказкой |
| GET | `/settings/google-calendar` | admin | `settings_google_calendar_page` | `_google_calendar_panel.html`; флаги `?uploaded=`, `?deleted=`, `?disconnected=` |
| POST | `/settings/google-calendar/credentials` | admin | `settings_google_calendar_upload_credentials` | приём файла ключа (multipart), `303` на `?uploaded=1` или `400` с текстом ошибки |
| POST | `/settings/google-calendar/credentials/delete` | admin | `settings_google_calendar_delete_credentials` | удаление ключа вместе с токеном, `303` на `?deleted=1` |
| POST | `/settings/google-calendar/connect` | admin | `settings_google_calendar_connect` | вход в Google на loopback-адресе; с другого хоста — `400` с подсказкой |
| GET | `/settings/google-calendar/connect/status` | admin | `settings_google_calendar_connect_status` | `JSONResponse` — состояние фонового входа |
| POST | `/settings/google-calendar/disconnect` | admin | `settings_google_calendar_disconnect` | забыть токен, ключ остаётся, `303` на `?disconnected=1` |
| POST | `/settings/google-calendar/test-event` | admin | `settings_google_calendar_test_event` | создание тестового события; при ошибке `400` с текстом |

Раздел «Резервное копирование» в этом роутере не объявлен: у него свой роутер в
`app/modules/backup/routes.py`, адреса `/settings/backup*` — см. §5.7.

### 5.6. Задачи (`app/modules/tasks/routes.py`)

| Метод | Путь | Доступ | Обработчик | Шаблон / результат |
| --- | --- | --- | --- | --- |
| GET | `/tasks/` | авторизован | `index_page` | `tasks/index.html` — доска, фильтры `?assignee=` (карточки сотрудника и без исполнителя; без параметра — текущий сотрудник), `?q=`; сообщения после действий — `?saved=`, `?deleted=`, `?gcal=`, `?edited=`, `?moved=queue`; `?all=1` снимает ограничение `BOARD_COLUMN_LIMIT` карточек на столбец (ссылка «Показать все») |
| GET | `/tasks/state` | авторизован | `task_state` | JSON `BoardState` (схема наследует `core.sync.SectionState`): `version` — отпечаток доски (`service.board_version`) для `js/sync.js`, `menu_unassigned`/`menu_mine`/`menu_due_soon` — числа метки «Задачи» (уже посчитаны middleware, см. §5.1), `assignee_counts` — числа окна «Задачи по сотрудникам» (только admin); `Cache-Control: no-store` |
| GET | `/tasks/board` | авторизован | `task_board` | фрагмент `tasks/_board.html` — четыре столбца без `base.html`, заголовок `X-Section-Version`; фильтры `?assignee=` (пусто — «Все сотрудники», текущий сотрудник не подставляется) и `?q=`; `?all=1` — без ограничения карточек на столбец (тот же флаг, что у страницы); соседние непереданные параметры игнорирует |
| GET | `/tasks/trash` | авторизован | `trash_page` | `tasks/trash.html` — корзина, флаги `?restored=`, `?purged=` |
| GET | `/tasks/create` | авторизован | `task_create_form` | `tasks/form.html` — новая карточка (`?card_type=` — id шаблона из настроек, неизвестное значение заменяется первым шаблоном по алфавиту) |
| POST | `/tasks/create` | авторизован | `task_create` | создание в конец «На очереди», `303` на `?saved=1`; `card_type` — id шаблона, в чек-листе остаются только пункты этого шаблона (`_keep_checklist`); шаблонов в настройках нет — `400` с предупреждением «Добавьте хотя бы один шаблон» и без создания карточки; с отметкой Google — `&gcal=created`/`no_date`/`failed` |
| GET | `/tasks/update/{task_id}` | авторизован | `task_edit_form` | `tasks/form.html` с текущими значениями; `?assignee=&q=` — фильтры доски, уходят в адрес формы; нет карточки — доска `404` |
| POST | `/tasks/update/{task_id}` | авторизован | `task_update` | сохранение полей; «Не выбран» в поле «Выполняет» возвращает карточку в «На очереди» (`update_task` → `move_task`, место — по сроку), в остальных случаях столбец не меняется; с отметкой `GoogCal` создаёт событие Google Календаря по правилам `task_create` (`&gcal=created`/`no_date`/`failed`, `&edited=1`); `303` на `/tasks/?assignee=…&q=…&saved=1` (`&moved=queue` при переносе) — фильтры доски из адреса сохраняются |
| POST | `/tasks/delete/{task_id}` | авторизован | `task_delete` | в корзину (`deleted_at`), `303` на `?deleted=1` |
| POST | `/tasks/restore/{task_id}` | авторизован | `task_restore` | из корзины в конец столбца, `303` на `/tasks/trash?restored=1` |
| POST | `/tasks/purge/{task_id}` | авторизован | `task_purge` | окончательное удаление только из корзины (иначе `400`), `303` на `/tasks/trash?purged=1` |
| GET | `/tasks/contacts` | авторизован | `contacts_page` | `tasks/contacts.html` — справочник контактов (имя, телефон, почта): список и панель формы; `?edit=<id>` открывает правку строки (нет строки — `404`), флаги `?created=`, `?updated=`, `?deleted=` — сообщения |
| POST | `/tasks/contacts` | авторизован | `contact_create` | поля `name`, `phone`, `email` (`ContactInput`); `303` на `?created=1`, ошибка проверки — тот же шаблон с `400` и русским текстом |
| POST | `/tasks/contacts/{contact_id}/update` | авторизован | `contact_update` | правка строки, `303` на `?updated=1`; ошибка — `400` в режиме правки, нет строки — `404` |
| POST | `/tasks/contacts/{contact_id}/delete` | авторизован | `contact_delete` | окончательное удаление (корзины у справочника нет), `303` на `?deleted=1`; нет строки — `404` |
| POST | `/tasks/move/{task_id}` | авторизован | `task_move` | JSON `{status, position}` → `TaskMoveResult` (`ok`, `assignee_id`, `assignee_name`, `assignee_color`, `progress`, `menu_unassigned`, `menu_mine`, `menu_due_soon`, `assignee_counts`, `version`); `version` — отпечаток доски после переноса, клиент записывает его в `data-board-version` и не перезапрашивает столбцы на ближайшем опросе; при смене столбца целевой столбец выстраивается по сроку по возрастанию; перенос из «На очереди» подставляет авторизованного сотрудника, только если исполнитель не указан; `menu_*` — актуальные числа метки «Задачи» для этого сотрудника (`menu_due_soon` — значок срока), `assignee_counts` — числа окна «Задачи по сотрудникам»; нет карточки — `404` |

Справочник «Контакты» — отдельная страница раздела (`tasks/contacts.html`),
повторяющая раздел «Пользователи» в настройках: список в таблице и панель формы
под ним. Кнопка открывает её из шапки доски; рядом стоит «Корзина». Обе кнопки —
значки (`btn--icon`): слова «Контакты» и «Корзина» остались только в `title`
и `aria-label`, поэтому смысл кнопок не теряется. «Корзина» — ещё и приёмник
перетаскивания (`data-trash-drop`): брошенная на неё карточка уходит в корзину
без подтверждения (см. ниже). Правка
сервиса — `list_contacts`, `get_contact`, `create_contact`, `update_contact`,
`delete_contact`; поля проверяет `ContactInput` (имя обязательно, телефон —
цифры и знаки `+ ( ) -`, почта — форма «что-то@что-то.домен», без внешних
зависимостей). Пустые телефон и почта ложатся в БД как `NULL`, а в таблице
показываются прочерком. Отдельной роли у раздела нет: справочник доступен всем
сотрудникам, как и доска. Удаление окончательное (корзины нет), подтверждение
спрашивает окно `js/tasks.js` по `data-confirm`.

Из окна «Новая карточка» справочник открывается второй раз — как подбор
контакта: справа от поля «Контакт» стоит кнопка-значок `btn--ghost btn--icon`
с `data-modal-open="contacts-picker"` и `data-contacts-target="{{ field_id }}contact"`
(та же кнопка есть и в окне «Редактирование карточки», там целевое поле —
`edit-contact`), а в конце блока `content` лежит `<dialog id="contacts-picker"
class="modal modal--contacts">` со списком справочника. Контакты в нём идут
друг за другом, как теги в карточках «Базы знаний» (мелкая кнопка с именем
без рамки и подчёркивания, `flex-wrap` переносит по ширине окна); телефон
в списке не показывается — он лежит в `data-contact-phone` и попадает
в поле вместе с именем. Щелчок по имени
закрывает окно, пишет в поле
«Контакт» `«имя, телефон»` (только имя, если телефона нет), возвращает фокус
в поле и оставляет открытым то окно, из которого справочник открыли, — всё
делает `js/tasks.js`, целевое поле он берёт из `data-contacts-target` открывшей
кнопки (поэтому одно окно обслуживает и окно правки). Список приходит в контекст доски
(`_render_board` → `list_contacts`), то есть показывает справочник на момент
загрузки страницы; кнопки и окна нет только на `/tasks/create` — там партиал
рендерится без флага `contacts_picker`.

Доска и корзина собираются сервисом (`list_board`, `group_by_status`,
`list_trash`, `count_trash`), список сотрудников для фильтра и поля
«Выполняет» отдаёт `auth.service.list_users`. `list_board` возвращает
`BoardPage`: показанные карточки и полное число карточек по столбцам
(`totals`). В столбец отдаётся не больше `BOARD_COLUMN_LIMIT` (100) карточек —
при большем числе под столбцом стоит подсказка «Показаны первые N из M»
и ссылка `?all=1`; фрагмент синхронизации запрашивается с тем же флагом
(`data-board-all`), иначе после обновления столбец снова урезался бы.
Справочники — сотрудники, контакты, шаблоны карточек — сервисы держат
в памяти процесса 5 секунд (`*_CACHE_TTL`), любая запись копию сбрасывает:
страница `/tasks/` читает базу пять раз вместо девяти. Позиция карточки
в столбце — середина между соседями (`POSITION_STEP = 1024`), поэтому перенос
пишет одну строку, а не перенумеровывает столбец; столбец нумеруется заново
только когда промежуток исчерпан. Число закреплённых за каждым
сотрудником карточек считает `count_tasks_by_assignee` (`{id: число}`,
только неудалённые, все столбцы) — его получает окно «Задачи по сотрудникам».
Модели auth модуль не
импортирует. Чек-лист приходит повторяющимся полем `checklist`
(`{пункт: True}`), пункты чужого шаблона отбрасывает `_keep_checklist`
(`routes.py`) по набору выбранного шаблона из настроек.

Метка пункта «Задачи» в левом меню — `count_menu_badge` (`service.py`,
рядом с `count_trash`): первое число — неудалённые карточки без исполнителя
(любой столбец), второе — карточки этого сотрудника в столбцах «На очереди»
и «В работе» (`MENU_BADGE_STATUSES`), формат `X | Y`. Карточки без
исполнителя во второе число не входят, хотя доска показывает их в фильтре
любого сотрудника: метка отражает личную загрузку. Третье число — карточки
сотрудника со сроком на исходе или просроченным в столбцах «На очереди»,
«В работе» и «Проверке» (`MENU_BADGE_DUE_STATUSES`): по нему `base.html`
показывает у правого края пункта значок `icon_due_alert` — тот же флаг,
что `due_soon` у карточки доски, но посчитанный в SQL по границе
`_due_soon_limit()`. «Готово» в третье число не входит: работа закрыта.
Все три числа берутся одним запросом через `count(case …)` — `FILTER` не нужен,
`count(case …)` считает все три счётчика одним проходом. Числа считает middleware
на каждый `GET`
(см. §5.1). Метка серверная, но не отстаёт от доски: после сохранения
карточки она перерисовывается сразу (там `303`), а после перетаскивания —
из ответа `POST /tasks/move/{id}` (`menu_unassigned`, `menu_mine`,
`menu_due_soon`; `task_move` пересчитывает их через `count_menu_badge`
после коммита) — `js/tasks.js` переписывает текст `span[data-menu-badge]`
и его `title`, а значок `span[data-menu-badge-due]` показывает или прячет
снятием атрибута `hidden`.

Синхронизация экранов сотрудников: доска обновляется сама, без кнопки
«Обновить» (механизм — §8.7). `js/sync.js` спрашивает `GET /tasks/state`
каждые 5 секунд, сравнивает `version` с той, что показывает страница
(`data-board-version` на `div.board`), и при расхождении забирает `GET
/tasks/board` с теми же фильтрами (`data-board-assignee`, `data-board-query`)
и подменяет столбцы. Версия (`service.board_version`) — `revision()` из
`core/sync.py` по числу карточек (включая корзину), `MAX(id)`, последнему
`updated_at` и списку сотрудников (имя, цвет метки); она считается до выборки
карточек и на странице, и во фрагменте, поэтому клиент сравнивает их напрямую.
Числа метки и окна по сотрудникам обновляются на каждом опросе — они зависят
и от карточек вне текущего фильтра.

Порядок карточек в столбцах задаёт срок, а не ручная перестановка: `list_board`
сортирует их прямо в запросе — `Task.due_date.is_(None)`, `Task.due_date`,
`Task.position`, `Task.id`: по возрастанию срока, карточки без срока в конце,
при одинаковых сроках действует ручной `position`. `move_task` выстраивает
целевой столбец тем же порядком через `_due_sort_key` —
`(due_date is None, due_date or date.min)` — и только при смене столбца
(`column_changed`): перестановка внутри столбца ручной порядок сохраняет.
`js/tasks.js` после успешного переноса переставляет карточки в DOM сам
(`sortColumn` по `data-task-due`), чтобы до перезагрузки доска не показывала
порядок, отличный от серверного.

Типы задач и их чек-листы задаются в «Настройках» → «Шаблоны карточек для
раздела «Задачи»» (таблица `card_templates`, §4.4). Формы «Задач» читают их
в помощнике `routes._card_type_options(db)`
(`settings.service.list_card_templates()`): он возвращает `(подписи, наборы
пунктов, тип по умолчанию)`, где ключ — `str(template.id)`, подпись —
название шаблона, порядок — алфавитный (тот же, что в списке настроек),
поэтому поле «Тип задачи» на доске и на страницах `/tasks/create`
и `/tasks/update/{id}` совпадает с настройками. `Task.card_type`
(`String(20)`) хранит id шаблона строкой; внешнего ключа нет — удаление
шаблона не ломает созданные по нему карточки. Тип по умолчанию — первый
шаблон по алфавиту: с него открываются окно «Новая карточка» и
`/tasks/create`. Неизвестное значение `card_type` (карточка старше списка
шаблонов, например `sale_minor`) при сохранении заменяется типом
по умолчанию, а в чек-листе остаются только пункты выбранного шаблона
(`routes._keep_checklist`) — пункты, удалённые из шаблона, при следующем
сохранении карточки теряются. Если шаблонов в настройках нет, поле «Тип
задачи» не выводится: вместо списка предупреждение «Добавьте хотя бы один
шаблон», кнопка сохранения заблокирована, а `task_create` отвечает `400`;
правка существующей карточки в этом случае тип и чек-лист не перезаписывает
(их нечем заменить). Опции списка и первичный набор чекбоксов выводит
шаблон, дальше чекбоксы перерисовывает `js/tasks.js` по словарю
`data-task-checklists`; в JavaScript перечня пунктов нет.

Встроенные типы прежних версий остались в `app/modules/tasks/schemas.py`
только для старых карточек: `CARD_TYPE_LABELS` — подписи для
`card_type_label` («Договор дарения» `gift`, «Договор купли-продажи
с несовершеннолетним» `sale_minor`, «Договор купли-продажи (иное)»
`sale_other`, «Наследство» `inheritance`, «Доверенность»
`power_of_attorney`, «Согласие супруга» `spouse_consent`, «Иное» `other`),
`CARD_TYPE_CHECKLISTS` — наборы пунктов, по которым валидатор
`keep_type_checklist` фильтрует чек-лист такой карточки (для id шаблона
валидатор пункты не трогает — набор лежит в БД). `TaskCardType` — `str`:
значение проверяется по шаблонам базы, а не по списку в коде.

Фильтр «Исполнитель» (`?assignee=<id>`) в `list_board` отбирает карточки
выбранного сотрудника вместе с карточками без исполнителя
(`assignee_id IS NULL`): «ничьи» карточки видны в списке любого сотрудника.
Пункт «Все сотрудники» (пустой `?assignee=`) показывает всю доску. Кнопка
**«Обновить»** отправляет GET-форму; `js/tasks.js` делает то же самое сам —
при смене исполнителя сразу, при поиске по Enter и выходе из поля.

При входе в раздел `index_page` подставляет в фильтр авторизованного
сотрудника: адрес `/tasks/` без параметров (пункт меню, «Отмена» в форме,
«Назад к доске» из корзины) показывает карточки текущего сотрудника и
«ничьи». Отличить вход в раздел от осознанного выбора помогает пустой
параметр: `?assignee=` — это «Все сотрудники». Кнопка **«Сброс»** ведёт на
`/tasks/`: поле «Поиск» очищается, а в «Исполнителе» снова текущий
сотрудник; чтобы посмотреть всю доску, в списке выбирают «Все сотрудники»
(или открывают `/tasks/?assignee=`). Переходы после действий (`?saved=`,
`?deleted=`, `?gcal=`, `?edited=`) и поиск `?q=` подстановку не делают —
на доске
остаётся то, что записано в адресе, и только что созданная карточка
с другим исполнителем не пропадает из вида.

Поля карточки вынесены в две общие части: `tasks/_form_fields_main.html`
(тип, заголовок, контакт, срок, «Выполняет») и `tasks/_form_fields_extra.html`
(описание, чек-лист). Их подключают и `tasks/form.html` (одной колонкой),
и оба модальных окна доски — поэтому набор и порядок полей задан один раз.
Партиалы принимают необязательную переменную `field_prefix`: окно правки
передаёт `edit-`, чтобы `id` полей не совпадали с окном создания (у чек-листа
своего `id` нет — `js/tasks.js` находит контейнер внутри формы). Ещё один флаг —
`contacts_picker`: с ним поле «Контакт» получает класс `field--contact` (поле
уже, справа кнопка-значок подбора контакта) и `data-contacts-target`; его
передают оба окна доски (у окна правки целевое поле — `edit-contact`),
а страница `/tasks/create` — нет, и разметка поля там прежняя. Третий флаг —
`gcal_enabled`: окно правки передаёт `true`, поэтому блок «Добавить
в Google календарь» есть в его разметке всегда, а видимость по сроку
включает `js/tasks.js` (см. ниже).

В окнах поля разложены по двум колонкам (`.modal--task`): в левой части —
основные поля и кнопки, в правой — описание и чек-лист. Окно создания
(`#task-modal`) отправляет форму на `/tasks/create`, кнопки — «Добавить
карточку» и «Отмена». Окно правки (`#task-edit-modal`) отправляет её
на `/tasks/update/{id}`, кнопки — «Сохранить изменения», «Отмена»,
«Удалить карточку» (`btn--danger`). Окно правки на доске одно на все
карточки и открывается щелчком по самой карточке: `<article>` несёт
`data-task-edit`, `data-task-form` (адрес сохранения — с фильтрами доски
`?assignee=…&q=…`), `data-task-delete-url`
и `data-task` (JSON с заголовком, типом, контактом, сроком, исполнителем,
описанием и чек-листом), а также `role="button"`, `tabindex="0"`
и `aria-haspopup="dialog"` — карточка открывается и с клавиатуры (Enter или
пробел). Кнопок «Редактировать» и «Удалить» на карточке нет: удаление идёт
из окна правки или со страницы `/tasks/update/{id}` (там кнопка «Удалить
карточку» с `formaction="/tasks/delete/{id}"` и `formnovalidate`).
`js/tasks.js` переносит JSON в поля и открывает окно. Щелчок сразу после
перетаскивания окно не открывает (`dragEndedAt` и `CLICK_AFTER_DRAG = 250 мс`),
поэтому отпускание мыши после переноса щелчком не считается.

Кнопка «Корзина» в шапке раздела — приёмник перетаскивания (`data-trash-drop`
на `<a title="…">`): брошенная на неё карточка уходит в корзину **без окна
подтверждения**, вернуть её можно со страницы `/tasks/trash`. Свои обработчики
у кнопки потому, что она стоит вне `div[data-board]` и события доски до неё
не всплывают: `dragenter`/`dragover` вызывают `preventDefault()` (иначе браузер
не считает ссылку допустимой целью и `drop` не приходит) и включают подсветку
`is-over` (`outline` золотого цвета, правило `.panel--tasks .btn.is-over`
в `styles.css`), `dragleave` гасит её при выходе за пределы кнопки, `drop`
отменяет переход по ссылке (`preventDefault`) и вызывает `archiveCard(card)`.
`archiveCard` — тот же `POST` на `data-task-delete-url` карточки, что и форма
удаления, через `fetch` с `AbortController` (`MOVE_TIMEOUT`, как у переноса):
успех — конечный адрес ответа с `deleted=1` (сервер отвечает `303`, `fetch`
идёт по нему сам), тогда карточка снимается из DOM, `refreshBoard()`
пересчитывает числа столбцов, а `syncHandle.poll()` (результат
`portalSync.watch`) сразу переписывает метку «Задачи» и окно «Задачи
по сотрудникам», не дожидаясь пятисекундного тика. Любой другой исход
(ошибка сети, `404`, истёкшая сессия) перезагружает доску — состояние
угадывать не нужно. Щелчок по кнопке сразу после броска отменяется тем же
`dragEndedAt`/`CLICK_AFTER_DRAG`, поэтому страница корзины не открывается.
Перетаскивание на «Корзину» нарочно не спрашивает подтверждения: удаление
обратимо, а подтверждение осталось у кнопки «Удалить карточку».
«Удалить карточку» спрашивает подтверждение в том же окне, что и формы
с `data-confirm`, и отправляет форму на адрес удаления (`303` на `?deleted=1`);
обработчик `submit` берёт подтверждение и адрес у нажатой кнопки
(`event.submitter`, `data-confirm` и `formaction`), поэтому одна и та же
кнопка работает и на странице правки, и в окне. Кнопку «Удалить» в окне
подтверждения скрипт создаёт с классами `btn btn--ghost btn--danger` — как
«Удалить карточку»: все подтверждения уводят карточку в корзину; так же
оформлено своё окно `templates_db.js` (см. §5.10). Без JS щелчок окно
не открывает — в карточке лежит `<noscript>` с обычной ссылкой
на `/tasks/update/{id}` с теми же фильтрами (при включённом JS браузер этот
блок не создаёт). Строку `assignee=…&q=…` собирает `_board_filters`:
пустой `assignee=` — «Все сотрудники», поэтому после сохранения карточки
фильтры доски не сбрасываются. Контекст доски дополняют `board_filters`
(адрес правки), `card_types`/`checklists`/`default_card_type` (список
«Тип задачи» и наборы пунктов из шаблонов настроек, тип по умолчанию —
первый шаблон по алфавиту, см. выше) и `deleted_at` в `TaskListItem` (дата
удаления в корзине). Для предзаполнения окна правки `TaskListItem` несёт ещё
`description` и `checklist` (словарь `{пункт: True}` по всему набору типа).

Поле «Срок» — строка `.field--due`: слева стоит само поле, справа — блок
«Добавить в Google календарь» (надпись в стиле подписи поля, под ней чекбокс
`GoogCal` и поле времени `GoogCalTime` без отдельных подписей); блок виден,
только если Google Календарь подключён. Шаблоны передают `gcal_enabled`
(окно правки доски — `true`, остальные оставляют значение по умолчанию
`not task`), поэтому на странице правки `/tasks/update/{id}` блока нет,
а в окне правки доски его прячет `js/tasks.js`: `toggleEditGcal()` убирает
`.gcal` из разметки у карточки со сроком и возвращает последним потомком
`.field--due` (с пустой отметкой и временем `09:00`) у карточки без срока.
Атрибут `hidden` для этого не годится: `.gcal` в `styles.css` задаёт
`display: grid`, и авторское правило перебивает пользовательское. Ширину
поля «Срок» и кнопки «Добавить карточку» задаёт одна переменная
`--task-action-width` (165px): у кнопки это
`min-width`, у поля — `width`, поэтому в модалке и на `/tasks/create` они
совпадают (на странице правки кнопка «Сохранить изменения» длиннее
и остаётся по содержимому). Флаг `google_calendar_connected` в контексте
доски и формы — это `google_calendar.is_connected()`: проверка наличия
`config/google_calendar/token.json` без обращения к сети. Поля `GoogCal`
(чекбокс) и `GoogCalTime` (время) читают `task_create` и `task_update` —
через `Form(alias=...)`, потому что регистр имён в разметке:
`GoogCal`/`GoogCalTime`. В `TaskCreate`/`TaskUpdate` их нет, поэтому в данные
карточки они не попадают. Если отметка стоит, после сохранения карточки
создаётся событие: заголовок — «Заголовок карточки», дата — «Срок», время —
`GoogCalTime`. Окно правки обрабатывает отметку теми же правилами: блок
у него есть только у карточки без срока (после правки срок уже заполнен),
а если карточку сохранили с пустым сроком, событие пропускается с флагом
`no_date`. Событие создаётся в пуле потоков (`run_in_threadpool`, как
в настройках), поэтому отказ Google карточку не отменяет, а доска показывает
итог по флагу `gcal`: `created` — событие создано, `no_date` — у карточки
не заполнен срок, `failed` — Google или подключение вернули ошибку
(подробности в журнале). Флаг `edited=1` в адресе возврата отличает правку
от создания: с ним доска начинает сообщение словами «Изменения сохранены»
вместо «Карточка добавлена».

На карточке доски и в корзине показываются только заголовок и одна строка
с исполнителем: на доске — «Исполнитель | Срок: …», в корзине —
«Исполнитель | Удалена: …» (`.card__row`, разделитель `.card__bar`).
Контакт в карточке не выводится, хотя остаётся полем карточки в форме правки
и в окнах доски. Тип задачи и её номер из вывода убраны. Вместо них левая
грань карточки несёт метку исполнителя — полосу 3px со скруглением справа
(тот же приём, что у активного пункта меню). Цвет полосы — `marker_color`
сотрудника: сервис кладёт его в `TaskListItem.assignee_color`, шаблон
выводит inline-SVG `.card__marker` с `<rect fill="…">` (inline-стили
в шаблонах запрещены — так же выводится метка в `_users_panel.html`).
У карточки без исполнителя полосы нет.

Срок в карточке выделяется, когда до него меньше двух рабочих дней (пн–пт) или
он уже прошёл: сервис считает флаг `due_soon` (`TaskListItem.due_soon`),
шаблон добавляет класс `card__due--soon` — жирный текст цветом `--warning`
и значок `icon_due_alert` (подсказка «Срок истекает» / «Срок просрочен»).
Значок — макрос `_macros.html`: SVG с классом `.card__due-alert`
(`color: var(--warning)`, `flex: none`), размер 14 в карточке доски и 20
у метки «Задачи» в меню. Тот же макрос вызван в `base.html`, поэтому
предупреждение о сроке выглядит одинаково на доске и в меню.
Порог — `DUE_SOON_WORKDAYS = 2` в `service.py`; остаток считает
`working_days_left` по календарным неделям, пропуская субботу и воскресенье,
поэтому порог измеряется в рабочих днях, а не в календарных. Исключение — столбец
**«Готово»**: там работа закрыта, поэтому подсветка снята только стилями,
без изменения разметки и флага. Правила scoped по
`.board__column[data-status="done"]`: `.card__due--soon` получает
`font-weight: inherit` и `color: inherit`, а `.card__due-alert` —
`display: none`. Срок карточки лежит в `data-task-due` (ГГГГ-ММ-ДД или пусто)
у самой карточки (`<article role="button">`): по нему `js/tasks.js` сортирует
столбец после переноса.

Если карточку перетащили из «На очереди» в другой столбец и исполнитель
ещё не указан, им становится авторизованный сотрудник: `move_task` принимает
`actor_id` (кто перетаскивает) и при `old_status == DEFAULT_STATUS` и пустом
`assignee_id` записывает его. Уже выбранного исполнителя перенос не меняет —
ни при выходе из «На очереди», ни при перестановках между остальными
столбцами. Ответ `POST /tasks/move/{id}` — `TaskMoveResult`
с `assignee_id`/`assignee_name`/`assignee_color`, по нему `js/tasks.js`
обновляет имя в строке «Исполнитель | Срок» (`data-task-assignee`) и левую
цветную метку без перезагрузки доски. В том же ответе приходят `menu_unassigned`,
`menu_mine` и `menu_due_soon` — числа метки «Задачи» в левом меню после
переноса: скрипт переписывает `span[data-menu-badge]` (текст `X | Y`
и расшифровку в `title`) и показывает или прячет значок срока
(`span[data-menu-badge-due]`), поэтому метка не отстаёт от доски
до перезагрузки.

Обратное правило действует в правке карточки: «Не выбран» в поле «Выполняет»
возвращает карточку в «На очереди» — `update_task` после записи полей видит
`assignee_id is None` и вызывает `move_task` со `DEFAULT_STATUS`, поэтому
место в столбце снова определяет срок (`_due_sort_key`), а не форма. Позиция,
пришедшая вместе со столбцом, в этом случае отбрасывается. Правило работает
только при сохранении: карточка без исполнителя в «На очереди» остаётся на
своей позиции, а сохранение с исполнителем столбец не меняет (в том числе
в «Проверке» и «Готово»). Доска сообщает о переносе подсказкой `status_done`:
`task_update` запоминает прежний столбец и добавляет в адрес возврата
`&moved=queue` (`_render_board` и `index_page` принимают параметр `moved`).

Корзина живёт на отдельной странице `/tasks/trash` (`tasks/trash.html`):
ссылка «Корзина» стоит в шапке доски рядом со «Сбросом», внутри — возврат
(`/tasks/restore/{task_id}`) и окончательное удаление
(`/tasks/purge/{task_id}`). Раньше корзина была секцией на самой доске;
отдельная страница разгрузила шапку и убрала дублирование разметки карточек.

Справа от «Корзины» у роли «Нотариус» (`user.role == "admin"`) стоит кнопка
с шестерёнкой (`.btn--icon`, `icon_settings`) — она открывает окно «Задачи
по сотрудникам» (`#assignees-modal`, `.modal--assignees`). В окне список всех
сотрудников из `list_users`: цветная метка (`marker_color`), имя (у текущего
нотариуса — «(это вы)») и число закреплённых карточек. Числа считает
`service.count_tasks_by_assignee` при рендере доски — только неудалённые
карточки с исполнителем по всем столбцам; сотруднику без карточек выводится 0
(`assignee_counts.get`). Для роли «Сотрудник» кнопки и окна в разметке нет,
и лишний запрос не выполняется (`_render_board` заполняет `assignee_counts`
только для нотариуса). Окно открывается тем же обработчиком `data-modal-open`
в `js/tasks.js`, что и окна карточки; закрывают «Закрыть» (`data-modal-close`),
Escape и клик по подложке.

Столбцы доски прокручиваются независимо. `.board` ограничен высотой рабочей
области, у `.board__column` — `max-height: 100%` и `overflow: hidden`;
заголовок `.board__head` выведен из прокручиваемой части, а прокручивается
только `.board__cards` (`overflow-y: auto`, `overscroll-behavior: contain`).
Поэтому шапка столбца остаётся на месте, а прокрутка колесом внутри колонки
не уводит всю страницу.

Доска работает и без JS: «Новая карточка» ведёт на `/tasks/create`,
а карточки открываются на правку по ссылке из `<noscript>` (с включённым JS
этот блок не создаётся, и карточка работает как кнопка). `app/static/js/tasks.js`
добавляет перетаскивание между столбцами (HTML5 DnD → `POST /tasks/move/{id}`
с `{status, position}` → `TaskMoveResult`; ответ сразу обновляет имя
исполнителя в карточке, цветную метку и счётчик «Задачи» в левом меню, при
ошибке — перезагрузка доски) и на кнопку «Корзина» (тот же `POST` на
`data-task-delete-url`, без подтверждения — см. выше),
модальное окно создания, окно правки по щелчку на карточке (и по Enter/пробелу)
с предзаполнением из `data-task`, удаление карточки из окна правки через окно
подтверждения, перерисовку чек-листа при смене типа и своё окно подтверждения
для форм с `data-confirm`.
Наборы пунктов чек-листа скрипт берёт
из атрибута `data-task-checklists` контейнера `[data-task-checklist]`
(`checklists|tojson|forceescape`) — второй копии списка в JavaScript нет.

### 5.7. Резервное копирование (`app/modules/backup/routes.py`)

`APIRouter(tags=["backup"])`, подключается в `main.py` без префикса: пути
прописаны целиком. Доступ — только `admin`.

| Метод | Путь | Обработчик | Шаблон / результат |
| --- | --- | --- | --- |
| GET | `/settings/backup` | `settings_backup_page` | `settings/index.html` + `_backup_panel.html`; флаги `?created=`, `?restored=`, `?saved=`, `?warn=`, `?opened=`, `?open_failed=`, `?error=` |
| GET | `/settings/backup/files` | `settings_backup_files` | `JSONResponse`: `files[]` с `name`, `size`, `size_label`, `created` |
| GET | `/settings/backup/download/{name}` | `settings_backup_download` | файл копии как вложение (`Content-Disposition: attachment`); плохое имя — `400` |
| POST | `/settings/backup/create` | `settings_backup_create` | `build_backup` + `save_to_disk`, `303` на `?created=<имя>`; чекбоксы `include_plain_passwords`, `include_google_credentials` |
| POST | `/settings/backup/open-folder` | `settings_backup_open_folder` | открывает `BACKUP_DIR` в проводнике компьютера портала (`os.startfile`), `303` на `?opened=1`; не Windows или сбой — `303` на `?open_failed=1` |
| POST | `/settings/backup/restore` | `settings_backup_restore` | поле `file` (multipart) или `name` (файл из папки), режим `mode=replace`: автобэкап → проверка → замена, `303` на `?restored=<имя>&saved=<автобэкап>` (+`&warn=<n>`); ошибка — `400` с текстом, БД не меняется |

### 5.8. Наследственные дела (`app/web/routes.py`)

Раздел реестра дел живёт в общем файле маршрутов (не отдельный модуль),
доступ — любой вошедший сотрудник (`CurrentUser`), контекст собирает общий
`render()` с `active_menu=MENU_PROBATE_CASES`. Адреса заданы константами:
`EXPORT_URL = "/cases/export"` и `SETTINGS_EXPORT_URL = "/settings/inheritance-cases"`
(вторая — ссылка на раздел настроек из страницы экспорта).

| Метод | Путь | Обработчик | Результат |
| --- | --- | --- | --- |
| GET | `/cases/` | `cases_list` | `cases/list.html`: фильтры (`deceased`, `number`, `opened_year`, `closed_year`, `status`, `hide_transferred`), сортировка по столбцам (`sort`, `order`), пагинация (`page`; блок «Назад — Стр. N из M — Вперёд» стоит в строке кнопок над таблицей, у правого края — над столбцом «Открыто»); годы принимаются строкой и проходят `_filter_year` |
| GET | `/cases/new` | `cases_new` | форма создания (`cases/form.html`) |
| POST | `/cases/` | `cases_create` | `303` на карточку дела; ошибка проверки — `400` с введёнными значениями |
| GET | `/cases/export` | `cases_export_page` | `cases/export.html`: поле «Год», состояние файла из настроек, пустой итог; год по умолчанию — текущий |
| POST | `/cases/export` | `cases_export_run` | перенос дел за год из файла `.mdb`, итог на той же странице |
| GET | `/cases/{case_id:int}` | `cases_detail` | `cases/detail.html` или `cases/not_found.html` (`404`); числовой конвертер: `/cases/abc` — `404`, а не `422` |
| GET | `/cases/{case_id:int}/edit` | `cases_edit` | форма правки |
| POST | `/cases/{case_id:int}/edit` | `cases_update` | `303` на карточку; дубликат номера и ошибка проверки — форма с текстом |
| POST | `/cases/{case_id:int}/delete` | `cases_delete` | удаление, `303` на список (повторное удаление тоже без ошибки) |
| POST | `/cases/{case_id:int}/folder` | `cases_create_folder` | создаёт папку дела на диске, пишет путь в `case_folder`, `303` на `?tab=requests&folder_created=1`; причина ошибки — `?folder_error=<текст>` |
| POST | `/cases/{case_id:int}/folder/open` | `cases_open_folder` | открывает папку в проводнике компьютера портала (`os.startfile`), `303` на `?folder_opened=1`; папку убрали — `?folder_error=…` |

Набор реквизитов у формы создания, формы правки и карточки один и тот же:
`FORM_FIELDS` (порядок совпадает с порядком полей в `cases/form.html`) и
`FIELD_LABELS` (подписи для сообщений проверки) в `app/web/routes.py`,
`_form_from_case()` переносит значения дела в форму. С 09.12.2026 в наборе
есть блок «Документ» — `document_name` (наименование, до 200 символов),
`document_number` (номер, до 50), `document_issued_by` (кем выдан, текст) и
`document_issue_date` (дата выдачи); миграция — `0004_case_documents`. Все
четыре поля необязательные: экспорт заполняет их из XML-поля `AddTestatorInfo`
(см. ниже), а вручную они заполняются в форме; пустая строка или пустая дата
из формы превращаются схемой в `NULL` (так же, как `PATCH` с `null`
в JSON-API). Карточка показывает `—`, если значение не заполнено.

**Вкладка «Запросы»** (`?tab=requests`) — строка «Папка наследственного дела»
(`case_folder`, миграция `0006_case_folder`) только для чтения:

- подпись, поле с полным путём и кнопка справа — в одной линии на любой ширине
  экрана (`.case-card__body .case-field--folder`); форма занимает половину
  карточки (6 из 12 колонок) — пути вроде `E:\01-19 РОСРЕЕСТР\НД 2026-171
  Дегтярев В.О` хватает, а кнопка стоит сразу справа от поля; поле пусто —
  кнопка «Создать» заводит папку
  на компьютере портала в каталоге из «Настройки → Наследственные дела» →
  «Выбор папки» и записывает полный путь; путь задан — кнопка «Открыть»
  показывает папку в проводнике. Имя папки строит
  `app/core/case_folder.build_folder_name()` по правилу «НД год-номер Фамилия
  И.О.»: год — число после `/`, номер — число между `-` и `/` (номер реестра
  `41443203-171/2026` даёт `НД 2026-171 Дегтярев В.О` — Windows не разрешает
  точку в конце имени), ФИО — фамилия и инициалы. Запрещённые Windows символы
  заменяются; из Access путь не переносится и правкой формы не стирается.
- подсказка под строкой показывает будущее имя и каталог из настроек; если
  каталог не выбран — где его выбрать; пока маршрут не передал `folder_base`
  (новый шаблон на неперезапущенном портале), подсказка молчит.
- ниже — строка «Данные наследодателя в XML формате для запросов в Росреестр»
  (`.case-xml`: надпись слева, кнопка «Создать» справа): `POST
  /cases/{id}/rosreestr-xml` пишет в папку дела файл «Фамилия Имя Отчество.xml»
  по образцу `образец.xml` из корня проекта (импорт
  правополучателя ЕИС). XML собирает `app/core/rosreestr_xml.py`:
  `build_xml()` (порядок тегов как в образце, даты ISO `ГГГГ-ММ-ДД`,
  `country` = `848000000643`, `type` = `008001001000`, `number`/`series` —
  последние шесть и первые четыре цифры поля «Серия и номер», `snils` пуст —
  СНИЛС в деле не хранится), `build_file_name()` (ФИО через
  `case_folder.clean_name()`), `create_xml_file()` (запись CRLF в UTF-8,
  `XmlError` — папка не задана или её нет). Пол (`sex`) выводит
  `detect_sex()` по отчеству, затем по имени: отдельного поля «пол» в деле
  нет. Итог — `?xml_created=<путь>` (зелёная строка) или `?xml_error=…`
  (предупреждение); пока `case_folder` пуст, кнопка в шаблоне неактивна
  (`disabled`).

Состояние заявки на регистрацию дела в ЕИС (`draft_state`, миграция
`0005_case_draft_state`) — текст колонки `DraftState` базы нотариуса
(«Заявка на регистрацию дела создана», «Заявка передана в ЕИС», «Ошибка при
регистрации дела»). В карточке это поле не выводится: оно остаётся служебным
для импорта; повторный экспорт того же года обновляет значение
(`ImportResult.updated`, на странице экспорта — «Обновлена папка
наследственного дела: N»), пустое значение записанное не затирает.

Кнопка «Импорт» стоит в шапке реестра рядом с «Добавить дело»
(`.registry-actions` в `cases/list.html`) и ведёт на `/cases/export`.
`cases_export_run` работает так:

1. год проверяет `_export_year()` (пусто, не число или вне 1900–2100 —
   страница с ошибкой «Укажите год экспорта»);
2. `inheritance_export.resolve_source()` выбирает файл для чтения: сначала база
   по сохранённому в настройках пути (основной источник — файл нотариальной
   программы обновляется сам, повторно загружать его через браузер не нужно),
   а если файл по пути недоступен — резервная копия. Источника нет — подсказка
   указать путь к базе Access или загрузить копию в настройках;
3. `inheritance_reader.read_cases(path, year)` разбирает `.mdb` (вызов идёт
   через `run_in_threadpool`: библиотека блокирующая, портал продолжает
   отвечать другим экранам); `MdbReadError` — страница с русским текстом
   ошибки;
4. `case_service.import_cases(db, cases)` пишет дела одной транзакцией:
   пара «номер + ФИО» уже в реестре — пропуск (`skipped_copied`), номер занят
   другим наследодателем — `skipped_conflict`; `CaseNumberDuplicate`
   откатывает пачку и просит повторить экспорт;
5. итог — счётчики добавленных и пропущенных, число строк файла за год,
   удалённые и испорченные строки с пояснениями (до `MAX_ERRORS`), а также
   строка «Прочитан файл: …» — путь и дата изменения либо пометка «резервная
   копия».

Кодировка файла: Access хранит текст в windows-1251, а `access-parser` читает
не-UTF-8 байты как latin-1, поэтому `reader._text()` прогоняет каждую строку
через `_readable_text()` (latin-1 → cp1251). Без этого ФИО, место рождения,
орган, выдавший акт, и последний адрес переносились как «×îïîâäà» вместо
«Чоповда». Если такие дела уже попали в реестр, их находит и удаляет
`scripts/drop_mojibake_cases.py --delete` (перед удалением — резервная копия
`backups/cases-mojibake-*.json`), после чего год переносится заново.
Документ наследодателя лежит в отдельном XML-поле `AddTestatorInfo` (так его
называет REPORT.md — анализ базы `Inheritance2024.mdb`):

```xml
<AddTestatorInfo><DocType>21</DocType><DocNumber>8004 267556</DocNumber>
<DocDist>Илишевским РОВД Республики Башкортостан</DocDist>
<DocDate>18.04.2003</DocDate><DocCode>022-047</DocCode></AddTestatorInfo>
```

`reader._testator_document()` переносит четыре реквизита: `DocType` — код вида
документа, который заменяется названием по справочнику `DOCUMENT_TYPES`
(`21` → «Паспорт гражданина Российской Федерации», `22` → «Заграничный паспорт
гражданина Российской Федерации»); незнакомый код остаётся как «Документ,
код 99», чтобы сведения не терялись. `DocNumber` → `document_number`,
`DocDist` (орган, выдавший документ) → `document_issued_by`, `DocDate`
(«18.04.2003») → `document_issue_date`. `DocCode` (код подразделения) в карточке
дела не хранится. Коды `0` и `00` значат «документ не заполнен»: у большинства
дел из Access в поле только `<DocType>00</DocType>`, и все четыре поля остаются
пустыми. Битый XML или отсутствие колонки `AddTestatorInfo` перенос не
останавливают — дело сохраняется без документа. Значения XML-тегов проходят
тот же `_text()`, поэтому «Èëèøåâñêèì ÐÎÂÄ» из базы превращается
в «Илишевским РОВД Республики Башкортостан».

Memo-поля читаются с исправлением `mdb_memo`: `access-parser` 0.0.6 берёт конец
последней переменной колонки записи из однобайтового поля длины и теряет
перенос через jump-таблицу, поэтому у записей длиннее 255 байт документ
наследодателя приходил пустым. На базе нотариуса это 210 дел из 23 024: за
2026 год документ был у 167 дел вместо 239. `enable_memo_fix()` оборачивает
`AccessTable._parse_dynamic_length_data` и дозаполняет последнюю колонку —
её конец считается от начала метаданных записи; `reader._parse_table()`
включает исправление перед разбором файла. Заодно `_text()` декодирует Memo,
пришедшее байтами (раньше из пустых байтов получалась строка «b''»), а если
в поле склеены два XML-документа (страницы Memo соседних записей), берётся
первый — `_first_document()`.



Перенести всё заново (после смены файла базы или ошибочного переноса) можно
через `scripts/clear_cases.py --delete`: он сохраняет все дела в
`backups/cases-all-*.json` и очищает реестр; дальше — кнопка «Импорт».

Тот же запуск в один щелчок — `clear_bd.bat` в корне проекта: спрашивает
подтверждение (`Y`; `clear_bd.bat /yes` — без вопроса), поднимает PostgreSQL
и вызывает `clear_cases.py --delete`. Удаляются только дела; сотрудники,
задачи, контакты, тарифы, шаблоны карточек и база знаний остаются.

## 6. Связка «шаблон → JavaScript»

`base.html` подключает `app.js` на всех страницах. Остальные скрипты
подключаются в `{% block scripts %}` конкретной страницы.

| Шаблон | Скрипты |
| --- | --- |
| `base.html` | `app.js` (заготовка, логики пока нет) |
| `auth/login.html`, `auth/profile.html` | нет |
| `dashboard/index.html` | нет |
| `calculators/index.html` | нет |
| `calculators/raschet_i_sdacha.html` | `money-input.js`, `calc-core.js`, `raschet-i-sdacha.js` |
| `calculators/kuplya_prodazha.html` | `money-input.js`, `calc-core.js`, `calculators.js` |
| `calculators/udostoverenie_dkp.html` | `money-input.js`, `calc-core.js`, `udostoverenie-dkp.js` |
| `calculators/udostoverenie_dareniya.html` | `money-input.js`, `calc-core.js`, `udostoverenie-dareniya.js` |
| `calculators/vydelenie_doley_msk.html` | `money-input.js`, `calc-core.js`, `vydelenie-doley-msk.js` |
| `calculators/gosposhlina.html` | `money-input.js`; расчёт на сервере |
| `calculators/_block_template.html` | `money-input.js`, `calc-core.js`, `js/<slug>.js` — эталон, роутом не используется |
| `cases/list.html` | своих нет: `app.js` из `base.html` перезагружает панель фильтров по `data-autosubmit` |
| `cases/export.html` | нет: форма года и итог переноса приходят с сервера |
| `templates_db/index.html` | `templates_db.js` |
| `templates_db/_cards.html` | нет: партиал карточек для `index.html` и для догрузки, скрипт подключает страница |
| `templates_db/section_form.html` | `templates_db.js` |
| `templates_db/block_form.html` | `templates_db.js` |
| `templates_db/block_view.html` | `templates_db.js` |
| `tasks/index.html` | `sync.js`, `tasks.js` |
| `tasks/_board.html` | нет: партиал столбцов для `index.html` и для фрагмента `/tasks/board`, скрипты подключает страница |
| `tasks/form.html` | `tasks.js` |
| `tasks/contacts.html` | `tasks.js` — только окно подтверждения удаления для формы с `data-confirm` (доска на странице не нужна) |
| `settings/index.html` | `google-calendar.js` — только когда открыт раздел «Связь с Google Календарём»; `backup.js?v=1` — только в разделе «Резервное копирование»; `card-templates.js?v=3` — только в разделе «Шаблоны карточек для раздела «Задачи»; `rosreestr-mail.js?v=1` — только в разделе «Ответы из Росреестра» |
| `_google_calendar_panel.html` | нет: партиал внутри `settings/index.html`, скрипт подключает страница |
| `_backup_panel.html` | нет: партиал внутри `settings/index.html` (вместе с окном `#backup-confirm`), `backup.js` подключает страница |
| `_card_templates_panel.html` | нет: партиал внутри `settings/index.html` (вместе с окнами `#card-template-modal`, `#card-template-edit-modal` и `#template-confirm`), `card-templates.js` подключает страница |
| `_rosreestr_mail_panel.html` | нет: партиал внутри `settings/index.html`, `rosreestr-mail.js` подключает страница |

Назначение клиентских файлов:

| Файл | Ответственность |
| --- | --- |
| `money-input.js` | форматирование сумм в полях `[data-money]` неразрывными пробелами |
| `calc-core.js` | общие помощники: localStorage, разбор чисел и долей, `formatMoney`, `render` |
| `raschet-i-sdacha.js` | сумма пятнадцати полей в «Итого», Enter — к следующему полю |
| `calculators.js` | тариф за удостоверение договора купли-продажи (обязательная форма) |
| `udostoverenie-dkp.js` | тариф за удостоверение ДКП (необязательная форма) |
| `udostoverenie-dareniya.js` | тариф за удостоверение договора дарения |
| `vydelenie-doley-msk.js` | подбор долей по МСК, стоимость доли и нотариальный тариф |
| `templates_db.js` | копирование текста, окно правки карточки по щелчку (и по Enter/пробелу), копирование текста из окна правки с закрытием окна, поиск по Tab, подтверждение удаления, догрузка следующих 30 карточек кнопкой «Загрузить ещё…» |
| `tasks.js` | доска «Задачи»: перетаскивание с пересортировкой столбца по сроку, окно правки по щелчку на карточке (и по Enter/пробелу), окно создания, удаление из окна правки, чек-лист по типу, подтверждение удаления, подбор контакта из справочника в окне создания (заполняет поле «Контакт» строкой «имя, телефон»), блок «Добавить в Google календарь» в окне правки — только карточке без срока (`toggleEditGcal`), обновление чисел метки «Задачи» и значка срока в меню после переноса, бросок карточки на кнопку «Корзина» (`archiveCard`) — удаление без подтверждения, подключение доски к `sync.js` |
| `sync.js` | общий механизм синхронизации раздела: опрос `<раздел>/state`, сравнение версии, подмена разметки фрагментом, пауза при открытом окне и перетаскивании, возврат прокрутки `[data-sync-scroll]`, перезагрузка страницы при истёкшей сессии |
| `google-calendar.js` | опрос `/settings/google-calendar/connect/status`, ожидание входа в Google, перезагрузка страницы после подключения |
| `backup.js` | подтверждение восстановления копии своим окном `<dialog id="backup-confirm">` для форм с `data-confirm` (вместо `window.confirm()`) |
| `card-templates.js` | окна раздела «Шаблоны карточек»: «Добавить шаблон» (`#card-template-modal`) открывает кнопка с `data-modal-open`, «Редактирование шаблона» (`#card-template-edit-modal`) — ссылка «Изменить» с `data-template-edit`: скрипт заполняет окно из `data-template` (JSON названия и пунктов), ставит адреса сохранения и удаления из `data-template-form` и `data-template-delete-url` и открывает окно без перезагрузки страницы; удаление подтверждает своё окно `#template-confirm` для форм с `data-confirm` (кнопка «Удалить» отправляет форму на адрес из `formaction`); закрытие — `data-modal-close`, Escape и клик по подложке, фокус в поле названия; при `data-open-on-load` окно (добавления после ошибки проверки или правки по ссылке `?edit=`) открывается сразу после загрузки; кнопка-глаз с `data-template-view` показывает пункты шаблона только на чтение в правом столбце страницы — скрипт собирает список из того же `data-template` в блоке `data-template-view-panel` (чек-боксы отмечены и заблокированы), без окна и без перезагрузки страницы |
| `rosreestr-mail.js` | раздел «Ответы из Росреестра»: вторая галка «Скачивать файл ответа в папку наследственного дела» включается только при отмеченной первой (снятие первой снимает и блокирует вторую — то же правило сервер проверяет при сохранении); поле «Имя другой папки» показывается и отправляется только для варианта «Другая папка» |
| `app.js` | зарезервирован под общую логику портала |

Версия статики задаётся параметром `?v=`: `base.html` подключает
`css/styles.css?v=25`, доска `tasks/index.html` — `js/sync.js?v=2` и
`js/tasks.js?v=20` (он же `?v=20` в формах `tasks`), все четыре шаблона
`templates_db` — `js/templates_db.js?v=17`, раздел «Резервное копирование» —
`js/backup.js?v=1`, раздел «Шаблоны карточек» — `js/card-templates.js?v=3`,
раздел «Ответы из Росреестра» — `js/rosreestr-mail.js?v=1`.
Номер поднимают при правке файла, иначе браузер сотрудника
может взять копию из кеша; сейчас версии в шаблонах совпадают.

Скрипты калькуляторов используют IIFE, `"use strict"`, ES5-совместимый
синтаксис и `localStorage`. Ключи хранения имеют префикс `calculators.*`,
поэтому данные разных калькуляторов не пересекаются. Общие помощники лежат
в `calc-core.js` и берутся из `window.CalcCore`; иконки и строки статуса —
макросы `app/templates/_macros.html` (`status_warn`, `status_done`, `icon_*`),
копии SVG в шаблонах не создаются.

## 7. Модель данных

```mermaid
erDiagram
    users ||--o{ template_blocks : "created_by"
    users ||--o{ tasks : "assignee_id / created_by"
    sections ||--o{ template_blocks : "section_id"
    template_blocks ||--o{ block_tags : "block_id"
    tags ||--o{ block_tags : "tag_id"

    users {
        int id PK
        string full_name
        string name_key UK
        string hashed_password
        string password_plain
        string role
        bool is_active
        datetime created_at
    }

    sections {
        int id PK
        string name UK
        text description
        int sort_order
        datetime created_at
    }

    template_blocks {
        int id PK
        int section_id FK
        string title
        text body
        int created_by FK
        datetime created_at
        datetime updated_at
    }

    tags {
        int id PK
        string name UK
    }

    block_tags {
        int block_id PK
        int tag_id PK
    }

    inheritance_tariffs {
        int id PK
        string asset_type
        int rate
    }

    tasks {
        int id PK
        string title
        string contact
        date due_date
        text description
        int assignee_id FK
        string card_type
        string status
        json checklist
        int created_by FK
        datetime created_at
        datetime updated_at
        datetime deleted_at
        int position
    }

    contacts {
        int id PK
        string name
        string phone
        string email
    }

    card_templates {
        int id PK
        string title
        json checks
        datetime created_at
    }
```

Ограничения и поведение:

- `users.name_key` уникален: регистр и повторные пробелы не создают дублей.
- `sections.name` уникально; `sort_order` задаёт порядок разделов.
- `template_blocks.section_id` обязателен, `created_by` может быть пустым.
- `block_tags` — составной первичный ключ, при удалении блока или тега связи
  удаляются каскадно.
- `SectionNotEmptyError` не даёт удалить раздел, в котором есть заготовки.
- `inheritance_tariffs` — плоский справочник без связей: `asset_type` и `rate`;
  дубли контролируются только формой и соглашением администратора.
- `tasks.deleted_at` переводит карточку в корзину, `position` хранит порядок на
  доске (0..n-1 в каждом столбце, без дырок), но показываемый порядок задаёт
  срок: `list_board` сортирует столбцы по `due_date`, а `position` остаётся
  вторичным ключом при одинаковых сроках; `checklist` — JSON-словарь пунктов.
- `tasks.card_type` хранит `id` шаблона из `card_templates` строкой (`'1'`,
  `'5'`, …). Внешнего ключа нет: шаблон можно удалить, не трогая созданные
  по нему карточки, — список «Тип задачи» строится по текущим шаблонам.
  У карточек прежних версий здесь встроенные значения (`gift`, `sale_minor`,
  …): при сохранении они заменяются типом по умолчанию из настроек (§5.6).
- `tasks.updated_at` пишет Python (`models.now_utc`), а не `CURRENT_TIMESTAMP`:
  по `updated_at` строится версия доски для синхронизации экранов — две правки
  внутри одной секунды обязаны давать разные метки, а значение должно быть
  в UTC независимо от часового пояса сервера. `server_default` оставлен для
  строк, вставленных в обход ORM.
- Индексы `tasks` подобраны под сортировку доски: `ix_tasks_board`
  (`deleted_at`, `status`, `position`), `ix_tasks_due` (`deleted_at`,
  `due_date`) и `ix_tasks_due_position` (`deleted_at`, `due_date`, `position`).
  PostgreSQL читает их индексом, поэтому сортировка по сроку и порядку не уходит
  в отдельный шаг `Sort`; выборка доски по одному `deleted_at` покрывается
  индексом `ix_tasks_due_position`. Сортировку по выражению «без срока —
  в конце» (`ORDER BY due_date IS NULL, …`) индекс не покрывает. Все индексы
  объявлены в `__table_args__` модели и создаются миграцией Alembic.
- `notary_probate.cases` — реестр наследственных дел: отдельная схема, связей
  с таблицами портала нет, поэтому на ER-диаграмме её нет. Реквизиты: номер
  (уникальный индекс), даты начала и окончания производства, ФИО и даты
  наследодателя (рождение, смерть, место рождения), акт о смерти (номер,
  дата, орган), документ наследодателя (`document_name`, `document_number`,
  `document_issued_by`, `document_issue_date` — все четыре необязательные,
  миграция `0004_case_documents`), последний адрес, примечание, флаги
  `opened_flag` и `is_transferred`, `created_at`.
- Схему ведут миграции Alembic: `lifespan` выполняет `alembic upgrade head`
  в отдельном потоке, поэтому новая таблица или колонка появляется миграцией,
  а не `create_all`.
- `contacts` — плоский справочник кнопки «Контакты» в разделе «Задачи»: имя
  обязательно, телефон и почта необязательны и лежат как `NULL`, если поля
  пусты. Внешних ключей нет, поэтому таблица не зависит ни от `users`, ни от
  `tasks` и попадает в резервную копию отдельным разделом (`order` 45).
- `card_templates` — шаблоны карточек раздела «Задачи» для раздела настроек:
  `title` (до 200 символов) и `checks` — JSON-список описаний пунктов проверки
  в нужном порядке (тот же приём, что `tasks.checklist`, только список, а не
  словарь). Пунктов не больше десяти (`schemas.MAX_TEMPLATE_CHECKS`), пустой
  список разрешён. Неотмеченные в окне строки в `checks` не попадают, поэтому
  порядок в списке совпадает с порядком пунктов в шаблоне. Связей с другими
  таблицами нет: справочник читают формы раздела «Задачи» (поле «Тип задачи»
  и пункты чек-листа, §5.6), а `tasks.card_type` ссылается на `id` шаблона
  без внешнего ключа.
- Таблиц у модуля `backup` нет: файл копии собирается из таблиц других модулей
  (см. §4.6), поэтому ER-диаграмма выше от резервного копирования не меняется.

## 8. Основные сценарии

### 8.1. Вход сотрудника

```text
GET /auth/login
  → login_form()
  → auth/login.html

POST /auth/login (full_name, password)
  → LoginForm (Pydantic)
  → authenticate_user() → bcrypt
  → create_access_token(subject=user.id, role=user.role)
  → Set-Cookie: portal_token (httpOnly, SameSite=Lax)
  → 303 /dashboard

Любой защищённый запрос
  → get_current_user()
  → decode_access_token() → get_user_by_id() → is_active
  → CurrentUser или 401
```

### 8.2. Клиентский расчёт калькулятора

```text
GET /calculators/<slug>
  → роут рендерит шаблон
  → base.html + money-input.js + <slug>.js
  → восстановление полей из localStorage
  → input → пересчёт → обновление .calc__out
  → «Очистить» → удаление ключей (кроме сохраняемых полей)
```

Сервер в расчёте не участвует, форма не отправляется. Ошибки ввода показываются
рядом с полем, пустые значения дают `0`, а не `NaN`.

### 8.3. Серверный расчёт госпошлины

```text
POST /calculators/gosposhlina
  → Form(amount, deal_type, payer_type)
  → GosposhlinaInput (валидация)
  → calculate_gosposhlina()
  → TARIFFS[(deal_type, payer_type)]
  → тот же шаблон с result / error
```

При ошибке валидации возвращается `400` и та же страница с текстом ошибки.

### 8.4. Работа с базой знаний

```text
GET /templates-db/?section_id=&saved=&deleted=
  → list_sections() + list_blocks_page(limit=30)
  → templates_db/index.html (первые 30 карточек + кнопка «Загрузить ещё…»)

GET /templates-db/blocks/more?section_id=&tag=&q=&offset=
  → list_blocks_page(limit=30, offset=offset)
  → render_partial → templates_db/_cards.html (только карточки)
  → X-Blocks-Total: сколько всего найдено

POST /templates-db/blocks/new
  → TemplateBlockCreate (поля и теги)
  → create_block(..., created_by=user.id)
  → _get_or_create_tags()
  → 303 /templates-db/?saved=1
```

Поиск `GET /templates-db/search` фильтрует по разделу, тегу и подстроке в
заголовке/тексте. Просмотр блока — отдельная страница с кнопкой копирования.

Карточки показываются порциями по 30 (`BLOCKS_PAGE_SIZE` в `service.py`):
сразу после панели поиска стоит строка «Найдено: N», под сеткой — кнопка
«Загрузить ещё…» (`data-load-more`, `data-next-offset`, `data-blocks-total`).
Кнопка видна, только если найдено больше 30 карточек. Щелчок по ней
(`loadMoreBlocks()` в `js/templates_db.js`) запрашивает
`GET /templates-db/blocks/more` с условиями текущего поиска и `offset`,
полученную разметку дописывает в конец сетки `[data-blocks-grid]` (у строки
поиска тот же класс `.cards`, поэтому сетка помечена атрибутом), обновляет
`data-next-offset` и прячется, когда показаны все карточки (обёртка
`.cards-more` удаляется из разметки). Пока идёт запрос, кнопка `disabled`
с подписью «Загружаем…»; при ошибке подпись возвращается, а `alert` пишет
«Не удалось загрузить карточки…». Догруженные карточки
работают так же, как исходные: окно правки открывается по щелчку, потому что
разметка одна и та же (`templates_db/_cards.html`).

Карточки на странице базы открывают окно «Редактирование карточки» щелчком
(и с клавиатуры — Enter или пробел): `<article>` несёт `data-block-edit`,
`data-block-form` (адрес сохранения), `data-block-delete-url`, `data-block`
(JSON с заголовком, разделом, тегами и текстом), `role="button"`,
`tabindex="0"` и `aria-haspopup="dialog"`. Окно (`#block-edit-modal`,
`.modal modal--task`, две колонки) — одно на все карточки: слева раздел,
заголовок, теги и кнопки «Сохранить изменения», «Отмена», «Удалить карточку»,
справа текст карточки. `js/templates_db.js` переносит JSON в поля
(`fillBlockDialog`) и открывает окно (`openBlockDialog`); щелчки по кнопке
копирования и по тегам окно не открывают. Из кнопок на карточке осталось
только копирование — просмотр и правка переехали в окно; без JS работает
`<noscript>` со ссылкой на `/templates-db/blocks/{id}/edit`. «Удалить
карточку» спрашивает подтверждение в общем окне (`data-confirm` и
`formaction` берутся у нажатой кнопки — `event.submitter`), а после
сохранения или удаления сотрудник остаётся на своей странице (`return_to`).
Кнопку «Удалить» в этом окне скрипт создаёт с классами
`btn btn--ghost btn--danger` — в цвете `--warning` и с прозрачным фоном, как
«Удалить карточку» в разделе «Задачи»; «Отмена» остаётся `btn btn--ghost`
и получает фокус первой.

Само окно подтверждения — `<dialog class="modal modal--confirm">`, тот же
набор классов, что в «Задачах»: `.modal` не задаёт `display`, поэтому
закрытое окно браузер скрывает сам (`dialog:not([open])`). Пока окно было
на классе `card`, а `.card` задаёт `display: flex`, авторский стиль
перебивал это правило, и закрытое окно — оно одно на страницу и остаётся
в DOM — висело блоком внизу страницы: дублировало окно подтверждения
и не исчезало после «Отмены» (лечилось только перезагрузкой). Страховка
на такой случай — правило `dialog:not([open]) { display: none; }`
рядом с `.modal` в `styles.css`.

В окне четыре кнопки: «Сохранить изменения», «Отмена», «Удалить карточку»
и копирование — квадратная `btn btn--primary btn--icon` с тем же значком, что
и на карточке (`data-block-copy`, `icon_copy()`). Кнопка копирования берёт
текущее содержимое поля «Текст карточки» (вместе с ещё не сохранёнными
правками) и закрывает окно; пустой текст окно не закрывает, а отказ буфера
обмена показывает подсказку «выделите текст и нажмите Ctrl+C». Ряд кнопок
стоит на нижней границе окна — на одной линии с нижним краем поля «Текст
карточки»: `#block-edit-modal` растягивает колонки на всю высоту
(`align-items: stretch`), ряд кнопок прижат к низу левой колонки
(`margin-top: auto`), а `textarea` правой колонки тянется до того же низа
(`align-content: stretch` и `grid-template-rows: auto 1fr`). Все правила
начинаются с `#block-edit-modal`, поэтому окна раздела «Задачи»
(`#task-edit-modal`) они не затрагивают.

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

### 8.6. Подключение Google Календаря

```text
Настройки → Связь с Google Календарём (admin, только на localhost)
  → загрузка client_secret.json Desktop-клиента (POST /settings/google-calendar/credentials)
    → проверка размера (64 КБ) и полей client_id/installed → config/google_calendar/credentials.json
  → «Подключить календарь» (POST .../connect) → фоновый поток run_local_server()
    → браузер сервера открывает вход Google → код на loopback-адресе
    → token.json + account.txt
  → страница опрашивает GET .../connect/status и перезагружается
  → «Проверить связь» (POST .../test-event) → событие на завтра 10:00
```

### 8.7. Синхронизация разделов между сотрудниками

```text
страница раздела (data-*-version, фильтры раздела в data-*)
  → js/sync.js: каждые 5 с (случайный разброс ±15 %), а также сразу при
    возврате на вкладку и при закрытии окна <dialog>
    → GET <раздел>/state → {version, …поля раздела}
      → onState(state): числа меню и счётчиков обновляются на каждом опросе
      → version разошлась с показанной? → GET <раздел>/fragment
        → заголовок X-Section-Version + HTML фрагмента
        → снимок прокрутки → target.innerHTML = html → возврат прокрутки
        → новая версия записывается в data-атрибут цели
```

Правила механизма:

- Серверная часть — `app/core/sync.py`: `revision()` (отпечаток состояния),
  `SectionState` (базовая схема ответа `{version}`), `mark_fragment()`
  (заголовок версии + запрет кеша), константа `VERSION_HEADER`. Клиентская —
  `app/static/js/sync.js` (`window.portalSync.watch(options)`). Первый раздел
  на этом механизме — «Задачи».
- Раздел отдаёт **два** адреса: состояние (JSON, схема-наследник
  `SectionState`) и фрагмент (`render_partial` + `mark_fragment`). Разметку
  фрагмента и страницы держат в одном партиале: у «Задач» это
  `tasks/_board.html`.
- Версию считают **до** выборки данных: иначе клиент запомнит версию новее
  полученной разметки, и изменение потеряется до следующей правки.
- В отпечаток входит всё, что попадает в разметку. У «Задач» это
  `service.board_version`: число карточек (включая корзину), `MAX(id)`,
  последний `updated_at`, имена и цвета меток сотрудников.
- Клиент не подменяет разметку при открытом `<dialog>`, во время
  перетаскивания (`isBusy` вызывающего раздела) и в скрытой вкладке. После
  закрытия окна и возврата на вкладку опрос выполняется сразу, не ждя тика.
- Элементы с прокруткой внутри подменяемой разметки помечают
  `data-sync-scroll`: после подмены прокрутка возвращается на место.
- Готовые перерисовки чисел (у «Задач» — `applyMenuBadge` и `applyAssignees`
  в `tasks.js`) вызываются из `onState`; нового кода перерисовки писать
  не нужно.
- Опрос идёт самопланирующимися таймерами со случайным разбросом ±15 %
  (`JITTER`), а не `setInterval`: экраны, открытые одновременно, не собираются
  в общую пачку запросов. Раздел может записать версию, которую сервер вернул
  вместе с его собственным изменением, — `syncHandle.setVersion(version)`
  (у «Задач» это ответ `POST /tasks/move/{id}`), иначе ближайший опрос счёл бы
  разметку устаревшей и перезапросил столбцы.

Подключение нового раздела:

1. Посчитать версию состояния через `revision(...)` в сервисе раздела.
2. Добавить `GET <раздел>/state` (схема — наследник `SectionState` с полями
   раздела) и `GET <раздел>/fragment` (`render_partial` + `mark_fragment`).
3. Вынести разметку в партиал и подключить его и страницей, и фрагментом.
4. Вывести на странице версию в `data-*`-атрибут и фильтры, с которыми
   собрана разметка; пометить прокручиваемые блоки `data-sync-scroll`.
5. Подключить `js/sync.js` в `{% block scripts %}` перед скриптом раздела
   и вызвать `window.portalSync.watch({ target, version, stateUrl,
   fragmentUrl, … })`.

### 8.8. Резервная копия: создание и восстановление

```text
Настройки → Резервное копирование (admin, /settings/backup)
  → «Создать и сохранить» (POST /settings/backup/create, флаги паролей и Google)
    → build_backup: registry.ordered_sections() → section.export(db) по порядку
    → counts и sections → dumps() → backups/portal-backup-YYYYMMDD-HHMMSS.json
    → 303 ?created=<имя>: файл в таблице, «Скачать» отдаёт его как вложение

  → «Восстановить» (POST /settings/backup/restore: file или name, mode=replace)
    1. read_backup_file(name) или чтение загрузки в память (предел 20 МБ)
    2. build_backup со всеми секретами → save_to_disk: автобэкап текущего состояния
    3. load(): format, format_version <= 1, известные разделы
    4. restore_backup(): clear по убыванию order → import_ по возрастанию order
       → один commit; ошибка любого раздела → rollback, база прежняя
    5. google_calendar (after_commit): файлы ключа и токена — после commit,
       сбой только в warnings
    → 303 ?restored=<имя>&saved=<автобэкап> (+&warn=<n>): в сообщении просьба
      войти заново, если учётная запись была изменена

  → «Открыть папку» (POST /settings/backup/open-folder, кнопка formaction)
    → _open_folder: mkdir BACKUP_DIR → os.startfile: проводник на машине портала
    → 303 ?opened=1 (сообщение) или ?open_failed=1 (предупреждение: открыть вручную)
    → ничего не меняет: страница рисуется заново, копии не создаются

  → JS backup.js показывает своё окно подтверждения для форм с data-confirm
```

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
2. Импортировать модели в `app/main.py` до `Base.metadata.create_all`
   (`# noqa: F401`).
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
                               автозапуск HKCU\...\Run, удаление данных по задаче
desktop/build.py               сборка одной командой (pip -> icon -> exe -> setup)
```

Порядок сборки: `desktop/build.py` → `dist/Portal/Portal.exe` (+ рядом копии
`app/templates`, `app/static`, `alembic.ini` с папкой `alembic/`,
`scripts/create_admin.py`, `portal.ico`) →
`output/Portal-Setup-<версия>.exe`. Шаблоны и статика кладутся рядом с exe
намеренно: `app/main.py` монтирует их относительными путями от рабочего
каталога, а не от `_internal`. Версию задаёт `desktop/build.py` (`--version`,
по умолчанию `1.2.0`) ключом `/DAppVersion`, запасное значение —
`#define AppVersion` в `portal.iss`; выпуск 1.2.0 (07.11.2026): 773 файла,
`Portal.exe` 13 474 999 байт, установщик 34 933 640 байт.

Особенности, которые нельзя ломать при правках:

- приложение оконное (`console=False`), поэтому `stdout`/`stderr` перенаправляются
  в `portal-desktop.log`, а `uvicorn` запускается с `log_config=None` — иначе
  записи уходят в несуществующую консоль;
- повторный запуск ловится мьютексом `Local\NotaryPortalDesktopTray`, порт
  берётся первый свободный (по умолчанию `PORTAL_PORT` из `.env`);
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
| Схема PostgreSQL | `python -m alembic upgrade head`, затем `python -m alembic current` → `0006_case_folder (head)`; `python -m alembic check` → «No new upgrade operations detected» (сверка моделей со схемой, включая таблицы схемы `notary_probate`) |
| Перенос данных в PostgreSQL | восстановление из резервной копии портала: `POST /settings/backup/restore` или файл `backups/portal-backup-*.json` |
| HTTP и наличие элементов | `python scripts/check_pages.py` — коды, размер ответа, медиана времени; вход от первого активного admin, только GET. Разовые проверки — одноразовый Python-скрипт с cookie `portal_token` |
| Клиентский расчёт | Node + DOM-заглушка, загрузка реального JS |
| Вёрстка | headless Chrome, сравнение `getBoundingClientRect()` |
| Статика | `GET /static/...` → `200`, актуальное содержимое; `?v=N` → `Cache-Control: public, max-age=31536000, immutable`, без версии — `no-cache` |

Для HTTP-проверок сервер должен быть запущен. Одноразовые скрипты и скриншоты
держат вне репозитория (например, в `%TEMP%`).

## 11. Технический долг и особенности

- **Автотестов мало**: `tests/` покрывает наследственные дела (`test_cases.py`,
  `test_inheritance_export.py`) и настройки (`test_settings.py`), остальные
  разделы проверяются скриптом `scripts/check_pages.py` (коды и время страниц)
  и одноразовыми скриптами.
- **Справочники кэшируются в памяти процесса**: `list_users`, `list_contacts`,
  `list_card_templates` держат копию 5 секунд (`*_CACHE_TTL`), каждая запись
  через сервис её сбрасывает. Кэш живёт в одном процессе: при нескольких
  воркерах uvicorn у каждого была бы своя копия, а правка в обход сервиса
  (восстановление резервной копии) видна с задержкой до 5 секунд.
- **Журнал запросов uvicorn выключен** (`--no-access-log` в `run.bat`
  и `start.bat`): каждый экран опрашивает `/tasks/state` раз в 5 секунд,
  и строки запросов вытесняли сообщения приложения. Ошибки печатаются
  по-прежнему; для разбора по запросам флаг снимается одной правкой.
- **Схема PostgreSQL ведётся Alembic**: `alembic.ini` и пакет `alembic/`
  (`env.py` берёт DSN из настроек портала, `versions/0001_initial.py` —
  начальная схема). `lifespan` выполняет `upgrade head` в отдельном потоке,
  поэтому база обновляется сама при старте; других механизмов схемы
  (`create_all`) в проекте нет.
- **Диагностические файлы выведены из git**: `app/static/_probe.html` и
  `uvicorn.err` не относятся к порталу и убраны из индекса (`936e469`);
  `*.err` теперь в `.gitignore`, файлы остаются на диске.
- **Одна копия стилей**: `app/static/css/styles.css`; корневой `styles.css`
  (архив дизайн-кода, шаблонами не подключался) удалён 11.12.2026, поэтому
  вопрос о расхождении двух копий закрыт.
- **Устаревшие части README**: структура и некоторые примечания отстают от
  кода; источник истины — код и `clinerules/`.
- **Пароль в открытом виде**: `password_plain` хранится намеренно, чтобы
  администратор мог выдать сотруднику пароль; это осознанный компромисс.
- **Дублирование справочников**: ключи `*_LABELS` в Python должны совпадать с
  ключами в JS-калькуляторах.
- **Клиентский расчёт не сохраняется на сервере**: данные живут только в
  `localStorage` браузера.
- **Google Календарь в режиме Testing**: пока приложение Google Cloud не переведено
  в `In production` (или не используется Internal-тип для Workspace), refresh-токен
  живёт около 7 дней — раз в неделю нужно повторять вход. Разбор — `SetupCal.md`,
  раздел 6.
- **Вход в Google только с сервера портала**: код подтверждения Google принимает
  лишь на loopback-адресе, поэтому кнопка «Подключить календарь» работает на
  `localhost`/`127.0.0.1`; сотрудники с других компьютеров видят статус и события,
  но не могут переподключить аккаунт.
- **Ключ и токен Google вне git**: `config/google_calendar/` в `.gitignore`; при
  переносе портала папку копируют вручную, иначе связь настраивается заново.
- **PostgreSQL — единственная база**: адрес задаётся строкой
  `DATABASE_URL=postgresql+asyncpg://…` в `.env`; файловых баз в проекте нет.
- **PostgreSQL**: серверная база (`DATABASE_URL=postgresql+asyncpg://…`)
  работает без прагм и WAL — вместо них пул соединений (`pool_size` 10,
  `max_overflow` 20, `pool_pre_ping`: разрыв соединения после перезапуска
  сервера БД не роняет запрос) и сессия с `timezone=UTC`, чтобы `now()`
  совпадал с `now_utc()` моделей. Схему ведёт Alembic, последовательности
  после восстановления копии поднимает `sync_sequences`.
  На этом компьютере работает переносная сборка PostgreSQL 17.5 из
  `%LOCALAPPDATA%\PortalPostgreSQL` (`pgsql` — программа, `data` — кластер,
  `pg.log` — журнал, `credentials.txt` — пароли ролей): установка не нужна,
  служба в системе не регистрируется. `run.bat` и `start.bat` поднимают
  сервер шагом «3b» через `scripts\start_pg.bat` (порт 5432 занят — скрипт
  молча выходит), останавливает `scripts\stop_pg.bat`. Кластер создан
  с `-E UTF8 --locale=C`, поэтому порядок строк детерминированный (побайтовый)
  и не зависит от локали системы.
  Для `alembic check` в `alembic/env.py` включены `include_schemas=True`
  и фильтр `include_name`: без них таблица `notary_probate.cases` не видна
  инспектору и миграция считается «новой» на каждом прогоне.
- **Синхронизация экранов — опросом, без WebSocket**: `js/sync.js` спрашивает
  состояние раздела каждые 5 секунд, поэтому чужая правка появляется на экране
  с задержкой до 5 с. Пока открыто окно правки или карточку перетаскивают,
  разметка не подменяется — обновление происходит сразу после закрытия окна
  или окончания перетаскивания. Одновременная правка одной карточки двумя
  сотрудниками разрешается «побеждает сохранивший последним»: блокировки версий
  нет.
- **Восстановление только «заменить всё»**: частичного восстановления и слияния
  нет — данные портала становятся ровно такими, как в копии. Перед заменой
  портал сам сохраняет автобэкап текущего состояния в `backups/`.
- **Секреты Google по умолчанию не входят в копию**: ключ и токен попадают в
  файл только по чекбоксу. Копия без секретов не удаляет уже настроенные файлы
  подключения — об этом пишется предупреждение в отчёт.
- **Пароли в копии по умолчанию отсутствуют**: без флага «Включить открытые
  пароли» сотрудники восстанавливаются с прежними паролями, а новые
  импортируются неактивными — пароль им выдаёт нотариус.
- **Папка `backups/` вне git**: в файлах лежат данные сотрудников и, возможно,
  секреты. Каталог создаётся при старте, путь задаётся `BACKUP_DIR` в `.env`;
  старые копии портал сам не удаляет — чистку делает нотариус.

## 12. Поддержание карты

Карту нужно обновлять при:

- добавлении или удалении модуля, роута, шаблона или JS-файла;
- изменении модели данных или схемы БД;
- изменении способа расчёта калькулятора;
- изменении меню, ролей или правил доступа;
- изменении команд запуска и проверки.

При расхождении карты и кода приоритет у кода. После правок проверяйте ссылки,
Mermaid-блоки и таблицы, затем выполняйте `git diff --check`.
