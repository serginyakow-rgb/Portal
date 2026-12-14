# CONVENTIONS — как писать код в этом проекте

Источник: `clinerules/01-carcass.md`, `clinerules/02-calculators.md` и
фактический код. При конфликте приоритет у `clinerules/`.

## 1. Python

- Все роуты — `async def`; любое обращение к БД — через `AsyncSession`
  (`Depends(get_db)` из `app/core/database.py`).
- Модели наследуются **только** от `Base` (`app/db/base.py`).
- ORM вместо ручного SQL. Единственное исключение в коде —
  `sync_sequences` (`pg_get_serial_sequence`/`setval`, через `text()`).
- Валидация входных данных — Pydantic-схемы (`app/schemas/*`,
  `modules/*/schemas.py`), не ручные проверки в роуте.
- Бизнес-логика — в `service.py`, запросы — в `repository.py`
  (в делах); роутер только разбирает запрос и рендерит/отдаёт ответ.
- Ошибки бизнес-логики — `AppError` и наследники (`app/core/errors.py`),
  **не** `HTTPException` в сервисе.
- Глобальных синглтонов нет, кроме `engine` и `async_session_maker`.
- Импорты: стандартная библиотека → сторонние → `app.*`, внутри групп
  по алфавиту (см. любой файл проекта).
- Типизация: аннотации у всех функций; `from __future__` не используется.
- Строки: `str | None`, `list[str]`, `dict[str, Any]` (PEP 604/585).

## 2. Комментарии и докстринги

- Язык — русский, кратко и по делу. Докстринг модуля объясняет **зачем**
  файл существует, а не пересказывает код.
- Комментарий отвечает на «почему так», особенно в неочевидных местах
  (например, «почему Upgrade идёт в отдельном потоке»).
- **Запрещено** оставлять маркеры незавершённой работы («сделать позже»,
  латинские пометки такого рода) — в проекте их нет ни одного; незавершённое
  либо делается, либо не коммитится.
- Если поведение изменилось, а докстринг остался старым — это дефект:
  докстринги правятся в той же задаче (известные устаревшие:
  `modules/auth/models.py:26-27`, `modules/settings/models.py:28-29`,
  `modules/tasks/models.py:112-113` — там написано, что миграций нет).

## 3. Файлы и кодировка

- Кодировка UTF-8 **без BOM**; переводы строк **CRLF** (так во всём
  репозитории) — не пересохранять файлы в LF.
- Отступ — 4 пробела (Python/HTML), 2 пробела (JS/CSS), длина строки ~88-100.
- Имена файлов — `snake_case.py`, шаблоны — `snake_case.html`,
  JS-блоки калькуляторов — `<slug>.js` (транслит через дефис).

## 4. Структура модуля

Новый раздел = папка `app/modules/<домен>/`:

```text
__init__.py      пустой
models.py        таблицы (импорт в app/main.py с # noqa: F401)
schemas.py       Pydantic-схемы + *_LABELS-справочники
service.py       бизнес-логика
routes.py        APIRouter (prefix внутри или при include_router)
templates/<домен>/*.html
static/js/<домен>.js
```

Роутер подключается в `app/main.py` одной строкой `app.include_router(...)`.
Порядок `include_router` влияет на разрешение путей (`/cases/...` и
`/api/v1/cases` — разные роутеры).

## 5. Шаблоны (Jinja2) и фронтенд

- Только классы из `app/static/css/styles.css`. Никаких inline-стилей,
  сторонних CSS-фреймворков, CDN и иконочных шрифтов.
- Иконки — inline SVG (Lucide-стиль, `stroke="currentColor"`, 20-21 px),
  общие — в `app/templates/_macros.html` (`icon_sort`, `status_warn`,
  `status_done`), не копировать SVG в шаблон.
- `{% block title %}` в шаблонах калькуляторов не пишется (заголовок даёт
  `base.html`).
- Контекст страницы задаёт `render()`: не добавлять в шаблоны расчёты,
  которые можно посчитать в роуте.
- Фрагменты для JS — `render_partial()`, без шапки и меню.
- JS — ES5: `var`, `function`, без `let/const`, стрелок, шаблонных строк;
  `fetch` и `<dialog>`/`showModal()` используются (они есть в целевых браузерах).
- После правки css/js — поднять `?v=N` в шаблоне, иначе браузер отдаст
  старый файл из кеша (статика с `?v=` кешируется на год).
