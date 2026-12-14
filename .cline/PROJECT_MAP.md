# PROJECT_MAP — карта портала нотариальной конторы

> Долговременная память рабочей сессии. Составлена 10.12.2026 по фактам кода
> на коммите `2c87c1f` (ветка `main`, совпадает с `origin/main`).
> Источник истины — код и `clinerules/`; при расхождении с этим файлом
> верить коду и править этот файл.
>
> Отношение к другим документам: `PROJECT_MAP.md` в корне — подробная карта
> (1709 строк, снимок 28.10.2026, коммит `a37b0f5`); здесь — рабочая выжимка
> со ссылками. `memory-bank/` — исторические журналы, частично устарели.

## 1. Проект в одном абзаце

Внутренний портал нотариальной конторы для локальной сети: FastAPI +
SQLAlchemy 2.0 async + PostgreSQL + Jinja2, серверный рендеринг, клиентские
скрипты на чистом ES5 (без сборщика). Вход — по ФИО на русском и паролю
(bcrypt + JWT HS256 в httpOnly-cookie `portal_token`). Разделы: панель,
калькуляторы, база знаний, задачи (канбан), наследственные дела, настройки
(сотрудники, тарифы, шаблоны карточек, Google Календарь, резервные копии).
Есть настольная сборка `Portal.exe` + установщик Inno Setup.

## 2. Запуск и проверки (кратко; подробно — CONVENTIONS.md)

| Действие | Команда |
| --- | --- |
| Портал вручную | `venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000` |
| Из Проводника | `start.bat` / `start.bat 8010` / `start.bat local` / `start.bat admin` |
| Первый админ | `venv\Scripts\python.exe scripts\create_admin.py` (сам делает `alembic upgrade head`) |
| Тесты | `venv\Scripts\python.exe -m pytest -q` (112 тестов, БД `<база>_test`) |
| Проверка страниц | `venv\Scripts\python.exe scripts\check_pages.py --url http://127.0.0.1:8010` |
| Страница входа | <http://127.0.0.1:8000/auth/login> |
| PostgreSQL | `scripts\start_pg.bat` / `scripts\stop_pg.bat` (кластер `%LOCALAPPDATA%\PortalPostgreSQL`) |

Правило проверок (подтверждено пользователем 10.12.2026): для ручных проверок
поднимать **временный** сервер на порту 8010/8011; рабочий порт 8000
(в т.ч. установленный `Portal.exe`) не трогать.

## 3. Точка входа и порядок сборки приложения

`app/main.py`:
- `app = FastAPI(title=..., lifespan=lifespan)` — строка 99;
- `lifespan` (59-71): создаёт папку бэкапов, затем в отдельном потоке
  `upgrade_postgres_schema()` (= `alembic upgrade head`), при остановке
  `engine.dispose()`;
- статика `/static` через `NoCacheStaticFiles` (74-101): `?v=N` →
  `immutable` на год, без версии → `no-cache`;
- Jinja: `app.state.templates` + `json.dumps_kwargs ensure_ascii=False` (102-106);
- `register_error_handlers(app)` (110) — единый формат ошибок API;
- middleware `tasks_menu_badge` (118-148) — метка «Задачи» в меню;
- `GZipMiddleware` добавлен последним (159);
- роутеры (162-172), `/` → `/dashboard` (175-178), `/dashboard` (181-190),
  обработчики 401 → `/auth/login` и 403 → `/dashboard?denied=1` (193-202).

## 4. Дерево проекта

```text
Portal/
├─ app/
│  ├─ main.py                    сборка FastAPI (см. §3)
│  ├─ api/v1/cases.py            JSON-API /api/v1/cases
│  ├─ web/routes.py              HTML /cases/*
│  ├─ core/                      config, database, security, templating, sync, errors,
│  │                             folder_dialog (окно Windows «Выберите папку»),
│  │                             case_folder (папка дела «НД год-номер Ф.И.О.»)
│  ├─ db/base.py                 единый DeclarativeBase
│  ├─ models/case.py             notary_probate.cases
│  ├─ schemas/case.py            схемы дел (CaseCreate/Update/Read/Short, params)
│  ├─ repositories/case_repository.py   только запросы к БД
│  ├─ services/case_service.py   бизнес-логика дел
│  ├─ modules/
│  │  ├─ auth/                   users, вход, профиль, зависимости ролей
│  │  ├─ calculators/            страницы калькуляторов + серверный расчёт
│  │  ├─ templates_db/           база знаний (разделы, теги, заготовки)
│  │  ├─ tasks/                  канбан, корзина, контакты, шаблоны карточек
│  │  ├─ settings/               сотрудники, тарифы, шаблоны, Google, дела
│  │  ├─ backup/                 JSON-копии через реестр разделов
│  │  ├─ google_calendar/        OAuth + Calendar API
│  │  └─ inheritance_export/     чтение .mdb Access, патч mdb_memo.py
│  ├─ templates/                 40 Jinja-шаблонов (base.html, _macros.html)
│  └─ static/                    css/styles.css, js/ (18 файлов), img/
├─ alembic/                      env.py + versions/0001…0006
├─ tests/                        conftest.py + 3 файла тестов (112 тестов)
├─ scripts/                      create_admin, check_pages, clear_cases,
│                                drop_mojibake_cases, seed_cases,
│                                migrate_sqlite_to_pg, start_pg.bat, stop_pg.bat
├─ desktop/                      launcher.py, build.py, portal.spec, portal.iss
├─ clinerules/                   01-carcass.md, 02-calculators.md (правила)
├─ memory-bank/                  7 файлов справки (исторические)
├─ config/                       google_calendar/, inheritance_cases/ (вне git)
├─ backups/                      файлы portal-backup-*.json (вне git)
└─ корень: README.md, PROJECT_MAP.md, progress.md, REPORT.md, SetupCal.md,
   requirements.txt, pytest.ini, alembic.ini, run.bat, start.bat, clear_bd.bat,
   styles.css (архив дизайн-кода), .env / .env.example
```

