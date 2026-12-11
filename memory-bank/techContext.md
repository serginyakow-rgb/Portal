# Технический контекст

## Окружение разработки

- ОС Windows (`win32`), рабочий каталог `Portal/`, оболочка — PowerShell.
- Виртуальное окружение `venv/` в корне проекта (активируется в текущем
  терминале: приглашение `(venv)`).
- Файлы проекта в кодировке UTF-8; русские тексты. **Строки — CRLF**:
  при правках сохранять CRLF и UTF-8 без BOM (проверено для JS: счётчик CRLF
  равен числу строк, одиночных LF нет, BOM отсутствует).
- Сервер разработки обычно запущен на `http://127.0.0.1:8000`
  (`uvicorn app.main:app`). `run.bat` выводит лог в консоль; при ручных
  запусках логи пишем в `%TEMP%` — файлы `uvicorn.log`/`uvicorn.err` в корне
  остались от прежних запусков, причём `uvicorn.err` отслеживается git.

## Зависимости (`requirements.txt`, версии зафиксированы)

| Пакет | Версия |
| --- | --- |
| fastapi | 0.115.6 |
| uvicorn[standard] | 0.32.1 |
| SQLAlchemy | 2.0.36 |
| asyncpg | 0.30.0 |
| alembic | 1.14.0 |
| Jinja2 | 3.1.4 |
| pydantic | 2.10.4 |
| pydantic-settings | 2.7.0 |
| python-multipart | 0.0.20 |
| passlib | 1.7.4 |
| bcrypt | 4.0.1 |
| python-jose[cryptography] | 3.3.0 |
| python-dotenv | 1.0.1 |

Новых зависимостей не добавлять: набор продуман и зафиксирован правилами
каркаса. Клиентский код — ванильный ES5-совместимый JS (`var`, IIFE), без
сборщиков и CDN.

## Конфигурация

`.env` (в git не попадает, есть `.env.example`):

| Переменная | Назначение | По умолчанию |
| --- | --- | --- |
| `SECRET_KEY` | подпись JWT | `dev-secret-change-me` |
| `DATABASE_URL` | подключение к PostgreSQL | `postgresql+asyncpg://portal@127.0.0.1:5432/portal` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | жизнь токена | `480` |

## База данных

Один движок на весь портал — `app/core/database.py`, строка подключения
берётся из `DATABASE_URL` (`.env`):

| Сборка | `DATABASE_URL` | Схема |
| --- | --- | --- |
| сервер конторы | `postgresql+asyncpg://portal:…@127.0.0.1:5432/portal` | Alembic `upgrade head` в `lifespan` |
| desktop (`Portal.exe`) | та же строка в `.env` рядом с exe | Alembic `upgrade head` в `lifespan` |

Серверная база — переносная сборка PostgreSQL 17.5 в
`%LOCALAPPDATA%\PortalPostgreSQL` (`pgsql` — программа, `data` — кластер,
`pg.log` — журнал, `credentials.txt` — пароли ролей `postgres` и `portal`).
Служба не регистрируется: `run.bat`/`start.bat` поднимают сервер шагом «3b»
через `scripts\start_pg.bat`, останавливает `scripts\stop_pg.bat`. Кластер
создан с `-E UTF8 --locale=C`, поэтому порядок строк детерминированный;
сервер слушает только `127.0.0.1:5432`. Схема `notary_probate` (реестр
наследственных дел) создаётся миграцией `0002_probate_cases`; последняя
миграция реестра — `0006_case_folder` (папка наследственного дела на диске).

Сверка моделей со схемой — `python -m alembic check` (в `alembic/env.py`
включены `include_schemas=True` и фильтр `include_name`, иначе таблица
`notary_probate.cases` не видна инспектору и миграция считается «новой» на
каждом прогоне).

Файловых баз в проекте нет: SQLite, `aiosqlite`, WAL и `PRAGMA` удалены,
`Base.metadata.create_all` не вызывается — схему создаёт только Alembic.

## Как проверять изменения

