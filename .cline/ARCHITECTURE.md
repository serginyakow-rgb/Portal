# ARCHITECTURE — устройство портала

> Снимок 10.12.2026, коммит `2c87c1f`. Файлы и строки указаны для этого
> коммита; после правок строки могут сместиться — ищите по имени функции.

## 1. Стек (фактический, из `requirements.txt` и `pip list`)

| Слой | Технология |
| --- | --- |
| Язык | Python 3.12.10 (venv в корне) |
| Веб | FastAPI 0.115.6, Uvicorn 0.32.1, GZipMiddleware, `/docs` доступен |
| БД | PostgreSQL (переносная сборка 17.5 в `%LOCALAPPDATA%\PortalPostgreSQL`), SQLAlchemy 2.0.36 async + asyncpg |
| Миграции | Alembic (`0001`…`0004`, head `0004`), запуск из `lifespan` |
| Шаблоны | Jinja2, серверный рендеринг, 40 шаблонов |
| Фронтенд | чистый ES5-JS (14 файлов), CSS без препроцессоров, без сборщика |
| Аутентификация | bcrypt (`passlib`) + JWT HS256 (`python-jose`) в httpOnly-cookie |
| Настройки | pydantic-settings, `.env` (`SECRET_KEY`, `DATABASE_URL`, `ACCESS_TOKEN_EXPIRE_MINUTES`, `BACKUP_DIR`) |
| Тесты | pytest + pytest-asyncio (`asyncio_mode=auto`) + httpx ASGITransport, тестовая БД `<база>_test` |
| Доп. | `mdb-export`/`mdbtools` для Access, Google Calendar API (OAuth) |
| Нет | Celery/Redis/WebSocket/фоновых воркеров, линтеров, CI, `pyproject/ruff/black/mypy` |

## 2. Слои и направление зависимостей

```text
app/main.py            сборка: роутеры, middleware, обработчики ошибок
   ├─ app/web/routes.py        HTML: /cases/*  (формы, редиректы 303)
   ├─ app/api/v1/cases.py      JSON: /api/v1/cases
   └─ app/modules/<домен>/routes.py   HTML-разделы
            ↓
      services/  (бизнес-логика: правила, проверки, транзакции)
            ↓
      repositories/  (только SQL/ORM-запросы)      ← в делах; в остальных
            ↓                                        модулях service сам
      models/    (SQLAlchemy 2.0 DeclarativeBase)     работает с сессией
            ↓
      PostgreSQL, схема notary_probate для дел, public для остального
```

Правила слоёв:
- Сервис не знает про HTTP: поднимает `AppError` и наследников
  (`CaseNotFound`, `CaseNumberDuplicate`, `CaseValidationError`), а не
  `HTTPException` (`app/core/errors.py`).
- HTML-роут ловит `AppError`/`ValidationError` сам и рисует сообщение в форме;
  JSON-API отдаёт `{"detail", "code"}`.
- Один `DeclarativeBase` — `app/db/base.py`; модели импортируются в
  `app/main.py` с `# noqa: F401` до сборки метаданных.
- Сессия запроса: `Depends(get_db)` из `app/core/database.py` (единственное
  место, подменяемое в тестах).

## 3. Поток запроса

1. Uvicorn → `app.main:app`.
2. `GZipMiddleware` (добавлен последним → обрабатывает первым).
3. Middleware `tasks_menu_badge` — для вошедшего пользователя считает числа
   метки «Задачи», кладёт в `request.state.tasks_badge`, открывая сессию
   собственной фабрикой `app.main.async_session_maker`.
4. Роутер → зависимость `get_current_user` (cookie `portal_token` → JWT →
   пользователь из БД через кэш) → при необходимости `require_role("admin")`.
5. Сервис/репозиторий → сессия → PostgreSQL.
6. Ответ: HTML через `render()` (`app/core/templating.py`) либо JSON.
7. Нет пользователя на закрытом маршруте → 401 → redirect `/auth/login`;
   нет роли → 403 → redirect `/dashboard?denied=1` (`app/main.py:193-202`).

## 4. База данных

- Схема `notary_probate` — только таблица реестра наследственных дел
  (`app/models/case.py`), остальные таблицы — `public`.