- Формы с автоотправкой помечаются `data-autosubmit` (логика в `app.js`).
- Кнопки «Назад», возвращающие по истории браузера, помечаются `data-back`
  (`app.js`); `href` у них обязателен — запасной адрес для браузера без
  скрипта, открытия в новой вкладке, прямого входа и POST-редиректа на ту же
  страницу (когда путь в `document.referrer` совпадает с текущим).
  Пагинационные «Назад» (`?page=N-1`) `data-back` не получают.
- Подтверждения — **не** `window.confirm()`: в шаблоне раздела лежит свой
  `<dialog>` (например, `#backup-confirm`, `#template-confirm`, окна
  `tasks.js`/`templates_db.js`), а форма/кнопка несёт `data-confirm="текст"`;
  скрипт раздела перехватывает отправку, показывает окно и после «Да»
  отправляет форму. `app.js` подключён в `base.html` всегда, скрипты
  разделов — в `{% block scripts %}` конкретного шаблона.
- JS-файлов в `app/static/js/` — 18 (по одному на раздел/калькулятор плюс
  общие `app.js`, `sync.js`, `money-input.js`, `calc-core.js`).

## 6. Тесты

- `pytest.ini`: `testpaths = tests`, `asyncio_mode = auto`, `addopts = -q`.
- Фикстуры в `tests/conftest.py`: приложение поднимается целиком
  (`app.main.app`), БД подменяется на `<база>_test` (или `TEST_DATABASE_URL`),
  схема создаётся `Base.metadata.create_all`, таблицы чистятся `TRUNCATE`
  перед каждым тестом.
- Клиенты: `client` (вошёл как `Иванов Иван Иванович`, пароль `notary-2026`,
  роль admin) и `anon_client` (без сессии, `follow_redirects=False`).
- В тестах только синтетические данные; реальные ФИО клиентов не переносить.
- Новый тест — в существующий файл раздела (`test_cases.py`,
  `test_settings.py`, `test_inheritance_export.py`), без новых фикстур,
  если хватает имеющихся.
- Проверять и 200, и поведение: коды 303/400/404/409, содержимое разметки,
  сохранение параметров в ссылках.

## 7. Проверки перед отчётом (Windows, venv)

```powershell
# 1. Синтаксис Python
venv\Scripts\python.exe -m compileall -q app

# 2. Приложение собирается (импорт не падает)
venv\Scripts\python.exe -c "import app.main"

# 3. Синтаксис изменённых JS
node --check app\static\js\<файл>.js

# 4. Шаблоны разбираются Jinja2 (проверено 10.12.2026: 40 templates OK)
venv\Scripts\python.exe -c "import glob; from jinja2 import Environment, FileSystemLoader; env=Environment(loader=FileSystemLoader('app/templates')); names=[p[len('app/templates/'):].replace(chr(92),'/') for p in glob.glob('app/templates/**/*.html', recursive=True)]; [env.get_template(n) for n in names]; print(len(names), 'templates OK')"

# 5. Пробельные ошибки/конфликтные маркеры в диффе
git diff --check

# 6. Тесты
venv\Scripts\python.exe -m pytest -q      # ожидается 85+ зелёных

# 7. Страницы на временном сервере (порт 8010!)
venv\Scripts\python.exe scripts\check_pages.py --url http://127.0.0.1:8010
```

Ручная проверка: `start.bat 8010` (или uvicorn на 8010/8011), вход
администратором, обход изменённых страниц. Порт 8000 не занимать.
`check_pages.py` ходит только GET-ами и ничего в БД не меняет.

## 8. Git и документация

- Ветка `main` = `origin/main`. Коммиты, push, checkout, reset — **только по
  прямой просьбе** пользователя (по умолчанию работаем без git-операций).
- Untracked-файлы, которые не нужно коммитить: `REPORT.md`, `вид_до.jpg`,
  `вид_после.jpg`, а также `config/`, `backups/`, `.env`, `venv/`.
- Сообщения коммитов — русские, в изъявительном наклонении, одна строка +
  при необходимости тело с деталями.
- После каждой задачи: обновить `.cline/CHANGELOG_WORK.md` (запись),
  `memory-bank/activeContext.md` и `memory-bank/progress.md`; при изменении
  фактов — `.cline/PROJECT_MAP.md` и `.cline/ARCHITECTURE.md`.
- Реальные персональные данные в документацию, отчёты и коммиты не попадают.

## 9. Формат отчёта о работе

1. Что сделано (файлы + суть).
2. Что проверено (команды и результат: тесты, страницы, коды ответов).
3. Что осталось под вопросом/гипотезой.
4. Что НЕ трогалось (миграции, стили, зависимости) — если это важно.