Автотесты есть: `tests/` (pytest + pytest-asyncio, `pytest.ini` с
`asyncio_mode = auto`). Прогон идёт на отдельной базе PostgreSQL `<portal>_test`
(переопределяется `TEST_DATABASE_URL`): `conftest.py` сам создаёт её
(`CREATE DATABASE`), применяет миграции один раз за прогон и чистит таблицы
(`TRUNCATE … RESTART IDENTITY CASCADE`) перед каждым тестом, а фабрику сессий
middleware подменяет на тестовую. `pytest` — 19 тестов:
`python -m pytest -q`. Роли `portal` нужен атрибут `CREATEDB` (или заранее
созданная база в `TEST_DATABASE_URL`). Остальные проверки — одноразовые скрипты
во временной папке
(`C:\Users\<имя>\AppData\Local\Temp\`), которые не попадают в репозиторий:

- **Синтаксис JS**: `node --check app/static/js/<файл>.js`.
- **Синтаксис Python**: `python -m compileall -q app` — проверяет весь пакет
  разом (`py_compile` — для одного файла).
- **Шаблоны Jinja**: `Environment(loader=FileSystemLoader("app/templates"))`
  и `get_template()` по всем `*.html` — ловит синтаксис партиалов, которые
  не открываются напрямую.
- **Раздел «Резервное копирование»**: временный `uvicorn` на `:8011`,
  запущенный из временного каталога: в нём `app/static` и `app/templates` —
  junction-ссылки на проект (`cmd /c mklink /J`), `config/` пустой,
  `DATABASE_URL` указывает на временную базу PostgreSQL, `BACKUP_DIR` —
  временная папка. Рабочая база `portal`, `config/google_calendar/` и
  `backups/` при такой проверке не затрагиваются.
  Раздел Google отдельно проверяется скриптом с подменой
  `gcal.CONFIG_DIR`/`CREDENTIALS_PATH`/`TOKEN_PATH`/`ACCOUNT_PATH` на
  временные файлы.
- **Клиентский расчёт**: Node-скрипт с DOM-заглушкой, подгружающий реальный
  `app/static/js/<файл>.js` через `vm`/`require` после подстановки
  `document`/`localStorage`; сценарий «ввёл значение → нажал `input` →
  прочитал `textContent` выходных полей». Образцы такого теста уже
  использовались для `calculators.js`, `udostoverenie-dkp.js`,
  `udostoverenie-dareniya.js`.
- **Страница целиком**: Python-скрипт без сторонних библиотек
  (`urllib.request`) с cookie `portal_token`, полученным из
  `app.core.security.create_access_token`, проверяющий код ответа, наличие
  `id` элементов, подписей и подключённых скриптов. Пользователи читаются
  из PostgreSQL (`users.is_active = true`) через `asyncpg`/`psql`
  для получения `id` и `role`.
- **Проверка формулы в исходнике**: сравнение строк файла
  (`source.includes(...)`) — дешёвый способ убедиться, что старые константы
  удалены.
- **Вёрстка без сервера**: локальный HTML-снимок нужной разметки с
  `<link rel="stylesheet" href="file:///…/app/static/css/styles.css">`,
  открыть в headless Chrome и вывести метрики через
  `getComputedStyle(el, "::after")` (`content`, `fontSize`, `color`,
  `paddingRight`) и `getBoundingClientRect()`. Так проверялся знак «₽»:
  авторизация и запущенный сервер не нужны, стили берутся из рабочей копии.

## Готовые скрипты проверок (лежат вне репозитория)

Одноразовые проверки калькуляторов и раздела «Задачи»; лежат
во временной папке и в git не попадают — могут быть удалены системой, тогда их
проще написать заново по образцу:

| Скрипт | Что делает | Запуск |
| --- | --- | --- |
| `%TEMP%\test_kuplya_prodazha.js` | DOM-заглушка для `calculators.js`: 122 проверки сценариев и границ | `node %TEMP%\test_kuplya_prodazha.js app\static\js\calculators.js` |
| `%TEMP%\test_udostoverenie_dareniya.js` | то же для `udostoverenie-dareniya.js`: 74 проверки (границы 300 ₽ / 20 000 ₽, деление вдвое для родственников, стоимость доли) | `node %TEMP%\test_udostoverenie_dareniya.js app\static\js\udostoverenie-dareniya.js` |
| `%TEMP%\http_check_kuplya.py` | живой сервер: 29 проверок страницы, разметки, скриптов и соседних страниц | `python %TEMP%\http_check_kuplya.py` (отчёт — `%TEMP%\http_check_kuplya_out.txt`) |
| `%TEMP%\http_check_dareniya.py` | живой сервер: 41 проверка страницы дарения — разметка, поля, порядок расчёта, отсутствие лишней подписи карточки | `python %TEMP%\http_check_dareniya.py` (отчёт — `%TEMP%\http_check_dareniya_out.txt`) |
| `%TEMP%\css_http_check.py` | живой сервер: 25 проверок CSS и страниц — `.calc__out` без вертикального центрирования, `flex-start`, сохранённые padding/gap и горизонтальное выравнивание | `python %TEMP%\css_http_check.py` (отчёт — `%TEMP%\css_http_check_out.txt`) |
| `%TEMP%\make_calc_probe.py` | сохраняет четыре страницы калькуляторов с измерительным скриптом в `%TEMP%\calc_<имя>.html` для проверки вёрстки в браузере | `python %TEMP%\make_calc_probe.py`, затем headless Chrome |
| `%TEMP%\test_sync.js` | DOM-заглушка для `sync.js`: 20 проверок — опрос версии, подмена фрагмента, возврат прокрутки, паузы при открытом окне, перетаскивании и скрытой вкладке, редирект на вход, сетевая ошибка | `node %TEMP%\test_sync.js app\static\js\sync.js` |

Проверки доски «Задачи» (25.10.2026) шли скриптом
`%TEMP%\check_tasks_done_sort.py` — 28 живых HTTP-проверок: подсветка срока
снята только в столбце `done`, порядок столбца после переноса совпадает
с `list_board`, `data-task-due` есть в разметке, чужой id даёт `404`.
Нужен временный uvicorn на `127.0.0.1:8011` и копия базы
`%TEMP%\portal_check.db`. После прогона скрипт удалён; при повторе он
собирается по тому же образцу (Cookie `portal_token` — через
`create_access_token`, запросы — `urllib` к `:8011`).

Проверки синхронизации доски (31.10.2026) шли скриптом
`%TEMP%\portal_sync_check.py` — 85 живых HTTP-проверок на временной базе
`%TEMP%\portal_sync_check.db` и сервере `127.0.0.1:8010`: версия страницы равна
версии `/tasks/state`, фрагмент без `<html>` и с `X-Section-Version`, создание
карточки и каждый перенос меняют версию, смена цвета метки сотрудника меняет
версию, оба адреса без сессии отдают `303`.
Скрипт сам поднимает uvicorn с `DATABASE_URL` на временную базу PostgreSQL,
входит двумя сотрудниками через `POST /auth/login` и гасит сервер; рабочую
базу `portal` не трогает.
После прогона скрипт удалён — при повторе собирается по тому же образцу.

Первый аргумент Node-тестов — путь к проверяемому скрипту; без него
`readFileSync(undefined)` падает с `ERR_INVALID_ARG_TYPE`.

Последний прогон (17.10.2026, после правки расчёта дарения и выравнивания
`.calc__out`): `node --check` по всем шести скриптам — без ошибок;
`test_kuplya_prodazha.js` — «проверок: 122, провалов: 0»;
`test_udostoverenie_dareniya.js` — «проверок: 74, провалов: 0»;
`http_check_dareniya.py` — «проверок: 41, провалов: 0»;
`http_check_kuplya.py` — «проверок: 29, провалов: 0»;
`css_http_check.py` — «проверок: 25, провалов: 0» (сервер отдаёт `.calc__out`
с `justify-content: flex-start`, вертикального центрирования не осталось).
Проверено на запущенном сервере: `GET /static/js/udostoverenie-dareniya.js`
→ 200, в тексте есть `FEDERAL_MIN`, `FEDERAL_MAX`, `FEDERAL_RATE`,
`CLOSE_DIVISOR`, `federalBase`, старых `*_COEFFICIENT` нет. Для HTTP-проверки
сервер должен быть запущен (`uvicorn app.main:app`, порт 8000); Cookie
`portal_token` скрипт получает сам через `create_access_token`.

### Проверка вёрстки в реальном браузере

Скрипт `%TEMP%\make_calc_probe.py` сохраняет четыре страницы раздела
(`/calculators/udostoverenie-dareniya`, `/calculators/udostoverenie-dkp`,
`/calculators/kuplya-prodazha`, `/calculators/gosposhlina`) вместе с их
стилями; страницы открываются в headless Chrome (`--headless=new
--window-size=1600,1200 --dump-dom`) и измеряются через
`getBoundingClientRect()`: сравниваются `top` подписи первого показателя
`.calc__out .label` и подписи первого поля `.calc__form .label`. Результат
17.10.2026 — разница **0.00 px** на всех четырёх страницах,
`getComputedStyle(.calc__out).justifyContent` = `flex-start`. Браузер:
`C:\Program Files\Google\Chrome\Application\chrome.exe` (единственная
установленная копия; x86 и пользовательская отсутствуют).

Проверка вёрстки «Расчет и сдача» (17.10.2026) тем же способом: страница
сохранена из авторизованной сессии в `%TEMP%\calc_probe.html`, в `<head>`
добавлен `<base href="http://127.0.0.1:8011/">`, чтобы стили и скрипты
подгружались с сервера; измерения `getBoundingClientRect()` дали два столбца
340/340, 15 полей 303×44, «Итого» 302×44, шаг строк 52;
`document.documentElement.scrollWidth` = `clientWidth` (горизонтальной
прокрутки нет). Это замер первой версии — из 15 полей и одного «Итого».

После сокращения до 12 полей и появления трёх полей вывода знак «₽» проверен
без сервера: снимок правого столбца с `<link>` на рабочую копию
`app/static/css/styles.css`, headless Chrome, метрики `::after` — `content`
«₽», 28px, «Итого» `rgb(240, 120, 90)` (= `--warning`), остальные
`rgb(51, 51, 51)` (= `--text`), `padding-right` поля 34px, высота поля 59px.
Первый прогон показал дефект (input уезжал в третью строку сетки, знак
оказывался над полем) — исправлен `grid-area: 2 / 1` у input.

## Состояние окружения на 06.12.2026

- Портал работает на `127.0.0.1:8000` с **PostgreSQL** (переносная сборка 17.5
  в `%LOCALAPPDATA%\PortalPostgreSQL`, порт 5432): `.env` содержит
  `DATABASE_URL=postgresql+asyncpg://portal:…@127.0.0.1:5432/portal`.
  Запуск — `run.bat` (шаг «3b» сам поднимает сервер базы) или вручную
  `python -m uvicorn app.main:app --host 0.0.0.0 --port 8000`.
- Проверено 06.12.2026: `pytest` — 19 тестов зелёные;
  `python -m alembic current` → `0002_probate_cases (head)`;
  `python -m alembic check` → «No new upgrade operations detected»;
  `python scripts/check_pages.py` — все 9 адресов 200; данные перенесены
  (разделы 9, теги 66, заготовки 74, связи 152, сотрудники 4, задачи 40,
  контакты 21, дел 0).
- venv — Python 3.12.0; для `node --check` и DOM-тестов доступен
  Node.js v24.21.0. Браузер для проверок вёрстки —
  `C:\Program Files\Google\Chrome\Application\chrome.exe`.

## Состояние окружения на 25.10.2026 (историческое)

- Портал тогда **не был запущен**: `GET http://127.0.0.1:8000/auth/login`
  ответа не даёт (соединение отклонено). Запуск при необходимости —
  `python -m uvicorn app.main:app --host 0.0.0.0 --port 8000` из корня проекта;
  вход <http://127.0.0.1:8000/auth/login>, из локальной сети — по адресу
  машины (например, `http://192.168.1.71:8000/auth/login`). Логи пишем
  в `%TEMP%` (`portal_uvicorn.log` / `portal_uvicorn.err`), а не в файлы
  репозитория.
- Проверки правок доски «Задачи» (25.10.2026) шли на отдельном временном
  сервере `127.0.0.1:8011` с временной базой PostgreSQL: рабочий
  порт 8000 не занимали, рабочую базу `portal` не трогали. После прогона
  (28/28) временный процесс остановлен.
- Активен `venv` (Python 3.12.0); для `node --check` и DOM-тестов доступен
  Node.js v24.21.0. Браузер для проверок вёрстки —
  `C:\Program Files\Google\Chrome\Application\chrome.exe`.
- Git: HEAD — `b6b41b4` («Документация: справочник «Контакты», подбор
  контакта и настольная сборка»), ветка `main` и `origin/main` совпадают,
  рабочее дерево чистое (проверено 01.11.2026 после отправки `5f8c605`,
  `c34f60e`, `b6b41b4`); `memory-bank/` отслеживается git с коммита `d62e656`.
  Каталог `desktop/` в индексе без сборки: `desktop/dist/`, `desktop/build/`,
  `desktop/output/` и `desktop/portal.ico` выведены правилами `.gitignore`;
  подробности — `activeContext.md`, раздел «Состояние репозитория».
- Отправка выполнена через Git Credential Manager (helper `manager`), логин
  `serginyakow-rgb`; force-push не использовался, история линейная.

## Известный мусор

- `app/static/_probe.html` — диагностическая страница (layout probe) для
  измерений вёрстки в iframe через хеш-параметры (`#url=…&rows=…&scroll=…`).
  Частью портала не является, роутов нет. Выведена из git коммитом `936e469`
  и удалена с диска; правило `app/static/_probe.html` в `.gitignore` осталось,
  чтобы файл не вернулся в индекс.
- `uvicorn.err` и `uvicorn.log` в корне — вывод ручных запусков сервера.
  В индексе их нет (выведены коммитом `936e469`), `.gitignore` содержит
  `*.log` и `*.err`; на диске файлы остаются и правкам не мешают. Логи
  проверочных запусков пишем в `%TEMP%`.
- Прежние логи и скрипты проверок (`%TEMP%\portal_uvicorn.*`,
  `%TEMP%\calc_server.*`, `%TEMP%\check_tasks_done_sort.py`) — вне
  репозитория, их можно удалять в любой момент.