- Схему ведёт **только** `alembic upgrade head` (`app/core/database.py:45`,
  вызов из `lifespan` в отдельном потоке: `env.py` поднимает свой цикл
  событий). `create_all` в рабочем коде не используется — он не добавляет
  колонки и не создаёт схему; в тестах, наоборот, схема собирается
  `Base.metadata.create_all`.
- `sync_sequences` (`database.py:59`) после восстановления копии поднимает
  последовательности до `MAX(id)`; таблицы без `id` (`block_tags`)
  пропускаются.
- Время — UTC: `connect_args={"server_settings": {"timezone": "UTC"}}`,
  `server_default=now()` совпадает с `models.now_utc()`; в шаблонах время
  переводится в местное.
- Пул: `pool_size=10`, `max_overflow=20`, `pool_pre_ping=True`.
- Идентификаторы: `Integer` + автоинкремент (не UUID).
## 5. Маршруты (95 обработчиков, проверено 10.12.2026)

| Группа | Кол-во | Пути | Файл |
| --- | --- | --- | --- |
| Панель | 2 | `/` → `/dashboard`, `/dashboard` | `app/main.py:175-190` |
| auth | 6 | `/auth/login` (GET/POST), `/auth/logout`, `/auth/profile`, `/auth/profile/password`, `/auth/profile/marker-color` | `modules/auth/routes.py` |
| settings | 29 | `/settings`, `/settings/users{,\|/{id}/update,\|/{id}/delete}`, `/settings/inheritance-tariff`, `/settings/inheritance-cases{,\|/source,\|/source/copy,\|/source/delete,\|/export/delete,\|/directory/pick,\|/directory/delete}`, `/settings/card-templates{,\|/{id}/update,\|/{id}/delete}`, `/settings/google-calendar{,\|/credentials{,\|/pick,\|/delete},\|/connect/status,\|/disconnect}` | `modules/settings/routes.py` |
| backup | 6 | `/settings/backup`, `/settings/backup/files`, `/settings/backup/download/{name}`, `/settings/backup/create`, `/settings/backup/open-folder`, `/settings/backup/restore` | `modules/backup/routes.py` |
| calculators | 11 | `/calculators/`, `raschet-i-sdacha`, `udostoverenie-kopiy`, `kuplya-prodazha`, `udostoverenie-dkp`, `udostoverenie-dareniya`, `vydelenie-doley-msk`, `nasledstvo-nedvizhimost`, `nasledstvo-inoe-imushchestvo`, `gosposhlina` (GET+POST) | `modules/calculators/routes.py` |
| tasks | 16 | `/tasks/`, `/tasks/state`, `/tasks/board`, `/tasks/trash`, `/tasks/create`, `/tasks/update/{id}`, `/tasks/delete/{id}`, `/tasks/restore/{id}`, `/tasks/purge/{id}`, `/tasks/move/{id}`, `/tasks/contacts{,\|/{id}/update,\|/{id}/delete}` | `modules/tasks/routes.py` |
| templates_db | 14 | `/templates-db/`, `/search`, `/blocks/more`, `/sections/new`, `/sections/{id}/edit`, `/sections/{id}/delete`, `/blocks/new`, `/blocks/{id}`, `/blocks/{id}/edit`, `/blocks/{id}/delete` | `modules/templates_db/routes.py` |
| cases HTML | 9 | `/cases/` (GET список, POST создание), `/cases/new`, `/cases/export`, `/cases/{id:int}`, `/cases/{id:int}/edit`, `/cases/{id:int}/delete` | `app/web/routes.py` |
| cases API | 5 | `GET/POST /api/v1/cases`, `GET/PATCH/DELETE /api/v1/cases/{case_id}` | `app/api/v1/cases.py` |

Плюс служебные FastAPI/Starlette: `/docs`, `/redoc`, `/openapi.json`, `/static/*`.
Префиксы подключаются в `app/main.py:162-172`; у `calculator` и `tasks`/`templates-db`
префикс задан при `include_router`, у остальных — в самом `APIRouter`.

**Решение 11.12.2026 — JSON-API `/api/v1/cases` сохранён, не удаляется.**
Причины: это единственное покрытие реестра дел со стороны не-HTML — тесты API
ловят регрессии умолчаний (`sort=number`, `order=asc`, `limit=50`), которых нет
в HTML-тестах (страница реестра отдаёт `order=desc`), и он же — естественное
место для будущего экспорта реестра (CSV/JSON, REQUIREMENTS п. У-5). Внешних
потребителей нет: JS на `/api/v1/cases` не обращается, desktop-лаунчер открывает
только `/auth/login`, `scripts/check_pages.py` запрашивает HTML-страницы.

