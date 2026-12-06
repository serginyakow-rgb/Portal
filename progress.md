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
  настройки по роли, выход, метка «Задачи»).
- `app/templates/cases/{list,form,detail,not_found}.html` — страницы на
  портальном `base.html`; в `base.html` добавлен пункт меню
  «Наследственные дела».
- `app/main.py` — подключены оба роутера (`/api/v1`, `/cases/`), модель
  импортируется до `create_all`.

### Тесты
- `tests/conftest.py` — приложение целиком на отдельной базе PostgreSQL
  `<portal>_test` (переопределяется `TEST_DATABASE_URL`): база создаётся
  `CREATE DATABASE`, миграции применяются один раз за прогон, перед каждым
  тестом таблицы чистятся `TRUNCATE … RESTART IDENTITY CASCADE`; подменяются
  `get_db` и фабрика сессий middleware, клиент — `httpx.AsyncClient`
  с `ASGITransport` (`follow_redirects=False`, чтобы видеть 303). Клиент `client`
  входит как сотрудник-нотариус (`POST /auth/login`), `anon_client` — без сессии.
- `tests/test_cases.py` — 19 тестов: создание (в том числе минимальный набор
  полей и проверка обязательных), дубликат номера, карточка и 404, частичное
  обновление, очистка `null`, PATCH в занятый номер, удаление, пагинация и
  сортировка, фильтр и поиск, а также HTML: список, форма создания, создание
  с 303 на карточку, дубликат в форме (200 + сообщение), пустой номер в форме,
  правка, удаление с 303 на список. Доступ и меню: без сессии страницы и API
  раздела ведут на `/auth/login` (303), а на `/cases/` левое меню полное —
  подсвечен пункт «Наследственные дела», есть «Мой профиль», «Настройки»,
  «Выйти» и метка «Задачи».
- `pytest.ini` — `testpaths = tests`, `asyncio_mode = auto`.
- `requirements.txt` — добавлены `pytest`, `pytest-asyncio`, `httpx`.

### Проверки
- `pytest` — 19 тестов зелёные.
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

## Осталось
- Ничего: миграция `0002_probate_cases` прогнана на реальном PostgreSQL
  (06.12.2026, переносная сборка 17.5 в `%LOCALAPPDATA%\PortalPostgreSQL`;
  подробности — `memory-bank/progress.md`, запись 73).

## Отложено
- Дочерние сущности дела (наследники, документы, движения по делу) — по
  требованиям не создавались.
- Аудит изменений и мягкое удаление (`deleted_at`) — не требовались.