## 5. Где что искать

| Нужно | Файл |
| --- | --- |
| Добавить страницу/пункт меню | новый шаблон + роутер модуля + `include_router` в `app/main.py` |
| Поменять общий контекст страниц | `app/core/templating.py` (`render`, `MENU_*`, `ROLE_LABELS`) |
| Логика задач и корзины | `app/modules/tasks/service.py`, `routes.py`, `models.py` |
| Шаблоны карточек «Задачи» | `app/modules/settings/models.py` (`CardTemplate`), `settings/routes.py` |
| Реестр наследственных дел | `app/web/routes.py`, `app/services/case_service.py`, `app/repositories/case_repository.py` |
| JSON-API дел | `app/api/v1/cases.py`, `app/schemas/case.py` |
| Импорт из Access | `app/modules/inheritance_export/{reader,service,mdb_memo}.py` |
| Поля базы наследственных дел (справочник) | `DB_ND.md` — все поля `Inheritance` (Access) и `notary_probate.cases` с описанием |
| Выбор папки в окне Windows | `app/core/folder_dialog.py`, `settings/routes.py` (`/directory/pick`) |
| Папка наследственного дела на диске | `app/core/case_folder.py` (имя «НД год-номер Фамилия И.О.», `mkdir`, `os.startfile`), `web/routes.py` (`POST /cases/{id}/folder`, `…/folder/open`) |
| XML наследодателя для Росреестра | `app/core/rosreestr_xml.py` (образец `образец.xml`, `detect_sex`, имя «Фамилия Имя Отчество.xml»), `web/routes.py` (`POST /cases/{id}/rosreestr-xml`) |
| Резервная копия | `app/modules/backup/{registry,service,sections}.py` |
| Google Календарь | `app/modules/google_calendar/service.py`, `settings/routes.py` |
| Схема БД | `alembic/versions/*.py` + модели модулей |
| Логин/роли/cookie | `app/modules/auth/*`, `app/core/security.py` |
| Единый формат ошибок API | `app/core/errors.py` |
| Синхронизация экранов | `app/core/sync.py` + `app/static/js/sync.js` |
| Кнопка «Назад» по истории браузера | `app/static/js/app.js` (`[data-back]`); `href` кнопок — запасной адрес для браузера без скрипта, новой вкладки и POST-редиректа на ту же страницу (проверка referrer) |
| Стили | `app/static/css/styles.css` (единственный файл; корневой архив удалён 11.12.2026) |
| Настольная сборка | `desktop/build.py` → `desktop/output/Portal-Setup-<версия>.exe` |

## 6. Статус документации (проверено 10.12.2026)

| Документ | Статус |
| --- | --- |
| `README.md` | верно по запуску/ролям/бэкапу; §«Структура» (стр. 12-26) устарел |
| `PROJECT_MAP.md` (корень) | наиболее точный, но снимок `a37b0f5` |
| `clinerules/*` | действующие правила, обязательны |
| `memory-bank/` | `systemPatterns.md` полезен; `projectbrief.md` обновлён 11.12.2026 (PostgreSQL, миграции 0001–0006, 112 тестов), остальные файлы — историческая хроника |
| `REPORT.md` | разбор `Inheritance2024.mdb`; **не в git** (untracked) |
| `DB_ND.md` (корень) | новый справочник полей наследственных дел: Access `Inheritance` (27) и `notary_probate.cases` (24), снимок 10.12.2026 |
| `progress.md` (корень) | журнал реестра дел, исторический |
| `вид_до.jpg`, `вид_после.jpg` | скриншоты вёрстки, **не в git** (untracked) |

## 7. Правило поддержки этого файла

Обновлять при изменении: структуры каталогов, точки входа, состава модулей,
команд запуска/проверок. Журнал работ — `CHANGELOG_WORK.md`.