## 6. Аутентификация и авторизация

- Вход: ФИО (русские буквы, регистронезависимый поиск) + пароль; пароль
  сверяется bcrypt-хешем, при успехе ставится cookie `portal_token`.
- Cookie: `httponly=True`, `samesite="lax"`, `max_age = ACCESS_TOKEN_EXPIRE_MINUTES*60`,
  `path="/"` (`app/core/security.py:63-71`); флага `secure` нет — портал
  работает по HTTP в локальной сети. `SameSite=Lax` не отправляет cookie на
  чужие POST-запросы, поэтому отдельного CSRF-токена в проекте нет.
- JWT: HS256, payload `sub` (id), `role`, `iat`, `exp`; проверка подписи в
  `decode_access_token`, время жизни по умолчанию 480 минут.
- Зависимости: `CurrentUser`, `OptionalUser`, `AdminUser`,
  `require_role(...)` (`modules/auth/dependencies.py`); роль берётся из БД,
  поэтому смена роли действует без перевыпуска токена.
- Роли: только `admin` («Нотариус») и `user` («Сотрудник»)
  (`ROLE_LABELS` в `app/core/templating.py`); таблица `users` хранит и хеш,
  и `password_plain` (осознанное решение: администратор может посмотреть
  пароль сотрудника — пользователь подтвердил, оставляем как есть).
- Кэш пользователей: `app/modules/auth/service.py` держит кэш; в тестах
  сбрасывается `reset_users_cache()`.
- Неавторизованный доступ к закрытому разделу: 401 → `/auth/login`;
  нет роли → 403 → `/dashboard?denied=1`.

## 7. Рендеринг и фронтенд

- Все страницы — `render()` (`app/core/templating.py`): общий контекст
  `user`, `initials`, `role_label`, `role_labels`, `active_menu`,
  `tasks_badge` (из `request.state`). Фрагменты для JS — `render_partial()`.
- `active_menu`: `MENU_PANEL`, `MENU_PROFILE` плюс строковые ключи разделов;
  подсветку в меню задаёт `base.html`.
- Шаблоны: `base.html` (каркас, меню, шапка), `_macros.html` (общие макросы),
  по папкам модулей; `templates/errors/*` для страниц ошибок.
- Статика: `NoCacheStaticFiles` — запрос с `?v=N` кешируется на год
  (`immutable`), без версии — `no-cache`; версия задаётся в шаблонах
  вручную (правило: после правки css/js поднять `?v=`).
- JS: 18 файлов в `app/static/js/`, ES5 (без `let/const`, стрелочных функций
  и шаблонных строк), подключаются в конце `base.html`/`{% block scripts %}`;
  проверка синтаксиса `node --check`.
- Стили: единственный файл стилей — `app/static/css/styles.css` (его подключает
  `base.html`). Корневой `styles.css` (архив дизайн-кода) удалён 11.12.2026
  по решению пользователя: править больше нечего, расхождение копий снято.

## 8. Синхронизация экранов между сотрудниками

Нет WebSocket и брокеров: экран сам опрашивает сервер.

- Контракт раздела (`app/core/sync.py`):
  `GET <раздел>/state` → `{"version": "…", ...}`; `GET <раздел>/fragment` →
  разметка фрагментом + заголовки `X-Section-Version` и `Cache-Control: no-store`.
- `revision(*parts)` — sha1 от склеенных через `|` частей, первые 12 hex-символов.
- Клиент `app/static/js/sync.js` опрашивает состояние каждые ~5 секунд и при
  расхождении версии подменяет разметку (первым механизм получил раздел «Задачи»;
  сейчас подключён только он).
- Middleware `tasks_menu_badge` считает числа метки «Задачи» отдельной сессией
  до рендера страницы; в тестах подменяется `app.main.async_session_maker`.

## 9. Интеграции

| Интеграция | Как устроено |
| --- | --- |
| Access-база дел (`.mdb`) | Чистый Python-парсер `access_parser` (`inheritance_export/reader.py`), `mdb_memo.py` патчит разбор MEMO-полей; путь к базе настраивается на `/settings/inheritance-cases`, копия файла кладётся в `config/inheritance_cases/`; импорт — `/cases/export` (GET форма, POST запуск) и JSON-API |
| Выбор папки и файла (Windows) | `app/core/folder_dialog.py`: современное окно проводника — `OpenFileDialog` для файла и `IFileOpenDialog` с `FOS_PICKFOLDERS` (C# через `Add-Type`) для папки, в дочернем `powershell.exe` (`-STA -EncodedCommand`, скрипт и путь в base64), оба окна открываются с владельцем — окном переднего плана (`GetForegroundWindow()`, браузером), поэтому диалог не уходит под браузер; вызов через `run_in_threadpool`; браузер не отдаёт полный путь папки. Раздел настроек хранит его в `settings.json` (`default_directory`) и открывает окно с этой папки |
| Папка наследственного дела | `app/core/case_folder.py`: имя «НД год-номер Фамилия И.О.» (`build_folder_name`, год — после `/`, номер — между `-` и `/`, запрещённые Windows символы заменяются), `create_folder` (`mkdir` в каталоге из настроек), `open_folder` (`os.startfile`). Маршруты `POST /cases/{id}/folder` и `…/folder/open` пишут путь в `cases.case_folder` и отвечают `303` на `?tab=requests` с сообщением или ошибкой (`folder_created`, `folder_opened`, `folder_error`) |
| XML наследодателя для Росреестра | `app/core/rosreestr_xml.py`: `build_xml` повторяет образец `образец.xml` (`n1:importRightHolder` → `n1:person` → `n1:idDocument`; даты `ГГГГ-ММ-ДД`, `country` = `848000000643`, `type` = `008001001000`, `snils` пуст), `detect_sex` выводит пол из ФИО, `build_file_name` даёт «Фамилия Имя Отчество.xml», `create_xml_file` пишет CRLF-файл в папку дела (`XmlError` — папки нет). Маршрут `POST /cases/{id}/rosreestr-xml` отвечает `303` на `?tab=requests` с `xml_created=<путь>` или `xml_error` |
| Резервная копия | `modules/backup`: реестр разделов (`registry.py`) задаёт порядок и валидаторы; JSON-файлы `portal-backup-*.json` в `BACKUP_DIR`; восстановление поднимает последовательности через `sync_sequences` |
| Google Календарь | OAuth Installed App Flow, scope `https://www.googleapis.com/auth/calendar`, файлы `credentials.json`/`token.json` в `config/google_calendar/`; ключ выбирается окном Windows (`POST /settings/google-calendar/credentials/pick`, `pick_file`) или путём в поле (`POST …/credentials`); `GET /settings/google-calendar/connect/status` — проверка связи. **Развитие не планируется** (решение пользователя 10.12.2026) |
| Настольная сборка | `desktop/launcher.py` (запуск сервера + браузер, `alembic upgrade head`), `build.py`/`portal.spec` (PyInstaller), `portal.iss` (Inno Setup) |

## 10. Ошибки

- JSON-API: единый формат `{"detail": "...", "code": "..."}`
  (`app/core/errors.py`). Коды: `VALIDATION_ERROR` (422),
  `CASE_NOT_FOUND` (404), `CASE_NUMBER_DUPLICATE` (409), `BAD_REQUEST` (400).
- `AppError` — базовый класс для бизнес-ошибок; `errors` (список сообщений по
  полям) в JSON не отдаётся, HTML-роут печатает их над формой.
- Обработчик `StarletteHTTPException` намеренно не регистрируется, иначе он
  перекрыл бы редиректы 401/403 из `app/main.py`.
- HTML-роуты исключения ловят сами: сообщение в форме + `status_code` страницы.

## 11. Нефункциональные факты и ограничения

- Расчётная нагрузка: до ~15 сотрудников; пул соединений 10+20, `pool_pre_ping`.
- `GZipMiddleware(minimum_size=1024, compresslevel=6)`.
- Схема тестовой БД собирается `Base.metadata.create_all` — **миграции Alembic
  тестами не проверяются** (риск Р-7 в `RISKS.md`).
- Внешних ключей между модулями (`tasks`, `templates_db`, `settings`) нет:
  модули самодостаточны, целостность держит сервисный слой.
- Логирование — стандартный `logging`; файловые логи сервера вне git.
- Линтеров/CI нет: качество держат тесты + ручные проверки из `CONVENTIONS.md`.


