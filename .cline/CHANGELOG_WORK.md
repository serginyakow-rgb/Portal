# CHANGELOG_WORK — журнал работ по порталу

Формат: `## дата — задача`, ниже — что сделано (с файлами) и проверки. Новые
записи сверху. Последний коммит — `23c1b6e` (22.12.2026, ветка `main`) —
полная проверка портала после выпуска 1.4.6 (382 теста: 376 passed,
6 skipped, 0 failed; `check_pages` 13/13; обход 28 страниц и 5 API — 200;
схема, шаблоны и статика чисто); ранее `9812a90` — установщик 1.4.6
(`CardTemplateInput.validate_checks` возвращает очищенный список, версия
1.4.6), тег `v1.4.6`; ранее `358006e` — сборка установщика на
другом компьютере (`desktop/pgsql/` в `.gitignore`, требования к машине сборки
в `README.md`), `2b776c0` — на GitHub
отправлены установщики 1.4.4 и 1.4.5 (`STORAGE_DIR` по записям базы,
`.env` в UTF-8 без BOM, файл архива ищется по имени в хранилище; кластер без
`credentials.txt` принимается сам, порт из настроек кластера), правила выпуска
релиза в `README.md`, журнал работ и память проекта; тег `v1.4.5`, релиз
«Portal 1.4.5 — установщик для Windows» с вложением `Portal-Setup-1.4.5.exe`;
ранее — `74cd168` (установщик 1.4.3: библиотеки Visual C++ 2015–2022
кладутся в `pgsql\bin` — `initdb` больше не падает с 0xC0000135, `alembic.ini`
без кириллицы, `.env` с `CHANGE-ME` лечится по `credentials.txt`,
`tests/test_launcher_env.py`, изоляция `mail.env` в `tests/conftest.py`),
`58933c1` (инструкции для сотрудников:
`docs/user_instruction.html` — 11 разделов и приложение, 23 рисунка в
`docs/img/guide/`, `docs/setup_instruction.html` — 5 рисунков в
`docs/img/setup/`, ссылки в `README.md`), `480d2f7` (окно выбора
файла открывается с владельцем — окном переднего плана, не уходит под окно
браузера; установщик пересобран — `Portal-Setup-1.4.2.exe`), `0c782b1`
(установщик 1.4.1: `.env`
прошлой версии со строкой SQLite заменяется на PostgreSQL, `Portal.exe` до
старта сервера показывает причину вместо «No module named 'aiosqlite'»),
`50fb63b` (настольная сборка 1.4.0 — установщик ставит портативный
PostgreSQL 17 «под ключ»: кластер, роль и база `portal`,
`credentials.txt`, `.env`; `Portal.exe` сам
поднимает кластер и показывает причину отказа), `3acf0d0` (один фильтр
«Выписка после регистрации» для старого и
нового форматов в HTML и API, миграция `0013`), `c3864ac` (свои правила
архива у нового формата выписки после регистрации — уведомления удалить,
комплекты переименовать по ФИО заявителя; правила столбцов «На очереди» и
исполнителя в «Задачах», `tests/test_tasks.py`; из карточки ответа
Росреестра убран блок «Файлы архива», списки ссылок PDF под таблицей и
карточкой скрыты обёрткой `hidden`), `9158b3e` (общий блок «Обработка
ответов» в настройках,
окно со списком PDF у кнопки «Просмотр документа», перебор XML в архиве и
переименование выписки после регистрации, встречный импорт — предупреждение
вместо дублирования (общий advisory-lock почты и загрузки ZIP/XML), очистка
раздела (`scripts/clear_rosreestr.py`, `clear_rr.bat`)), `fe6bcb6`
(18.12.2026: один проход проверки почты и отпечатки в
`rosreestr_response_hashes`, адрес без ориентира, короткие имена при
скачивании, миграции `0010`–`0012`), `1d038d7` (выбор ключа Google
Календаря окном Windows), `50d139a` (переход в карточку дела из «Ответов из
Росреестра»), `b39d00a` (окно проводника поверх остальных окон и выписки
после регистрации двух форматов; `test_zip.txt` — эталон на машине портала,
в репозиторий не входит).
Подробности за октябрь–ноябрь — в архиве (ссылки
в конце файла), декабрьская хроника — в `memory-bank/archive/progress-2026-12.md`.

## 22.12.2026 — полная проверка портала после выпуска 1.4.6: тесты, живой сервер, схема, шаблоны, статика

Код и настройки не менялись — только прогон проверок (read-only, рабочая база
только читалась).

Проверки:
- `venv\Scripts\python.exe -m pytest -o addopts= -q -rs --tb=short` (полный
  `tests/`, тестовая база): `382 tests collected` → 376 passed, 6 skipped,
  0 failed; `.pytest_cache\v\cache\lastfailed` — `{}`, в выводе нет `F`/`E`.
  Пропуски — только тесты на реальных архивах выписок из Росреестра
  (`tests/test_rosreestr.py`, папок `Test/` и `test-zip/` на машине нет).
  Из предупреждений — лишь `DeprecationWarning` `python-jose`
  (`datetime.utcnow()`).
- `scripts/check_pages.py --url http://127.0.0.1:8000` (рабочий uvicorn,
  рабочая база): 13 адресов, все 200, медианы 6,8–33,7 мс.
- Дополнительный read-only обход 28 адресов (GET с токеном администратора,
  временный скрипт вне репозитория) — все 200, `Traceback` в ответах нет:
  `/`, `/docs`, `/openapi.json`, `/rosreestr/`, `/settings`,
  `/settings/backup`, `/settings/card-templates`, `/settings/google-calendar`,
  `/settings/inheritance-tariff`, `/settings/users`, `/cases/new`,
  `/cases/222`, `/cases/222/edit`, `/rosreestr/1458`,
  `/templates-db/search`, `/templates-db/blocks/new`,
  `/templates-db/sections/new`, `/tasks/create`, 9 калькуляторов; JSON-API —
  `/api/v1/cases`, `/api/v1/rosreestr`, `/settings/backup/files`,
  `/tasks/state`, `/templates-db/blocks/more`.
- `alembic current` → `0013_rosreestr_after_reg_title (head)`; `alembic check`
  → «No new upgrade operations detected».
- `python -m compileall -q app alembic scripts desktop tests` — 0 ошибок;
  Jinja2 — 44 шаблона компилируются; `node --check` (node v26.13.0) —
  21 JS-файл OK; `git diff --check` — чисто.
- Рабочая база (только `count(*)`): пользователи 5, `notary_probate.cases`
  245, `rosreestr_responses` 201, `rosreestr_response_hashes` 350, задачи 40,
  контакты 21, `card_templates` 7, `inheritance_tariffs` 8,
  `notary_probate.properties` 14.
- Сборка на месте: `desktop\output\Portal-Setup-1.4.6.exe` — 64 048 596 Б,
  22.12.2026 22:15:16, SHA-256
  `7228C49200DCC5D2614EFCDD54FE68963335096C01529878CF077CAAFC014A61`.
- Намеренно не запускалось: синхронизация почты (IMAP) и Google Календарь
  (внешние сервисы, побочные эффекты; покрыто тестами с заглушками), запись
  в рабочую базу (покрыто тестами на тестовой базе), повторный запуск
  установленного `Portal.exe` 1.4.6 (проверен при сборке; рабочий сервер на
  8000 не трогался).
- Мелочь: `.cline/PROJECT_MAP.md` всё ещё пишет «112 тестов» (по факту 382) —
  не правилось.

## 22.12.2026 — установщик 1.4.6: валидатор пунктов шаблона карточки, сборка на этой машине

- `app/modules/settings/schemas.py`: `CardTemplateInput.validate_checks` —
  добавлен `return cleaned` (валидатор возвращал `None`, и форма «Добавить
  шаблон» с отмеченными пунктами проверки отклонялась Pydantic).
- Версия 1.4.6: `desktop/portal.iss` (`#define AppVersion "1.4.6"`),
  `desktop/build.py` (docstring и `--version` по умолчанию), `README.md`
  (заголовок «Установщик для Windows (`Portal-Setup-1.4.6.exe`)» и пример
  сборки), `PROJECT_MAP.md` (версия по умолчанию и выпуск 1.4.6).

Проверки:
- Сборка: `venv\Scripts\python.exe desktop\build.py` → `Portal.exe`
  15 310 559 Б (22.12.2026 22:13:39), `ISCC /DAppVersion=1.4.6
  /DPgDir=…\PortalPostgreSQL\pgsql /DVcDir=…\desktop\build\vcredist` →
  `Successful compile (88,531 sec)`, `desktop\output\Portal-Setup-1.4.6.exe`
  — 64 048 596 Б, 22.12.2026 22:15:16, ProductVersion 1.4.6, SHA-256
  `7228C49200DCC5D2614EFCDD54FE68963335096C01529878CF077CAAFC014A61`.
- Установка поверх на этой машине (`/VERYSILENT`, кластер 5432, журнал
  `%TEMP%\portal-setup-1.4.6.log`): в журнале — «pg_ctl start»,
  «В …\NotaryPortal\.env прописан каталог архивов:
  C:\Users\azaza\.cline\data\workspaces\chat\Portal\config\rosreestr»,
  «Файл настроек уже есть … — не меняю»; `.env` — 359 Б, 7 CRLF, без BOM,
  `STORAGE_DIR` — абсолютный путь из базы.
- Запуск установленного `Portal.exe` (порт 8001 — 8000 занят рабочим
  сервером): `/auth/login` → 200 (5375 Б), `/` и `/dashboard` → 303.
- `py_compile desktop/build.py` — чисто, `git diff --check` — чисто.

## 22.12.2026 — сборка установщика на другом компьютере: `desktop/pgsql/` в `.gitignore`, требования к машине сборки в README

Вопрос: можно ли собрать установщик на другом компьютере, не привязан ли он к
путям машины сборки. Проверено по коду: пути машины сборки в установщик не
попадают — `{#PgDir}` и `{#VcDir}` используются только в `Source:`
(компиляция), в `[Code]` и `launcher.py` — `{app}`, `{localappdata}`, `{tmp}`
и папка `Portal.exe`. Нужны 64-битный Python с `venv`, PostgreSQL 17, «Visual
C++ Redistributable 2015-2022 (x64)» и Inno Setup 6.3+ (`portal.iss` без BOM;
на 6.0–6.2 читается как ANSI). Найдена дыра: `desktop/pgsql` не был в
`.gitignore` — дистрибутив PostgreSQL (~130 МБ, `bin`/`lib`/`share`),
положенный туда для сборки, попал бы в публичный репозиторий.

- `.gitignore`: `desktop/pgsql/` — дистрибутив PostgreSQL для сборки.
- `README.md`, «Сборка установщика»: абзац «Сборка не привязана к компьютеру» —
  что нужно на другой машине и почему размер и SHA-256 сборок различаются.

Проверки: `git check-ignore -v desktop/pgsql/initdb.exe` — игнорируется; код
установщика не менялся, сборка не запускалась.

## 22.12.2026 — установщик 1.4.5: каталог архивов ответов Росреестра (`STORAGE_DIR`) по записям базы, файл ищется по имени внутри хранилища, `.env` пишется в UTF-8

Наблюдение: на компьютере, где база заведена в папке репозитория
(`config\rosreestr`, в `stored_path` — абсолютные пути), установленный портал с
`.env` установщика (`STORAGE_DIR=config/rosreestr` относительно папки
`NotaryPortal`) архивов не находил: в списке ответов и в карточке пропадала
кнопка «Просмотр документа», хотя скачивание архива работало.

- `app/services/rosreestr_files.py` — `resolve_path`: если записанный в базе
  путь вне `STORAGE_DIR` или файла там нет, файл ищется по имени внутри
  `STORAGE_DIR` (имена на диске — случайные UUID, совпадение имени и есть тот
  же архив); найденное всё равно проверяется на вложенность в `STORAGE_DIR`.
  `remove_file` и `copy_to_case_folder` работают через `resolve_path`, поэтому
  удаление стирает только копию из хранилища, файл с тем же именем в чужой
  папке не трогается.
- `tests/test_rosreestr.py`:
  `test_resolve_path_finds_archive_by_name_in_storage`,
  `test_remove_file_by_name_touches_only_storage_copy`,
  `test_html_preview_button_when_stored_path_from_another_folder` (список,
  `/files/archive-pdf` и карточка при «чужом» `stored_path`).
- `desktop/portal.iss` (`#define AppVersion "1.4.5"`):
  - `StorageDirFromDb(порт, пароль)` — `psql -X -w -q -t -A -f` с
    `SET client_encoding TO 'UTF8'` читает `stored_path` из
    `notary_probate.rosreestr_responses` (свежие по `id DESC`), вывод
    раскодируется `Utf8Decode` (в путях кириллица — имя пользователя), берётся
    первый существующий файл вида `C:\…`, результатом — его папка;
  - `UpdateStorageDirInEnv(файл, каталог)` — построчно правит существующий
    `.env`: относительный `STORAGE_DIR=` заменяется найденным каталогом,
    абсолютный `STORAGE_DIR` (задан руками) и `.env` с базой на другом
    компьютере не трогаются, без строки `STORAGE_DIR=` она дописывается; файл
    не ASCII (комментарии лаунчера) — возвращает False, и `.env` переписывает
    `WriteEnvFile` с сохранением `SECRET_KEY`;
  - `SaveTextUtf8` (`SaveStringsToUTF8FileWithoutBOM`) — `.env` пишется в UTF-8
    без BOM: `SaveStringToFile` пишет в кодировке локали, и русский путь в
    `STORAGE_DIR` ломал файл для pydantic (для ASCII байты те же: 357 Б,
    7 строк CRLF, без BOM);
  - `InitDatabase` (существующий кластер): после пароля из `credentials.txt` —
    `PgReloadOrStart` (после `StopPostgres` в `ssInstall` сервер бывает
    остановлен) и `StorageDirFromDb`; найденный каталог уходит в
    `WriteEnvFile(…, Force, StorageDir)` и в `UpdateStorageDirInEnv`. Свежая
    база получает `config/rosreestr`, как раньше.
- `desktop/build.py`: версия по умолчанию 1.4.5 (docstring и `--version`).
  Документация: `README.md` (раздел установщика — абзац про `STORAGE_DIR`,
  пример сборки; новый раздел «Выпуск релиза на GitHub» — порядок выпуска:
  версия → сборка → проверка установкой → коммит → тег `v<версия>` → релиз
  с вложением `Portal-Setup-<версия>.exe` → хеш и тег в память),
  `PROJECT_MAP.md` (выпуск 1.4.5 и правило выкладки через GitHub Releases),
  `docs/setup_instruction.html` (врезка про 1.4.5),
  `docs/modules/rosreestr.md` (абзац «Где лежат архивы»),
  `memory-bank/activeContext.md`.

Проверки:
- `pytest tests/test_rosreestr.py` — 152 теста (6 пропусков — архивы `Test`),
  все зелёные; `tests/test_file_preview.py`, `tests/test_clear_rosreestr.py`,
  `tests/test_rosreestr_fingerprint.py` — зелёные. База для тестов —
  `DATABASE_URL` с паролем из `credentials.txt` (порт 5433): в проектном `.env`
  пароль устарел.
- Сборка: `venv\Scripts\python.exe desktop\build.py` → `Portal.exe` 15 333 993 Б,
  `ISCC /DAppVersion=1.4.5 …` → `desktop\output\Portal-Setup-1.4.5.exe`
  (64 551 789 Б, 22.12.2026 11:24:18), `[Code]` скомпилировался.
- Установка поверх на этой машине (`/VERYSILENT`, кластер 5433, `.env` с
  относительным `STORAGE_DIR=config/rosreestr` — как после 1.4.4): в журнале —
  «pg_ctl start», «Каталог архивов ответов по базе:
  C:\Users\iRU\.cline\data\workspaces\chat\Portal\config\rosreestr»,
  «В …\.env прописан каталог архивов…», «Файл настроек уже есть … — не меняю»;
  `.env` — 357 Б, без BOM, 7 CRLF, `SECRET_KEY` и строка подключения не
  изменились.
- Запуск установленного `Portal.exe`: порт 8000, `/rosreestr/` → 200 (16 строк),
  65 ссылок `/files/archive-pdf?token=`, первая отдаёт 200 `application/pdf`
  359 232 Б (`%PDF-`), в карточке ответа кнопка-глаз есть. (Запуск из оболочки
  агента сначала упал с `InvalidPasswordError`: в оболочке висела устаревшая
  `DATABASE_URL` из прошлой сессии, она перекрывает `.env`; в системе
  переменной нет — `[Environment]::GetEnvironmentVariable('DATABASE_URL', 'User'/
  'Machine')` пусты, ярлык из «Пуск» её не наследует.)

## 22.12.2026 — установщик 1.4.4: кластер без `credentials.txt` принимается сам, порт берётся из настроек кластера, параметры доступа не перезаписываются

Жалоба: установка `Portal-Setup-1.4.3.exe` (и установка поверх) запускает
портал, а он сразу падает окном «Не указан пароль PostgreSQL: замените
CHANGE-ME в DATABASE_URL на пароль роли portal». Причина: кластер на этой
машине заведён вручную по README (суперпользователь `portal`, порт **5433**,
`credentials.txt` не ведётся). Установщик на существующем кластере
(`data\PG_VERSION`) брал пароль только из `credentials.txt`, при пустом
пароле `WriteEnvFile` молча выходил (одна строка `Log`, пользователю не
видна), затем лаунчер писал `.env` с заглушкой `CHANGE-ME` и портом **5432**
(константа `PG_PORT`) — пароль и порт оба неверные.

- `desktop/portal.iss` (AppVersion 1.4.4):
  - `PortFromConfFile(ConfFile)` и `ClusterPort()` — порт кластера из
    `postgresql.auto.conf`, затем `postgresql.conf` (кавычки, комментарии,
    только цифры; по умолчанию 5432). `WriteEnvFile` пишет `DATABASE_URL` с
    `ClusterPort()`, а не с `PG_PORT` — у кластера по README это 5433;
  - `AdoptExistingCluster()` — кластер есть, а пароль роли `portal` неизвестен:
    в `pg_hba.conf` первыми строками добавляется блок `trust` для 127.0.0.1 и
    ::1 с меткой `TRUST_MARK = 'portal-installer'`, `PgReloadOrStart()`
    перечитывает конфигурацию (остановленный сервер поднимает `pg_ctl start`),
    `PsqlRun()` выполняет SQL через `psql -X -w -f <временный файл>`
    ролью-суперпользователем кластера (`postgres`, затем `portal`):
    `ALTER ROLE portal LOGIN CREATEDB PASSWORD` → при неудаче
    `CREATE ROLE portal …` → `CREATE DATABASE portal` → проверка `SELECT 1`
    ролью `portal`; затем `pg_hba.conf` возвращается в исходном виде
    (`StripInstallerTrust()` убирает и блок прерванной прошлой установки),
    сервер снова получает `reload`, пароль пишется в `credentials.txt`;
  - `SavePortalPassword()` — `credentials.txt` как реестр параметров доступа:
    строку `portal=…` не перезаписывает, недостающую дописывает, сохраняя
    `postgres=…` и комментарии; при обновлении версии пароль не меняется;
  - `ReplacePasswordInEnv()` — если пароль роли всё же изменён, а `.env`
    рабочий (без `CHANGE-ME`), в нём меняется только пароль в
    `DATABASE_URL` (ASCII-файл; `SECRET_KEY`, `PORTAL_PORT`, правки руками
    сохраняются). Файл с не-ASCII текстом (русские комментарии лаунчера в
    UTF-8) построчно не пересобирается — пишется заново, но `SECRET_KEY`
    сохраняется (`SecretKeyFromEnv()`, 32+ символа `0-9a-f`); теперь ключ
    сохраняется и при починке `.env` с `CHANGE-ME`/SQLite-строкой. Строка
    подключения не к этому компьютеру (хост после `@` — не `127.0.0.1` и не
    `localhost`) не трогается вовсе, и `.env` тогда тоже не переписывается;
  - `WriteEnvFile(PortalPw, Force)` — новый параметр `Force`; при отказе
    `AdoptExistingCluster` показывается окно с причиной, путями к
    `pg_ctl.out`/`psql.out` и готовой строкой `DATABASE_URL` (раньше —
    только `Log`, и портал падал с «Не указан пароль PostgreSQL»);
  - `StripInstallerTrust()`/`ReplacePasswordInEnv()`/`SecretKeyFromEnv()`:
    строки режутся только по `#10` (`#13` из CRLF отбрасывается), и
    синтетический последний проход не добавляет пустую строку — иначе
    `pg_hba.conf` получал по пустой строке после каждой строки.
- `desktop/build.py`: версия по умолчанию — 1.4.4 (docstring и `--version`).
- Документация: `README.md` (раздел «Установщик»: приём кластера без
  `credentials.txt`, порт из настроек кластера, `credentials.txt` только
  дополняется, рабочий `.env` не перезаписывается, `Portal-Setup-1.4.4.exe`),
  `PROJECT_MAP.md` (раздел о `[Code]`: новые функции, правило «параметры
  доступа установщик только читает»), `docs/setup_instruction.html`
  (врезка про 1.4.4), `memory-bank/activeContext.md`.

Проверки (эта машина: кластер 5433 без `credentials.txt`, установка 1.4.3
поверх, `Portal.exe` падал с окном про CHANGE-ME):

- `py_compile desktop/build.py` — OK; `pytest tests/test_launcher_env.py` —
  8 passed (лаунчер не менялся). Ошибки компиляции Inno по ходу: строка
  `[Code]`, начинающаяся с `#` или `[` (`#13#10` и список `Format` перенесены
  на строку выше), переменная с именем `Out` (зарезервировано) — исправлено.
- Сборка: `venv\Scripts\python.exe desktop\build.py --version 1.4.4
  --install-inno` (PyInstaller — `Portal.exe` 15 333 532 Б, 10:34:52; ISCC —
  `Successful compile (45,969 sec)` последней сборки), итог
  `desktop\output\Portal-Setup-1.4.4.exe` — 64 538 870 Б, 22.12.2026 10:57:26.
- Тихая установка поверх рабочей (несколько прогонов, журналы
  `desktop\output\install-*.log`, затем удалены):
  1) кластер без `credentials.txt` → «порт 5433», `pg_ctl start`,
     `credentials.txt` записан, «Кластер принят … порт 5433», `.env` записан с
     `...portal:<пароль>@127.0.0.1:5433/portal`; на первом прогоне
     `pg_hba.conf` получил лишние пустые строки (исправлено, см. выше);
  2) повтор с исправлением: `pg_hba.conf` после установки **совпадает
     байт-в-байт** с исходным (SHA-256 `EF22BB95…41EABF`, 122 строки), блок
     `trust` в файле не остаётся;
  3) `credentials.txt` есть → пароль не меняется, `.env` не переписывается
     («Файл настроек уже есть … не меняю»), `pg_hba.conf` не меняется;
  4) `.env` ASCII без `credentials.txt` → «заменён пароль в строке
     DATABASE_URL», `SECRET_KEY` прежний, пароль совпал с `credentials.txt`;
  5) `.env` с русским комментарием (UTF-8) без `credentials.txt` →
     «есть не-ASCII текст — правлю не построчно, а файлом», `.env` записан
     заново, `SECRET_KEY` сохранён, пароль совпал;
  6) `.env` с `DATABASE_URL` на `10.0.0.5:5432` без `credentials.txt` →
     «база на другом компьютере — пароль в .env не меняю», `.env` не изменился
     (тот же SHA-256), пароль роли и `credentials.txt` при этом обновлены;
  7) возврат к рабочему состоянию (`.env` на `127.0.0.1:5433`) — пароль в
     строке заменён, `SECRET_KEY` прежний, `pg_hba.conf` байт-в-байт.
- Живой запуск установленного портала (`Portal.exe --no-browser`):
  `uvicorn` на `0.0.0.0:8001` (8000 держит сервер разработки),
  «Портал слушает http://127.0.0.1:8001», `/auth/login` → 200 (5375 Б),
  ошибок в `portal-desktop.log` нет. Первые запуски падали с
  `password authentication failed for user "portal"` — в окружении терминала
  VS Code задана переменная `DATABASE_URL` со старым паролем, и она
  перекрывает `.env` (в реестре User/Machine её нет); с чистым окружением
  портал поднимается.
- Побочный эффект: пароль роли `portal` в кластере заменён на новый из
  `%LOCALAPPDATA%\PortalPostgreSQL\credentials.txt` (сейчас
  `portal=866cbudd2an3z2yjb74uejms`) — строку `DATABASE_URL` в **проектном**
  `.env` (разработка и тесты на этом же кластере) нужно обновить руками: в
  репозитории `.env` только читаем. Установленный портал после последней
  проверки запущен и отвечает на `http://127.0.0.1:8001` (порт 8000 занят
  сервером разработки), `/auth/login` → 200.

## 22.12.2026 — резервная копия портала целиком собрана вне репозитория (папка `Rezerv`)

Просьба: сохранить одной копией все данные портала — настройки с закрытыми
ключами, доступ к почте Росреестра, «Задачи», «Наследственные дела»,
«Ответы из Росреестра». Код портала не менялся, из правок — строка `Rezerv/`
в `.gitignore`.

- `Rezerv/portal-backup-20261222-082709.json` — родная копия
  (`build_backup` с флагами `include_plain_passwords` и
  `include_google_credentials`, `service.dumps`): `users` 4 (у всех
  `hashed_password` и `password_plain`), `inheritance` 8, `card_templates` 7,
  `templates_db` 343 (12 разделов, 72 тега, 89 блоков, 170 привязок),
  `tasks` 57, `contacts` 21, `google_calendar` — почта аккаунта, ключ
  OAuth-клиента и токен в base64.
- `Rezerv/portal-db-20261222-082714.dump` — `pg_dump -Fc` всей БД `portal`
  (обе схемы): `notary_probate.cases` 677, `properties` 31,
  `rosreestr_responses` 224, `rosreestr_response_hashes` 377 и таблицы
  `public` (`users`, `tasks`, `contacts`, `card_templates`,
  `inheritance_tariffs`, `sections`, `tags`, `template_blocks`, `block_tags`,
  `alembic_version`): наследственные дела и ответы Росреестра в реестр
  разделов копии не входят, поэтому — дампом.
- `Rezerv/.env`, `Rezerv/mail.env` — `SECRET_KEY`, `DATABASE_URL`,
  `ACCESS_TOKEN_EXPIRE_MINUTES`; `MAIL_*` (включая `MAIL_PASSWORD`).
- `Rezerv/config/` — копия папки настроек (231 файл, 100,1 МБ):
  `google_calendar/credentials.json`, `token.json`, `account.txt`;
  `rosreestr/mail.json` (ящик с паролем и настройки обработки),
  `recent_links.json`, `recent_files.json`, 224 ZIP-архива ответов (по одному
  на строку `rosreestr_responses`); `inheritance_cases/settings.json`.
- `Rezerv/README.txt` — опись, счётчики, команды проверки и восстановления
  (`pg_restore`, «Настройки → Резервное копирование»).
- Сборка: PostgreSQL поднят `scripts\start_pg.bat` (порт 5433); одноразовые
  скрипты — в `%TEMP%` (в репозиторий не попали, удалены); `pg_dump` — из
  `C:\Program Files\PostgreSQL\17\bin`, пароль роли — через `PGPASSWORD`,
  не в командной строке.
- Проверки: SHA256 всех 231 файла `config/` и `.env`/`mail.env` совпали с
  источником; `pg_restore -l` читает дамп, счётчики таблиц совпали с живой БД;
  JSON разобран, разделы и секреты на месте; `git check-ignore` подтвердил
  `Rezerv/`, `git status` показывал только `M .gitignore`.

**Папки `Rezerv` в проекте нет**: 22.12.2026 пользователь перенёс её из
каталога проекта, копия хранится вне репозитория. Строка `Rezerv/` в
`.gitignore` оставлена — если копию соберут в проекте снова, в git она не
попадёт. В копию не входят папки наследственных дел на диске
(`cases.case_folder`), логи, `venv/`, `backups/`.

## 20.12.2026 — установщик 1.4.3: библиотеки Visual C++ для PostgreSQL, `alembic.ini` без кириллицы, `.env` с `CHANGE-ME` лечится по `credentials.txt`

Жалоба: `Portal-Setup-1.4.2.exe` на чистой Windows 10/11 (виртуальная машина,
пакет Visual C++ 2015–2022 не установлен) не смог создать базу — окно
установщика «Не удалось создать базу данных», а `initdb.log` пуст; после
установки портал не запускался с «Не указан пароль PostgreSQL / CHANGE-ME».
Три причины:

1. `initdb.exe` (портативный PostgreSQL 17 сборки EDB) зависит от
   `vcruntime140.dll`, `vcruntime140_1.dll`, `msvcp140.dll` и др. На чистой
   системе их нет, процесс завершается с кодом 1073741515 (`0xC0000135` — DLL
   не найдена) ещё до первой строки журнала.
2. `.env`, записанный неудачной установкой, остался с заглушкой `CHANGE-ME`;
   настоящий пароль роли `portal` при этом лежал в `credentials.txt`.
3. `alembic.ini` читается Alembic в кодировке локали (`encoding="locale"`):
   русские комментарии в файле давали `UnicodeDecodeError` на компьютере с
   нерусской локалью (например, cp1252).

- `desktop/build.py`: библиотеки VC++ 2015–2022 копируются из
  `C:\Windows\System32` в `desktop\build\vcredist` (`VC_RUNTIME_DLLS`,
  `VC_RUNTIME_REQUIRED`, `_pe_machine()` — проверка разрядности PE,
  `stage_vc_runtime()` — ошибка с подсказкой, если обязательной DLL нет) и
  передаются установщику ключом `/DVcDir=…`; версия по умолчанию — `1.4.3`.
- `desktop/portal.iss`: `#ifndef VcDir`, копирование `{#VcDir}\*.dll` в
  `{localappdata}\PortalPostgreSQL\pgsql\bin` (Windows ищет DLL рядом с
  `initdb.exe`/`pg_ctl.exe`/`psql.exe` в первую очередь, права администратора не
  нужны); новая `PgFailureHint(Code)` — для кодов 0xC0000135 / 0xC000007B все
  четыре сообщения об отказе БД дополняются причиной и советом (раньше при
  пустом `initdb.log` причина была непонятна); `#define AppVersion "1.4.3"`.
- `desktop/launcher.py`: `postgres_password_from_credentials()` (пароль роли
  `portal` из `%LOCALAPPDATA%\PortalPostgreSQL\credentials.txt`, формы
  `portal=…` и `portal: …`) и `default_database_url()`; `ensure_env_file()`
  подставляет этот пароль и в новый `.env`, и в существующий с `CHANGE-ME`
  (рядом с заменой `SECRET_KEY`); текст ошибки про `CHANGE-ME` указывает на
  `credentials.txt`. `PORTAL_DATABASE_URL` по-прежнему важнее файла.
- `alembic.ini`: русские комментарии переведены на английский, файл — чистый
  ASCII (0 не-ASCII байт), читается в `cp1252`, `cp1251`, `ascii`, `utf-8`.
- `tests/test_launcher_env.py` (8): пароль из `credentials.txt` в обоих
  форматах, отсутствие файла, приоритет `PORTAL_DATABASE_URL`, новый `.env` с
  паролем, замена `CHANGE-ME` и `SECRET_KEY` в существующем, сохранение
  заглушки без `credentials.txt`, ASCII-проверка `alembic.ini`.
- Документация: `README.md`, `PROJECT_MAP.md`, `docs/setup_instruction.html`
  (примечание про `CHANGE-ME` — про 1.4.3 и библиотеки VC++),
  `memory-bank/activeContext.md`.
- Тесты: автофикстура `mail_settings_dir` (`tests/conftest.py`) закрывает и
  `mail.env` рабочей папки. На машине с настроенным ящиком Росреестра
  сохранение галки «Проверять почту автоматически» в
  `tests/test_mail_settings.py` поднимало настоящий планировщик на событийном
  цикле теста, и `test_scheduler_uses_portal_auto_check_settings` падал
  (`RuntimeError: Event loop is closed` в `stop_scheduler`). Там же:
  `stop_scheduler` (`app/services/rosreestr_scheduler.py`) не падает, если
  событийный цикл планировщика уже закрыт.

**Проверки:** `py_compile desktop\launcher.py desktop\build.py` — 0;
`stage_vc_runtime()` — 10 DLL в `desktop\build\vcredist`; живые пробы
`%TEMP%\probe_launcher.py` — `OK, exit=0` (нет файла, `=`, `:`,
`PORTAL_DATABASE_URL`, новый `.env`, починка `CHANGE-ME`, без
`credentials.txt`), `%TEMP%\probe_alembic.py` — `alembic.ini` разбирается в
четырёх кодировках; `tests/test_launcher_env.py` — 8 passed; полный `pytest tests` — 379 тестов:
374 passed, 5 skipped (пропуски — нет архивов `Test_zip`), 0 failed. Сборка
`venv\Scripts\python.exe desktop\build.py` — `ISCC /DAppVersion=1.4.3
/DPgDir=…\PortalPostgreSQL\pgsql /DVcDir=…\desktop\build\vcredist`,
`Successful compile (90,641 sec)`, все 10 DLL сжаты,
`desktop\output\Portal-Setup-1.4.3.exe` — 64 042 916 байт (20.12.2026
16:00:51). Тихая установка на этой машине не запускалась (остановила бы
рабочий кластер и портал); ожидаемое подтверждение на чистой машине —
`initdb.log` не пуст, кластер создан, в `pgsql\bin` есть `vcruntime140.dll` /
`vcruntime140_1.dll` / `msvcp140.dll`, в `.env` нет `CHANGE-ME`, в
`portal-desktop.log` нет `UnicodeDecodeError`, `/auth/login` → 200.

## 20.12.2026 — инструкции для сотрудников: иллюстрированные HTML-файлы в `docs/`

Две самостоятельные инструкции (отдельные HTML-файлы: стили внутри, снимки
рядом в `docs/img/`, интернет не нужен, открываются двойным щелчком):

- `docs/user_instruction.html` — «Инструкция пользователя»: 11 разделов и
  приложение «Перечень рисунков», 23 рисунка (`docs/img/guide/`). Разделы:
  вход и роли, устройство окна, наследственные дела, задачи (доска, карточка,
  «Задачи по сотрудникам», корзина), контакты, база знаний, ответы из
  Росреестра, калькуляторы, настройки, «Мой профиль», основные правила
  работы. Тексты сверены с шаблонами `app/templates/*` и описаниями
  `docs/modules/*` (кнопки-значки, названия «Удалить карточку навсегда»,
  подписи тарифа «0,3 %» / «0,6 %», имена файлов калькуляторов с
  подчёркиваниями).
- `docs/setup_instruction.html` — «Начальная настройка после установки»:
  5 рисунков (`docs/img/setup/`).
- `docs/img/guide/01-login.png … 23-profile.png` — снимки экрана для
  инструкции пользователя (23 файла). Сняты на тестовом стенде портала
  (отдельная база, порт 8012): даты, имена сотрудников и номера дел
  демонстрационные, рабочая база и порт 8000 не затрагивались. Это оговорено
  и в самих инструкциях.
- `README.md` — ссылки на обе инструкции в разделе «Структура».

**Проверки:** скрипт `%TEMP%\guide_check.py` по `docs/user_instruction.html`:
23 тега `<img>`, все файлы существуют в `docs/img/guide/`, дублей и
неиспользованных PNG нет, подписи «Рис. 1…23» идут строго по порядку, 13
внутренних якорей ведут на существующие `id`, ошибок разбора HTML и
незакрытых тегов нет. Рендер в headless Chrome (`file:///…`, 1300×2400 и
1300×7000) — стили, таблицы и все снимки отображаются. В обоих HTML нет
секретов (`portal=…` — плейсхолдер, `111111` — пароль «Админ» по умолчанию).

Документация: `README.md`, `.cline/CHANGELOG_WORK.md`,
`memory-bank/activeContext.md`, `memory-bank/progress.md`.

## 20.12.2026 — окно выбора файла: владелец — окно переднего плана, диалог не уходит под браузер

Жалоба: после установки 1.4.1 на другом компьютере в «Настройки →
Наследственные дела» окно по кнопке «Выбрать файл» открывается под окном
браузера (его не видно), а «Выбрать папку» на той же странице — нормально.

Причина: окно выбора папки передаёт владельца —
`IFileOpenDialog.Show(GetForegroundWindow())` (окно браузера), и Windows
держит диалог над владельцем. Окно выбора файла вызывало
`OpenFileDialog.ShowDialog()` без владельца: сервер — фоновый процесс без
прав переднего плана, и такой диалог Windows показывает под активным окном.
На машине разработки портал запущен из консоли, поэтому там дефект не был
заметен.

- `app/core/folder_dialog.py` (`_FILE_SCRIPT`): владелец — окно переднего
  плана (`GetForegroundWindow` через `Add-Type -MemberDefinition`),
  `ShowDialog(owner)`, где `owner` — `System.Windows.Forms.NativeWindow` с
  этим hwnd (`AssignHandle` / `ReleaseHandle`); при нулевом hwnd — прежний
  `ShowDialog()`. Описание модуля дополнено. Маршруты и разметка не
  менялись: кнопки «Выбрать файл» в «Наследственных делах» и Google
  Календаре идут через общий `pick_file`.
- `tests/test_settings.py`: новый `test_folder_dialog_has_foreground_owner`.
- `desktop/build.py` и `desktop/portal.iss`: версия по умолчанию — 1.4.2
  (исправление выходит в пересобранном установщике; 1.4.1 уже поставлен).
  `README.md`, `PROJECT_MAP.md` — новая версия и размеры сборки.

**Проверки:** `tests/test_settings.py` — 32 passed. Живая проверка на этой
машине (`%TEMP%\probe_file_owner.py`): окно `#32770` с заголовком «Файл
базы АРМ Экспресс (Inheritance2024.mdb)», `GetWindow(GW_OWNER)` = окно
переднего плана (`owner_is_foreground=True`), закрытие `WM_CLOSE` → код 0,
пустой вывод (`None`). `py_compile` — 0, `git diff --check` — чисто.
Сборка `venv\Scripts\python.exe desktop\build.py` — `BUILD_RC=0`: ISCC
`/DAppVersion=1.4.2 /DPgDir=…\PortalPostgreSQL\pgsql`,
`desktop\output\Portal-Setup-1.4.2.exe` — 63 536 969 байт,
`desktop\dist\Portal\Portal.exe` — 15 308 830 байт.

Документация: `docs/modules/settings.md` (§4.8), `.cline/ARCHITECTURE.md`,
`README.md`, `PROJECT_MAP.md`, `memory-bank/activeContext.md`.

## 20.12.2026 — установщик 1.4.1: старый `.env` с SQLite заменяется, понятная причина вместо «No module named 'aiosqlite'»

Жалоба: `Portal-Setup-1.4.0.exe`, поставленный на компьютер, где портал уже
стоял раньше, не запускался — окно «Портал не запустился: No module named
'aiosqlite'». Причина: у старого установщика та же папка установки и тот же
`AppId`; `.env`, созданный лаунчером версии до 06.12.2026, хранил
`DATABASE_URL=sqlite+aiosqlite:///./portal.db`, а установщик 1.4.0 рабочий
`.env` без `CHANGE-ME` не трогал («Файл настроек уже есть … не меняю»).
SQLite из портала удалена 06.12.2026, драйвера `aiosqlite` в сборке нет —
`create_async_engine` из `app/core/database.py` падал при импорте диалекта.

- `desktop/portal.iss` (`WriteEnvFile`): `.env` со строкой подключения SQLite
  (`sqlite+aiosqlite` / `sqlite://`, без учёта регистра) заменяется на
  настройки PostgreSQL, как при `CHANGE-ME` — по паролю роли `portal` из
  `credentials.txt`; в журнале установки — «Файл настроек от прошлой версии
  (SQLite) — заменяю на PostgreSQL». Рабочий `.env` с PostgreSQL не меняется;
  старый `portal.db` остаётся рядом с `Portal.exe` как архив.
- `desktop/launcher.py`: `is_sqlite_url()` — до старта сервера проверяет
  `DATABASE_URL` и при строке SQLite показывает причину и путь к `.env`
  вместо «No module named 'aiosqlite'».
- `desktop/build.py` и `desktop/portal.iss`: версия по умолчанию — 1.4.1.
- Документация: `README.md`, `PROJECT_MAP.md`, `memory-bank/activeContext.md`.

**Проверки:** `venv\Scripts\python.exe -m py_compile desktop\launcher.py
desktop\build.py` — без ошибок; `git diff --check` — чисто; `is_sqlite_url()` —
6 случаев (SQLite с `aiosqlite` и `sqlite://`, в верхнем регистре, PostgreSQL,
пустая строка, `None`). Сборка `venv\Scripts\python.exe desktop\build.py` —
`EXIT=0`, ISCC `/DAppVersion=1.4.1 /DPgDir=…\PortalPostgreSQL\pgsql`,
`Successful compile (123,500 sec)`, `desktop\output\Portal-Setup-1.4.1.exe` —
63 537 943 Б (20.12.2026 08:25:17). Тихая установка поверх старого `.env` на
этой машине не запускалась (остановила бы рабочий кластер и портал);
ожидаемое подтверждение на компьютере со старой установкой — в журнале
установщика `%TEMP%\setup_*.log` строка «Файл настроек от прошлой версии
(SQLite) — заменяю на PostgreSQL» и `DATABASE_URL=postgresql+asyncpg://portal:…`
в `{app}\.env`.

## 19.12.2026 — установщик 1.4.0: портативный PostgreSQL «под ключ», настройка без прав администратора

Установщик `Portal-Setup-1.4.0.exe` ставит программу в профиль пользователя
(`{localappdata}\Programs\NotaryPortal`) и сам настраивает базу: права
администратора и служба Windows не нужны, кластер заводить руками по README
больше не требуется.

- `desktop/build.py`: находит PostgreSQL 17 (`--pg-dir`, `desktop\pgsql`,
  `%LOCALAPPDATA%\PortalPostgreSQL\pgsql`, `C:\Program Files\PostgreSQL\17`),
  проверяет обязательные файлы (`bin\initdb.exe`, `pg_ctl.exe`, `postgres.exe`,
  `psql.exe`, `libpq.dll`, `lib\plpgsql.dll`, `share\postgres.bki`), передаёт
  Inno Setup ключи `/DPgDir=…` и `/DAppVersion=…`, ключ `--install-inno`
  ставит Inno Setup, если его нет; версия по умолчанию — 1.4.0.
- `desktop/portal.iss`: в установщик входят `bin`, `lib`, `share` портативного
  PostgreSQL (без `doc`, `include`, pgAdmin 4 и StackBuilder); программа
  сервера кладётся в `{localappdata}\PortalPostgreSQL\pgsql` — туда же, откуда
  её берут `launcher.py` (`ensure_local_postgres`) и `scripts\start_pg.bat`.
  Секция `[Code]` (`InitDatabase`): `initdb -E UTF8 --locale=C -A scram-sha-256`
  со случайным паролем `postgres` (24 симв., временный `--pwfile`),
  `postgresql.conf` (127.0.0.1, порт 5432, `max_connections = 60`, UTC),
  `pg_ctl -w -t 60 start` (журнал `pg.log`), `psql` — роль `portal`
  (LOGIN CREATEDB) и база `portal` (UTF-8, локаль C), проверка входа ролью
  `portal`, `credentials.txt` (`portal=…` / `postgres=…`, KEY=VALUE — тот же
  формат, что при ручной настройке по README) и `.env` рядом с `Portal.exe`
  (`SECRET_KEY` 64 hex, `DATABASE_URL` с паролем роли `portal`,
  `PORTAL_PORT=8000`). Каждый шаг — через `RunLogged`
  (`cmd /C … > файл 2>&1`); при ошибке — `MsgBox` с путём к журналу
  (`initdb.log`, `pg_ctl.out`, `psql.out`).
- Существующий кластер (`data\PG_VERSION`) не трогается: `InitDatabase`
  пишет только недостающий `.env` (или файл с заглушкой `CHANGE-ME`) — пароль
  роли `portal` берётся из `credentials.txt` (`PortalPasswordFromCredentials`:
  строки `portal=…` и `portal: …`), файл создаёт `WriteEnvFile`; рабочий
  `.env` без заглушки не меняется («Файл настроек уже есть … не меняю»).
- До копирования файлов и при удалении (`CurStepChanged` → `ssInstall`,
  `CurUninstallStepChanged` → `usUninstall`) останавливаются портал
  (`taskkill /F /IM Portal.exe`) и PostgreSQL этого кластера
  (`pg_ctl stop -m fast`). `[UninstallDelete]`: `pgsql` удаляется всегда;
  кластер, `credentials.txt`, `.env`, `backups\` и журнал — только при
  отмеченной задаче `removedata`.
- Документация: `README.md` (раздел установщика), `PROJECT_MAP.md`
  (`desktop/portal.iss`, `desktop/build.py`), `memory-bank/activeContext.md`.

**Проверки:** пересборка после правок — `EXIT=0`, `Successful compile
(87,797 sec)`, `desktop/output/Portal-Setup-1.4.0.exe` — 63 541 870 Б
(19.12.2026 18:16:56). Прогоны на этой машине (тихо: `/VERYSILENT
/SUPPRESSMSGBOXES /NORESTART`, журнал установщика — `%TEMP%\setup_*.log`):
- установка `/TASKS=autostart,desktopicon` — `exit=0` за 47 с; `{app}` и
  `_internal` (59 элементов), `pgsql\bin\initdb.exe` на месте; существующий
  кластер не изменён (`PG_VERSION` и `credentials.txt` — те же mtime/SHA);
  `.env` создан (заглушки нет, `SECRET_KEY` 64 hex, пароль в `DATABASE_URL`
  совпадает с `portal=` из `credentials.txt`); 4 ярлыка в меню «Пуск»,
  ярлык на рабочем столе, `HKCU\…\Run\NotaryPortal` = `…NotaryPortal\Portal.exe
  --autostart`, запись «Удаление программ» 1.4.0; в журнале «Кластер
  PostgreSQL уже есть … не трогаю» → «Записан файл настроек»;
- запуск `Portal.exe --no-browser` из `{app}` — `launcher` поднял кластер
  (`postgres.exe` из `%LOCALAPPDATA%\PortalPostgreSQL\pgsql\bin`, 6
  процессов), порты 5432 и 8000 открыты, `GET /auth/login` → 200 (5375 Б),
  `portal-desktop.json` = `{"port": 8000}`, в `portal-desktop.log` —
  «PostgreSQL запущен…», «Application startup complete», «Портал слушает …»,
  `Traceback` — 0;
- повторная установка поверх работающего портала — `exit=0`: `.env` тот же
  SHA и mtime, `PG_VERSION` не тронут, файл-маркер в `backups\` выжил, в
  журнале «Кластер PostgreSQL уже есть …» и «Файл настроек уже есть … не меняю»;
- удаление без `removedata` — `exit=0`: удалены `Portal.exe`, `_internal`,
  `unins000.exe`, `pgsql`, ключ `Run` и запись в «Удалении программ»;
  остались `.env` (тот же SHA), `backups\`, `portal-desktop.json/log`,
  кластер (`data\PG_VERSION`), `credentials.txt`; ярлыков, указывающих на
  `NotaryPortal`, в меню «Пуск» и на рабочем столе не осталось;
- финальная переустановка «как для пользователя» (`/TASKS=autostart,desktopicon`)
  — `exit=0` за 48 с (18:23:06 → 18:23:54), `.env` тот же SHA, ярлыки (4 + 1)
  и `Run` восстановлены, `Portal.exe` сам поднял кластер, `/auth/login` → 200
  через 1 с, `portal-desktop.json` = `{"port": 8000}`. Удаление с
  `removedata` на этой машине не запускалось (стёрло бы рабочий кластер).

## 19.12.2026 — настольная сборка: авто-подъём PostgreSQL и понятная причина вместо «Сервер не поднялся»

Жалоба: после запуска `Portal.exe` — окно «Портал не запустился. Сервер не
поднялся на порту 8000», а в `portal-desktop.log` только «Waiting for
application startup.».

- Причина на компьютере: переносной кластер PostgreSQL
  (`%LOCALAPPDATA%\PortalPostgreSQL`) был остановлен (закрыто консольное окно
  с `pg_ctl` — в `pg.log` остановка 11:10 UTC), а в `desktop\dist\Portal\.env`
  стоял пароль-заглушка `CHANGE-ME`: `lifespan` не успевал подключиться к
  базе за 40 с (asyncpg ждёт 60 с), и в журнал ничего не попадало.
- `desktop/launcher.py`: новые `_tcp_is_open()`, `database_endpoint()`
  (хост и порт из `DATABASE_URL`), `_pg_ctl_and_data()` и
  `ensure_local_postgres()`: если строка подключения ведёт на этот компьютер
  (`127.0.0.1`/`localhost`), а порт закрыт, поднимает кластер
  `%LOCALAPPDATA%\PortalPostgreSQL` командой `pg_ctl -w -t 30 start -l pg.log`
  с `CREATE_NO_WINDOW` (как `scripts\start_pg.bat`; сначала переносная сборка
  `pgsql\bin\pg_ctl.exe`, затем установленный PostgreSQL 17 на порту 5433) и
  ждёт открытия порта до 30 с; внешние адреса только проверяются TCP-пробой.
  Вывод `pg_ctl` пишется в файл `pg_ctl.out` (не в канал: запущенный сервер
  наследует дескрипторы и держал бы канал открытым — с `capture_output=True`
  запуск портала зависал навсегда).
  `port_is_open()` теперь делегирует `_tcp_is_open("127.0.0.1", port)`.
  В `main()` до `seed_default_admin()`: отказ с понятным текстом при
  `CHANGE-ME` в `DATABASE_URL` (подсказка про пароль роли portal и путь
  к `.env`) и при недоступной базе («Нет связи с сервером PostgreSQL на
  host:port»); проверка выполняется до поднятия uvicorn.
- `alembic/env.py`: `fileConfig(config.config_file_name)` вызывается только
  при запуске Alembic из командной строки (у корневого логгера ещё нет
  обработчиков) — раньше миграции при старте портала заменяли обработчики
  логов и в `portal-desktop.log` пропадали «Портал слушает …» и текст ошибки.
- Документация: `README.md` (раздел установщика), `PROJECT_MAP.md`,
  `memory-bank/activeContext.md`.

**Проверки:** `py_compile` `desktop/launcher.py` и `alembic/env.py` — OK;
`database_endpoint()` → `('127.0.0.1', 5432)`, внешний адрес не трогает
локальный кластер; после `pg_ctl stop -m fast` `ensure_local_postgres()`
поднял кластер за 4 с (порт 5432 слушает, 6 процессов postgres), повторный
вызов — 0,00 с. Установщик 1.3.0 пересобран (Portal-Setup-1.3.0.exe,
37 238 167 Б) и проверен этим `Portal.exe` при остановленной базе: журнал
пишет «… не отвечает — запускаю кластер», «PostgreSQL запущен, порт 5432
слушает» (через 1,2 с), «Портал слушает http://127.0.0.1:8000»,
`GET /auth/login` → 200 (5375 байт), `portal-desktop.json` = `{"port": 8000}`.
Пути ошибок (`main()` в отдельном процессе): `CHANGE-ME` в `DATABASE_URL` →
«Не указан пароль PostgreSQL: замените CHANGE-ME в DATABASE_URL на пароль
роли portal» и путь к `.env`, `rc=1`; адрес `10.0.0.5:5999` → «Нет связи
с сервером PostgreSQL на 10.0.0.5:5999» и путь к `.env`, `rc=1`.

## 19.12.2026 — «Ответы из Росреестра»: один тип «Выписка после регистрации» для двух форматов

Требование: в фильтре и на экране показывать один тип «Выписка после
регистрации», который находит документы обоих внутренних форматов; правила
обработки файлов (разбор, переименование архива, классификация, скачивание,
папка дела) не менять. JSON-API фильтр тоже объединяет (подтверждено
пользователем), если это не меняет обработку файлов.

- `app/adapters/rosreestr_rules.py`: `DISPLAY_TITLES` для
  `DOC_TYPE_RIGHTS_AFTER_REG_NEW` — «Выписка после регистрации» (без «:»);
  добавлены `FILTER_DOC_TYPES` (видимый пункт → оба внутренних ключа),
  `FILTER_DOCUMENT_TYPES` (6 видимых пунктов, ключ с «:» скрыт) и
  `filter_doc_type()` (сводит любой ключ объединённого типа к видимому
  пункту). `DOCUMENT_TYPES` (7), `PREFIXES`/`COLON_PREFIXES`,
  `classify_document`, `AFTER_REG_*` не менялись.
- `app/services/rosreestr_response_service.py`: `list_responses` нормализует
  `doc_type` и передаёт `doc_types=FILTER_DOC_TYPES.get(...)` в репозиторий
  (страницы HTML и API, поиск и подсчёт total — одинаково).
- `app/repositories/rosreestr_repository.py`: `_conditions(..., doc_types=None)`
  — при заданном наборе условие `RosreestrResponse.doc_type.in_(...)`,
  иначе прежнее точное сравнение `==`.
- `app/web/rosreestr_routes.py`: список нормализует `doc_type` по
  `filter_doc_type` и сверяет с `FILTER_DOCUMENT_TYPES`, в шаблон передаётся
  `FILTER_DOCUMENT_TYPES` (старые ссылки с «:» подсвечивают объединённый
  пункт); `list.html` не менялся.
- `app/api/v1/rosreestr.py`: `GET /api/v1/rosreestr?doc_type=…` принимает оба
  внутренних ключа и возвращает документы обоих форматов; в строках ответа
  `doc_type` — по-прежнему внутренний ключ (два значения).
- `alembic/versions/0013_rosreestr_after_reg_title.py`: у строк с
  `doc_type = 'Выписка после регистрации:'` префикс `display_name` «Выписка
  после регистрации:» заменён на «Выписка после регистрации», адрес сохранён;
  отбор по `LIKE '…:%'` — повторный запуск безопасен; `downgrade` возвращает
  двоеточие. `doc_type`, `file_name`, архивы, имена скачивания не меняются.
- `tests/test_rosreestr.py`: обновлены ожидания подписей и `display_name`
  (`test_display_titles_are_standard_and_ordered`, `test_display_name_rules`,
  `AFTER_REG_ARCHIVES`, `test_real_after_registration_names`,
  `test_download_file_name_follows_after_registration_rules`); добавлены
  `test_filter_doc_types_merge_after_reg_formats` и
  `test_filter_after_registration_returns_both_formats` (HTML и API: оба
  ключа, старые ссылки с «:», посторонний тип не попадает; в HTML-тесте
  фильтра проверено отсутствие пункта с «:»).
- Документация: `docs/modules/rosreestr.md`, `rosreestr_rules.md`,
  `memory-bank/activeContext.md`, этот журнал.

**Проверки:** `python -m compileall` — OK; `git diff --check` — чисто;
`alembic upgrade 0012:0013 --sql` — UPDATE с `substr(display_name, 27)` и
`LIKE 'Выписка после регистрации:%'`; `pytest tests/test_rosreestr.py` —
144 passed, 5 skipped (пропуски — реальные архивы `test-zip`, которых нет
в этом окружении); точечный прогон изменённых тестов — 32 passed,
4 skipped.

## 19.12.2026 — «Ответы из Росреестра»: скрыты списки ссылок PDF под таблицей и карточкой

Требование: под таблицей списка ответов убрать видимый блок ссылок на
документы — только внешний вид, функционал не менять.

- Причина: в `app/static/css/styles.css` у `.case-files` задан
  `display: grid` — авторское правило перебивало браузерное
  `[hidden] { display: none }`, поэтому `ul.case-files[id][hidden]` со
  ссылками `/files/archive-pdf` были видны на экране.
- `app/templates/rosreestr/list.html`: блок скрытых списков
  `ul.case-files[id="pdf-list-{{ item.id }}"]` обёрнут в `<div hidden>`
  (у `div` своих правил в стилях нет, поэтому `hidden` скрывает блок
  целиком); сами `ul`, id и `data-pdf-list` у кнопки-глаза не менялись —
  `js/pdf-list.js` по-прежнему находит источник по id.
- `app/templates/rosreestr/detail.html`: так же обёрнут `ul#pdf-list-detail`.
- `app/static/css/styles.css` (только чтение), `js/pdf-list.js`, маршруты,
  сервисы, тесты не менялись; `app/templates/cases/detail.html` (вкладка
  «Росреестр» карточки дела) — та же картина, вне зоны задачи, оставлен
  как был.

**Проверки:** компиляция шаблонов Jinja2 (`rosreestr/list.html`,
`rosreestr/detail.html`) — OK; `git diff --check` — чисто;
`pytest tests/test_rosreestr.py -k pdf_list_popup` — 1 passed,
`-k pdf_preview` — 2 passed (изменения только в разметке).

## 19.12.2026 — «Ответы из Росреестра»: из карточки ответа убран блок «Файлы архива»

Требование: на карточке ответа не показывать список файлов из архива —
удаление лишнего блока, кнопки и окна не трогать.

- `app/templates/rosreestr/detail.html`: удалён блок «Файлы архива»
  (карточка со списком файлов ZIP); кнопка «Скачать архив», кнопка-глаз
  «Просмотр документа», окно `#pdf-list-dialog`, скрытый `ul#pdf-list-detail`
  и подтверждения действий не менялись.
- `app/web/rosreestr_routes.py`: в `rosreestr_detail` убрано вычисление
  `archive_files` и передача в `render()` (оглавление ZIP на каждом открытии
  карточки больше не читается); сервис `archive_files()` не удалялся.
- `tests/test_rosreestr.py`: `test_html_detail_archive_files_list` теперь
  проверяет отсутствие блока (ZIP, «голый» XML, ответ без файла).

**Проверки:** `py_compile`, компиляция шаблонов Jinja2, `git diff --check`,
`pytest tests/test_rosreestr.py -q` — 147 тестов, 0 failed.

## 19.12.2026 — «Ответы из Росреестра»: свои правила архива у нового формата выписки после регистрации
## 19.12.2026 — «Ответы из Росреестра»: свои правила архива у нового формата выписки после регистрации

Требование: у «Выписки после регистрации:» (новый формат) свои правила
обработки архива — уведомления удалить, полные комплекты переименовать
по заявителю; правила старого формата не менять.

- `app/adapters/rosreestr_parser.py`:
  - `AFTER_REG_DOC_TYPES` сужен до старого формата
    (`frozenset({DOC_TYPE_RIGHTS_AFTER_REG})`), импорт
    `DOC_TYPE_RIGHTS_AFTER_REG_NEW` из парсера убран;
  - константы `APPLICANT_RE` (текст после «Заявитель:» до «;») и
    `NOTICE_PREFIX` («Уведомление»);
  - `_rebuild_zip(..., removed=frozenset())` — записи из `removed` в новый
    архив не попадают (по умолчанию пусто — старое поведение не изменилось);
  - `_is_notice_member(name)` — имя файла (без каталога) начинается
    с «Уведомление» без учёта регистра;
  - `_applicant_fio(xml)` — ФИО заявителя из `recipient_statement`: после
    «Заявитель:»; несколько «Заявитель:» — `None` (непонятно, чьё ФИО);
    без пометки — как в старом формате, текст до первой запятой; пустое
    после `clean_name` — `None`;
  - `rename_after_reg_new_members(data)` — «Уведомление…» удаляются всегда
    (даже без комплектов); каждый полный комплект из четырёх файлов (XML,
    PDF, подписи обоих) получает `ФИО.xml`, `ФИО.pdf`, `ФИО.xml.sig`,
    `ФИО.pdf.sig` по заявителю своего XML; комплектов может быть несколько,
    совпавшие имена — `ФИО(1).pdf` (как в старой функции, без учёта
    регистра); неполный комплект и комплект без ФИО не меняются; пустой
    `renames` и `removed` / не-ZIP / битый архив — исходные байты; ZIP
    пересобирается с сохранением `date_time`, сжатия и атрибутов.
  - docstring модуля дополнен правилами нового формата.
- `app/services/rosreestr_response_service.py`: `_renamed_archive_new()`
  (та же галка `rename_archive_members`, ошибки — в лог, импорт не роняется);
  `import_attachment`: `if doc_type in AFTER_REG_DOC_TYPES` — старый формат,
  `elif doc_type == DOC_TYPE_RIGHTS_AFTER_REG_NEW` — новый; docstring
  обновлён.
- `tests/test_rosreestr.py`: `test_rename_after_reg_members_new_format`
  заменён на `test_rename_after_reg_new_members_uses_applicant_fio`;
  добавлены `test_after_reg_doc_types_keeps_old_format_only`,
  `…_deletes_notices` (два уведомления, одиночный «Уведомление…» и чужой
  файл), `…_multiple_recipients` (два комплекта с разными заявителями),
  `…_numbers_duplicates`, `…_keeps_incomplete_and_no_applicant`
  (неполные наборы, нет `recipient_statement`, два «Заявитель:», запасной
  вариант до запятой), `…_without_groups_keeps_archive`,
  `…_returns_raw_for_bad_input`, интеграционный
  `test_import_renames_after_reg_new_archive_by_setting` (галка
  выключена — архив с уведомлениями как из почты; включена — уведомления
  сняты, комплект по ФИО заявителя; повтор письма). Старые тесты
  `rename_after_reg_members` не менялись.
- `docs/modules/rosreestr.md`: абзац о переименовании разделён на старый
  и новый формат (что удаляется, откуда ФИО, несколько комплектов,
  нумерация, запасной вариант без «Заявитель:», поведение при выключенной
  галке); описание галки в разделе настроек — правила обоих форматов;
- `app/services/mail_settings.py`: docstring `rename_archive_members` —
  правила обоих форматов.

**Проверки:** `python -m pytest tests/test_rosreestr.py -q` — 147 тестов:
141 passed, 6 skipped (папок `Test`/`test-zip` с архивами на машине нет),
0 failed (`.pytest_cache/.../lastfailed` = `{}`); после правок docstring и
документации `pytest -q -k after_reg` — 15 passed, 4 skipped, повторная
проверка `compileall` и `git diff --check` — без ошибок. Скрипт по трём
реальным архивам нового формата из `config/rosreestr` (`f74118de…`,
`b2f592b7…`, `14f47da9…`): у каждого 12 файлов → 4 (два комплекта
«Уведомление…» сняты), комплект выписки назван по заявителю («Герасимов
Михаил Григорьевич», «Беркутов Богдан Ильдарович», «Хайбуллина Фэнира
Ахматовна»), уведомлений не осталось, повторный разбор — «Выписка после
регистрации:», даты записей ZIP сохранены. Портал на 8000 (`start.bat`)
после правок перезапущен: процесс от 14:03:43, `GET /auth/login` — 200.

## 19.12.2026 — «Задачи»: правила столбцов «На очереди» и исполнителя

Требование: карточка из «На очереди», сохранённая с выбранным исполнителем,
переходит в «В работе»; карточка, перемещённая в «На очереди» из любого
столбца, теряет исполнителя («Не выбран»).

- `app/modules/tasks/service.py`:
  - `update_task` запоминает прежний столбец (`was_in_queue`); после записи
    полей карточка из «На очереди» с выбранным исполнителем уходит
    в «in_progress» через `move_task` (место — по сроку, как при
    перетаскивании). Без исполнителя карточка остаётся в очереди, в том
    числе если исполнителя сняли у карточки из очереди (карточки прежних
    версий); смена исполнителя вне очереди столбец не меняет;
  - `move_task` при смене столбца и целевом `DEFAULT_STATUS` снимает
    исполнителя (`assignee_id = None`) и перечитывает связь `assignee`
    (`unassigned or reassigned`): в ответе `/tasks/move/{id}` приходят
    `assignee_id: null`, `assignee_name: null`, `assignee_color: null`.
    Перестановка внутри очереди и переносы между остальными столбцами
    исполнителя не трогают; перенос из очереди по-прежнему подставляет
    автора (`actor_id`), только если исполнитель не указан.
- `app/modules/tasks/routes.py`: `task_update` добавляет в адрес возврата
  `&moved=<новый столбец>` при любом переносе сохранением (`queue` или
  `in_progress`); неиспользуемый импорт `DEFAULT_STATUS` убран; докстринги
  `task_update` и `task_move` дополнены. `app/modules/tasks/schemas.py` —
  докстринг `TaskUpdate`.
- `app/templates/tasks/index.html`: ветка `{% elif moved == "in_progress" %}` —
  «Изменения сохранены. Выбран исполнитель — карточка перенесена
  в «В работе».»
- `app/static/js/tasks.js`: только комментарий у `applyAssignee` (код уже
  писал «Без исполнителя» при `assignee_id: null`); поведение не менялось,
  версия статики не поднималась.
- `docs/modules/tasks.md`: таблица маршрутов (`?moved=in_progress`, правила
  `task_update`/`task_move`) и абзацы о правилах столбцов.
- `tests/test_tasks.py` (новый, 14 тестов): сохранение из очереди с
  исполнителем → «В работе» (по сроку), без исполнителя — остаётся, смена
  исполнителя вне очереди, снятие исполнителя → очередь, перенос в очередь из
  «В работе» и «Проверки» снимает исполнителя, перенос из очереди назначает
  автора, перенос между остальными столбцами сохраняет исполнителя; HTTP:
  `moved=in_progress`/`moved=queue`, `/tasks/move/{id}` с `assignee_id: null`,
  сообщения доски.
- Проверено: `pytest tests/test_settings.py -q` — 31 passed (baseline до
  правок), `pytest tests/test_tasks.py -q` — 14 passed. Миграции не нужны
  (схема БД не менялась).

## 19.12.2026 — «Ответы из Росреестра»: встречный импорт — предупреждение вместо дублирования

Требование: не допускать одновременного импорта ответов двумя операциями
(«Проверить почту» и «Загрузить ZIP» или два одновременных прохода) —
встречная операция не начинается, раздел показывает предупреждение; кнопки
остаются активными (без `disabled`).

- `app/services/rosreestr_response_service.py`: `import_files` — обёртка над
  `_mail_sync_lock` (тот же ключ `MAIL_SYNC_LOCK_KEY`, что у `sync_mailbox`):
  занятый замок → `RosreestrSyncResult(busy=True)` без обработки файлов
  (строка INFO в журнал), прежнее тело вынесено в `_import_files_locked`.
  Новая константа `UPLOAD_BUSY_MESSAGE` = «Загрузка файлов уже идёт —
  повторите через минуту»; комментарий к ключу и docstring `_mail_sync_lock`
  теперь говорят об импорте ответов целиком (почта и ZIP/XML).
- `app/web/rosreestr_routes.py`: `rosreestr_upload` при `result.busy` —
  редирект `303` на `/rosreestr/?error=Загрузка файлов уже идёт — повторите
  через минуту` (без `uploaded=1`); docstring обеих кнопок-маршрутов
  дополнены общим замком.
- `app/schemas/rosreestr.py`: docstring `RosreestrSyncResult` — `busy`
  означает и встречную проверку почты, и встречную загрузку ZIP/XML.
- `tests/test_rosreestr.py`: `test_html_upload_reports_busy_while_import_runs`
  (занятый `pg_advisory_lock(MAIL_SYNC_LOCK_KEY)`: `import_files` отдаёт
  `busy=True`/`scanned=0`/`added=0`, `POST /rosreestr/upload` — `303` с
  баннером и без `uploaded=1`/`added=`, строк в БД нет; после снятия замка
  тот же файл импортируется). Проверено: `pytest tests/test_rosreestr.py -k
  busy` — 2 passed; полный прогон `pytest tests/test_rosreestr.py
  tests/test_mail_settings.py -q` — 187 passed, 7 skipped (JUnit: tests=194,
  failures=0, errors=0).
- Документация: `docs/modules/rosreestr.md` (кнопки и таблица маршрутов),
  `README.md`.

## 19.12.2026 — «Ответы из Росреестра»: окно со списком PDF у кнопки «Просмотр документа»

Требование: если в архиве ответа несколько PDF (например, «Документ…» и
«Уведомление о получении ответа»), кнопка-глаз открывает не первый файл сразу,
а окно со списком всех PDF архива. Левый верхний угол окна — в левом верхнем
углу нажатой кнопки; не помещается под кнопкой — окно раскрывается вверх
(нижний край на уровне верхнего края кнопки, не выше 8px от края экрана).
Каждая строка — ссылка на свой PDF в новой вкладке. Один PDF — окна нет, кнопка
открывает файл сразу, как раньше. Окно работает в списке «Ответы из Росреестра»,
в карточке ответа и на вкладке «Росреестр» карточки дела.

- `app/services/file_preview.py`: ссылка теперь подписывает и запись архива —
  `sign_path(path, ttl_seconds, member="")` кладёт `member` в payload после
  перевода строки; `verify_target(token)` возвращает `(path, member)` (`None` —
  подделка, срок или файла нет), `verify_token` остался прежним (`Path` /
  `None`). Новые `pdf_entries(path)` (пары «подпись, запись ZIP»; у отдельного
  PDF — одна пара с пустой записью), `pdf_links(path)` (пары «подпись, адрес»
  на каждый PDF архива) и `_url(path, member)`; `pdf_from_file(path, member=None)`
  отдаёт выбранную запись ZIP (`None` — запись не PDF / не найдена). Порядок
  PDF прежний: «Документ…» раньше «Уведомления…».
- `app/web/files_routes.py`: `GET /files/archive-pdf` берёт из токена
  `(path, member)` (`verify_target`) и отдаёт выбранный PDF (`pdf_from_file`
  в `asyncio.to_thread`); 404 «Ссылка устарела или файл не найден» /
  «В файле нет PDF-документа» — как раньше.
- `app/services/rosreestr_response_service.py`: `preview_links(items)` заменён
  на `preview_files(items)` — словарь `id → [(подпись, адрес), …]` по всем PDF
  архива (`file_preview.pdf_links`); ответы без архива или без PDF в словарь не
  попадают.
- `app/web/rosreestr_routes.py` (`rosreestr_list` — один расчёт через
  `asyncio.to_thread` на страницу, `rosreestr_detail` — `file_preview.pdf_links`
  для своего архива) и `app/web/routes.py` (`cases_detail`, вкладка «Росреестр»)
  передают в шаблоны `preview_files`.
- Шаблоны: `rosreestr/list.html` — `href` кнопки-глаза остаётся адресом первого
  файла (запасной путь без скрипта), при нескольких PDF у кнопки
  `data-pdf-list="pdf-list-{id}"`, рядом скрытый `ul.case-files[id]` со ссылками
  на каждый PDF; то же в `rosreestr/detail.html` (`pdf-list-detail`) и
  `cases/detail.html` (вкладка «Росреестр», `id="pdf-list-{id}"`); в каждом
  шаблоне одно окно `dialog.modal.modal--pdf#pdf-list-dialog` с
  `ul[data-pdf-list-items]` и подключение `js/pdf-list.js?v=1`.
- `app/static/js/pdf-list.js` (новый, ES5): клик по кнопке с `data-pdf-list`
  (в том числе по иконке внутри) копирует строки скрытого списка в окно и
  открывает его `showModal()`; `left`/`top` — левый верхний угол кнопки
  (`getBoundingClientRect`), не помещается вниз — окно поднимается вверх от
  кнопки (отступ 8px от края экрана); клик по подложке закрывает окно, клик по
  строке открывает PDF в новой вкладке и закрывает окно; Ctrl/Cmd/Shift/Alt не
  перехватываются; после закрытия фокус возвращается на кнопку. Без
  `<dialog>`/`showModal` скрипт ничего не делает — ссылка работает как обычная.
- `app/static/css/styles.css`: `.modal--pdf` (`position: fixed; inset: auto;
  margin: 0; width: min(420px, calc(100% - 32px)); padding: 12px 18px`) снимает
  браузерное центрирование `<dialog>`; `app/templates/base.html` —
  `styles.css?v=65`.
- Тесты: `tests/test_file_preview.py` — +3 (`test_token_keeps_zip_member`,
  `test_pdf_links_and_member_selection`, `test_archive_pdf_opens_member_from_link`);
  `tests/test_rosreestr.py::test_pdf_list_popup_for_several_pdfs` — список,
  карточка ответа и вкладка дела: кнопка, скрытый список, окно и скрипт на
  странице, строки в порядке «документ → уведомление», каждая ссылка открывает
  свой PDF; у вкладки дела сверяются цели ссылок через
  `file_preview.verify_target` (токен подписывает метку времени заново, поэтому
  адреса строк буквально различаются).
- Документация: `docs/modules/file_preview.md`, `docs/modules/rosreestr.md`,
  `docs/modules/cases.md` (вкладка «Росреестр»: `preview_files` вместо
  устаревшего `preview_urls`/`preview_links`, окно списка PDF),
  `PROJECT_MAP.md`, `memory-bank/activeContext.md`, `memory-bank/progress.md`.

Проверки: `node --check app\static\js\pdf-list.js` — без ошибок; полный прогон
`tests` — 338 passed, 7 skipped (0:05:23), до него одиночный
`tests/test_rosreestr.py::test_pdf_list_popup_for_several_pdfs` — passed.

## 19.12.2026 — «Ответы из Росреестра»: перебор XML и переименование выписки после регистрации

- **Несколько XML в архиве.** `app/adapters/rosreestr_parser.py`: вместо
  `_read_zip_xml` (строго первый по алфавиту) — `_zip_xml_members` и перебор
  в `parse_attachment`: XML идут по алфавиту, пока не определится тип
  документа; битые и слишком большие пропускаются (причина — в
  предупреждениях). Тип не определён ни у одного — берётся первый успешно
  разобранный (`doc_type = None`); все битые — `ParseError` с прежним
  текстом. Предупреждения: «в архиве несколько XML-файлов (N), взят первый:
  …» (первый по алфавиту подошёл), «… взят первый с определённым типом: …»
  (пришлось перейти к следующему), «пропущены XML-файлы: …».
- **Переименование файлов выписки после регистрации.** Новая чистая функция
  `rosreestr_parser.rename_after_reg_members(data)`: комплект Росреестра из
  четырёх файлов (`report-…-02-01[0].xml`, `… ЭП.pdf`, `… .xml.sig`,
  `… ЭП.pdf.sig`) получает имена `ФИО.xml`, `ФИО.ЭП.pdf`, `ФИО.xml.sig`,
  `ФИО.ЭП.pdf.sig`; ФИО — `recipient_statement` того же XML (прямой ребёнок
  корня; проверено на 13 реальных архивах «Выписка рег. прав.» из `Test_zip` —
  у всех 4 файла и полное ФИО; у справок там же «…, нотариус» — хвост после
  запятой отрезается, запрещённые Windows символы снимаются
  `core.case_folder.clean_name`). Занятые имена нумеруются без пробела —
  `ФИО(1).pdf`, сравнение без учёта регистра; неполный набор (нет всех
  четырёх файлов), повтор роли и набор без ФИО не меняются. ZIP
  пересобирается с сохранением `date_time`, сжатия и атрибутов записей;
  нечего менять / не ZIP / битый архив — возвращаются исходные байты.
  Константа `AFTER_REG_DOC_TYPES` — оба типа: «Выписка после регистрации»
  (старый формат) и «Выписка после регистрации:» (новый).
- **Подключение.** `app/services/rosreestr_response_service.py`:
  `_renamed_archive()` читает галку `rename_archive_members`
  (`mail_settings.processing_settings()`), `import_attachment` вызывает её
  в `asyncio.to_thread` для `doc_type in AFTER_REG_DOC_TYPES` и сохраняет
  переписанный архив (`save_archive`) — новые имена попадают в скачивание,
  список файлов архива, превью и копию в папку дела; отпечатки и дубли
  считаются по исходному вложению. Ошибка переименования импорт не отменяет
  (лог `exception`, архив сохраняется как есть). Ранее сохранённые архивы
  не переписываются.
- Обновлены docstring `adapters/rosreestr_parser.py`,
  `services/mail_settings.py`, `docs/modules/rosreestr.md`,
  `rosreestr_rules.md` (§12: несколько XML, битый XML).
- Тесты `tests/test_rosreestr.py`: перебор XML (неизвестный первый →
  выписка второй, битый первый → валидный второй, все неизвестные, все
  битые), переименование (оба формата, дубль `(1)` без учёта регистра,
  «, нотариус», нет ФИО, неполный набор, сохранность `date_time`, не-ZIP и
  битый вход), интеграционный `test_import_renames_after_reg_archive_by_setting`
  (галка выключена/включена, повтор письма).

**Проверки:** `python -m compileall -q app` — 0; `git diff --check` — чисто;
`pytest tests/test_rosreestr.py tests/test_mail_settings.py -q` — 191 passed,
7 skipped (папки `Test`/`test-zip` на машине отсутствуют), EXIT=0; скрипт по
13 реальным архивам `Test_zip` — комплекты переименованы, повторный разбор
определяет тип, `archive_date` сохранена. Портал (uvicorn) не перезапускался.

## 19.12.2026 — «Ответы из Росреестра»: правки блока «Обработка ответов»

- Поле «минут» рядом с галкой «Проверять почту автоматически»: ширина 90px
  теперь применяется в браузере — добавлен `min-width: 0` (снимает браузерный
  минимум текстового поля ~180px, из-за которого поле было шире заданного и
  подпись рядом переносилась). 90px — в восемь раз меньше растянутого на всю
  строку поля.
- Подпись галки автопроверки — в одну строку (`.mail-processing__check-text`
  с `white-space: nowrap`), на две строки не рвётся.
- Все настройки блока вступают в силу после нажатия «Сохранить настройки
  обработки», включая «Проверять почту автоматически»: в
  `app/services/rosreestr_scheduler.py` запущенный планировщик запоминается в
  модуле (`_scheduler`), `start_scheduler()` останавливает прежний, новый
  `reload_scheduler()` перезапускает автопроверку по сохранённым настройкам;
  `app/modules/settings/routes.py` (`settings_rosreestr_mail_processing`)
  вызывает `reload_scheduler()` после сохранения; `app/main.py` —
  `start_scheduler()`/`stop_scheduler()` без локальной ссылки. Перезапуск
  портала больше не нужен, тексты баннера и подсказки обновлены.
- `app/static/css/styles.css`, `app/templates/base.html` (`styles.css?v=64`).

Документация: `README.md`, `docs/modules/rosreestr.md`. Проверки по просьбе
пользователя не запускались — проверяет сам.

## 19.12.2026 — «Ответы из Росреестра»: общий блок «Обработка ответов»

Четыре настройки обработки ответов вынесены из карточки ящика в отдельный блок
«Обработка ответов» (`#mail-processing`) над «Сохранёнными ящиками» — они общие
для раздела и действуют на все ящики: «Привязывать ответ к наследственному делу
автоматически», «Скачивать файл ответа в папку наследственного дела» (вторая
без первой не включается), «Переименовывать файлы внутри архива для выписок,
пришедших после регистрации права (перехода права)» (пока только хранится,
к скачанным архивам не применяется) и «Проверять почту автоматически» + поле
«минут» (1–1440, по умолчанию 30). Новый интервал автопроверки начинает
действовать после перезапуска портала.

`app/services/mail_settings.py` — `MailProcessingSettings`,
`processing_settings()` и `save_processing_settings()` хранят общие настройки
в разделе `settings` файла `config/rosreestr/mail.json` (документ —
`{"accounts": [...], "settings": {...}}`); старый файл без раздела `settings`
читается как раньше: галки `auto_link`/`auto_copy_to_case` — из основного
ящика, автопроверка — по `MAIL_POLL_INTERVAL_MINUTES` (0 — выключена).
`autolink_enabled()` читает общие настройки; `add_account`/`update_account`
галками больше не занимаются. `app/services/rosreestr_link_service.py`
(`autolink_response`, `link_manual`) и `app/services/rosreestr_scheduler.py`
(`start_scheduler`) читают общие настройки раздела.

`app/modules/settings/schemas.py` — `MailAccountInput` без галок;
`MailProcessingInput` — четыре настройки и поле «минут» (целое 1–1440, пустое
значение — «не менять»), вторая галка без первой снимается (`normalize_flags`).
`app/modules/settings/routes.py` — новый маршрут
`POST /settings/rosreestr-mail/processing` (баннер `?processing=1`, ошибка
минут — `400` с формой); создание и правка ящика галки не принимают.

`app/templates/_rosreestr_mail_panel.html` — блок `#mail-processing` перед
«Сохранёнными ящиками», у ящика убраны галки и колонка «Обработка ответов»;
`app/static/js/rosreestr-mail.js` — связка галок («копия в папку дела» без
автопривязки недоступна), доступность поля «минут» (только при галке
автопроверки) и фильтр нецифровых символов; `app/static/css/styles.css`,
`app/templates/base.html` (css v=63), `app/templates/settings/index.html`
(скрипт v=2). Документация: `README.md`, `docs/modules/rosreestr.md`,
`docs/modules/settings.md`.

**Проверки:** `python -m pytest tests/test_mail_settings.py -q` — 54 passed,
1 skipped (планировщик: в venv нет APScheduler); `compileall app tests` — ok;
Jinja-разбор всех шаблонов — ok; `node --check app/static/js/rosreestr-mail.js`
— ok.

## 18.12.2026 — «Ответы из Росреестра»: один проход проверки почты и отпечатки в базе

Инцидент: письма 452741 (`back16.prod.lk`) и 452742 (`back15.prod.lk`) с одним
документом по разным ссылкам дали две строки `rosreestr_responses` — 213
и 214 с разницей 239 мс, оба `message_id` — `…@back…#0`. Причина — два
одновременных прохода `sync_mailbox`: планировщик запускается в каждом
экземпляре портала (`start.bat` и `start.bat 8010` на одной базе и одной
папке `config/rosreestr`), кнопка «Проверить почту» может нажаться
в двух вкладках, а историю (`recent_links`/`recent_files`) проход читает
один раз до подключения к IMAP; `max_instances=1` планировщика ручную
кнопку не покрывает. Вторая слабость — `recent_files.json` помнит только
10 последних файлов, поэтому задержавшийся дубль импортировался снова.

`app/services/rosreestr_response_service.py` — `_mail_sync_lock()`:
advisory-lock PostgreSQL (`pg_try_advisory_lock(0x524F5353)`) на отдельном
соединении движка (`db.bind.connect()`), а не на сессии (`db` коммитится
после каждого файла и возвращает соединение в пул); снимается
`pg_advisory_unlock` в `finally`. `sync_mailbox` — обёртка над блокировкой:
занятый ключ → `RosreestrSyncResult(busy=True)` без подключения к IMAP;
прежнее тело вынесено в `_sync_mailbox_locked` и получает отпечатки из базы
(`repository.list_content_hashes`) в `fetch_attachments(..., known_hashes=)`.
`import_attachment` пишет отпечатки содержимого (`describe_archive` →
`repository.save_content_hashes`) перед коммитом; у письма отпечаток уже
посчитан при проверке (`MailAttachment.identity_hashes`), у ручной загрузки
считается здесь. `MAIL_SYNC_BUSY_MESSAGE` — текст баннера.

`app/schemas/rosreestr.py` — `RosreestrSyncResult.busy: bool = False`.
`app/adapters/mail_receiver.py` — `fetch_attachments(..., known_hashes=())`
(добавляются к `history_hashes(recent_files)`), `MailAttachment.identity_hashes`.
`app/models/rosreestr.py` — модель `RosreestrResponseHash`
(`rosreestr_response_hashes`: `sha256` PK, `response_id` FK ON DELETE CASCADE,
`created_at`), импорт в `app/models/__init__.py`. `app/repositories/
rosreestr_repository.py` — `list_content_hashes()`, `save_content_hashes()`
(`pg_insert … ON CONFLICT (sha256) DO NOTHING`: отпечаток остаётся за первым
ответом).

`alembic/versions/0012_rosreestr_response_hashes.py` — таблица, индекс
`ix_rosreestr_response_hashes_response_id`, FK `fk_rosreestr_response_hashes_response_id`
и бэкфилл по сохранённым архивам (`stored_path` → `describe_archive`,
`ON CONFLICT DO NOTHING`, отсутствующий файл пропускается); `downgrade`
удаляет индекс и таблицу.

`app/web/rosreestr_routes.py` — при `busy` редирект `303` на
`/rosreestr/?error=Проверка почты уже идёт — повторите через минуту` (без
`synced=1`). `app/services/rosreestr_scheduler.py` — при `busy` строка INFO
в журнал.

`tests/test_rosreestr.py` — заглушки `fetch_attachments` получили
`known_hashes`; новые тесты: `test_fetch_skips_letter_known_by_content_hashes`
(дубль ловится отпечатком без истории), `test_import_saves_content_hashes_and_delete_frees_them`
(запись отпечатка и снятие при удалении ответа), `test_sync_reports_busy_while_another_pass_runs`
(API `busy=true`, HTML-баннер, после снятия блокировки проход идёт).
`tests/test_mail_settings.py` — заглушки обновлены; новые тесты:
`test_sync_passes_db_content_hashes_after_history_loss` (отпечатки из базы при
пустом `recent_files.json`), `test_sync_returns_busy_while_another_pass_runs`
(занятый advisory-lock → `busy=True`, после освобождения — работа).
Документация: `docs/modules/rosreestr.md`, `README.md`.

**Рабочая БД.** `alembic upgrade head`: `0012` применена, бэкфилл 116 ответов
→ 207 отпечатков; без отпечатков остались ровно дубли 214, 194, 174 (их
отпечатки остались за 213, 140, 141). Удалены дубли: 214 (пара 213, письмо
452741), 194 (пара 140, ручная загрузка), 141 (пара 174 — оставлен ответ,
связанный с делом 1707; отпечаток пары после удаления возвращён ответу 174
через `save_content_hashes`). Итог: 113 ответов, 207 отпечатков, ответов без
отпечатков нет. Живая проверка: два одновременных `sync_mailbox` — проход-1
`scanned=4, added=1, skipped=3, errors=[]` (письма 452741/452742 пропущены,
новая пара 452758/452759 дала один ответ 216, второй файл — дубль),
проход-2 `busy=True`; UNSEEN после проверки — 0, в базе 114 ответов.

**Проверки:** `python -m compileall -q app alembic tests` — 0;
`git diff --check` — чисто; `alembic check` — «No new upgrade operations
detected»; `pytest tests/test_rosreestr.py tests/test_mail_settings.py
tests/test_rosreestr_fingerprint.py` — 173 passed, 6 skipped.
Работающие серверы нужно перезапустить — они держат старый код в памяти.

## 18.12.2026 — «Ответы из Росреестра»: без фразы об ориентире в адресе и имени

Требование: исключить из формируемого имени документа служебную фразу
«Местоположение установлено относительно ориентира, расположенного в границах
участка. Почтовый адрес ориентира:» — в том числе из имени файла при скачивании,
для новых и уже сохранённых ответов; фразу убрать и из поля «Адрес объекта».

`app/adapters/rosreestr_rules.py` — `ADDRESS_PREFIX_RE` (без учёта регистра;
после «ориентира» допускаются «:», «.» и «-» — в имени файла Windows двоеточие
уже заменено дефисом) и `strip_address_prefix()`; `display_name()` вырезает
фразу из хвоста-адреса. `app/adapters/rosreestr_parser.py` —
`_readable_address()` возвращает адрес без фразы (и из `readable_address`,
и из запасного `position_description`): чистыми становятся
`rosreestr_responses.address` и `properties.address`.
`app/adapters/mail_receiver.py` — `_short_address()` и `_sanitize_name()`
вырезают фразу через `strip_address_prefix()`, поэтому она не попадает в имя
файла при скачивании и в `rename_by_rules` (вырезается до обрезки по лимиту
180 символов, адрес больше не теряется). `app/services/rosreestr_files.py` —
`download_name()` чистит `fallback` (сохранённое имя), поэтому уже сохранённые
ответы получают имя без фразы без изменения `file_name` в БД.

`alembic/versions/0010_rosreestr_address_prefix.py` — миграция (PostgreSQL,
down_revision `0009_person_rights_fio`): чистит `address` в
`rosreestr_responses` и `properties`; `display_name` у строк с фразой
собирается заново как «заголовок типа + сокращённый адрес» (возвращает и
адрес, обрезанный прежним лимитом; «Российская Федерация» убирается,
«Республика» → «Респ.») либо фраза вырезается из имени; `file_name` не
меняется; `downgrade` — no-op; повторный запуск безопасен. На рабочей БД:
очищены 6 ответов (id 108, 121, 124, 125, 202, 203) и 2 объекта (id 14, 19),
`alembic downgrade 0009` + `upgrade head` повторно ничего не изменили,
версия — `0010_rosreestr_address_prefix`.

`alembic/versions/0011_rosreestr_file_name_prefix.py` — миграция (PostgreSQL,
down_revision `0010_rosreestr_address_prefix`): у сохранённых строк с фразой
в `file_name` имя собирается заново по правилам нового импорта
(`_template_file_name` + `_finalize_name`): `<тип>_<дата из прежнего
имени>_<тип объекта>_<полный адрес>` — «Российская Федерация» убирается,
«Республика» → «Респ.», запрещённые символы (включая «/» в «з/у», «с/с.»)
→ «-», пробелы схлопнуты, краевые « .-» сняты, лимит 180 символов с прежним
расширением `.zip`/`.xml`; без типа или объекта фраза вырезается из
`file_name`. Тип берётся из `doc_type` строки (как в `display_name`),
`downgrade` — no-op, повторный запуск безопасен. На рабочей БД пересобраны
5 ответов (id 121, 124, 125, 202, 203 — у 202 и 203 адрес теперь полный),
фраз в `file_name` не осталось; `downgrade 0010` + `upgrade head` ничего не
изменили, версия — `0011_rosreestr_file_name_prefix`.

`tests/test_rosreestr.py` — 6 новых тестов:
`test_display_name_drops_orientation_prefix`,
`test_short_address_drops_orientation_prefix`,
`test_parse_address_drops_orientation_prefix` (оба тега адреса),
`test_rename_by_rules_drops_orientation_prefix`,
`test_download_name_drops_orientation_prefix_from_fallback`,
`test_import_stores_address_without_orientation_prefix`. Документация:
`docs/modules/rosreestr.md`, `rosreestr_rules.md` (раздел 11).
**Проверки:** `python -m compileall -q app alembic tests` — 0;
`git diff --check` — чисто; `pytest tests/test_rosreestr.py` — 114 passed,
6 skipped; полный `pytest` — 302 passed, 6 skipped.

## 18.12.2026 — «Ответы из Росреестра»: заголовки и тип объекта в имени при скачивании

Требование: у «Выписки из ЕГРН об объекте» в имени файла при скачивании вместо
«Выписка» писать «Выписка об объекте» (пример:
`Выписка об объекте 2026-12-18_Зем.участок_ул. Ягодная, з-у 1.zip`); у всех
типов документов заменять «Земельный участок» в имени на «Зем.участок»
(`Выписка о правах 2026-12-18_Зем.участок_ул. Ягодная, з-у 1.zip`).

`app/adapters/mail_receiver.py` — `DOWNLOAD_TITLES` дополнена
`DOC_TYPE_EXTRACT: "Выписка об объекте"` (рядом с «Выписка рег. прав.» →
«Выписка о правах» — эта замена сделана ранее в тот же день), добавлена
таблица `DOWNLOAD_OBJECT_TYPES` («Земельный участок» → «Зем.участок»); обе
применяются в `short_download_name()`. Парсер (`RECORD_TYPES`), БД
(`object_type`), имя по шаблону раздела 11 (`rename_by_rules`, `_template_file_name`),
`display_name` и колонка «Объект» не менялись — на экране, в БД и в сохранённом
имени тип остаётся полным, миграция не нужна.
`tests/test_rosreestr.py` — хелпер `land_extract()` и тесты
`test_download_file_name_renames_object_extract_land`,
`test_short_download_name_shortens_land_object_type` (имя по шаблону и
`display_name` сохраняют «Земельный участок»); `docs/modules/rosreestr.md`,
`rosreestr_rules.md` — правило имени при скачивании. **Проверки:** `py_compile`,
`git diff --check` — чисто; `pytest tests/test_rosreestr.py` — 108 passed,
6 skipped (нет реальных архивов на машине); uvicorn 8000/8010 перезапущены,
`/auth/login` — 200, `/rosreestr/` — 303 на вход.

## 18.12.2026 — «Настройки → Наследственные дела»: убрано предупреждение про Access

Требование: в «Настройках» → «Наследственные дела» убрать строку-предупреждение
«База открыта в Access: закройте её перед импортом, иначе часть данных может
быть не видна.».

`app/templates/_inheritance_cases_panel.html` — удалён блок
`{% if inheritance_status.source_in_use %}` с этой строкой; признак
`source_in_use` в `app/modules/inheritance_export/service.py` (`_source_is_open`
по `.ldb`/`.laccdb`) остался, в разметке не выводится. **Проверки:** разбор
Jinja-шаблона, `git diff --check` — чисто, `pytest tests/test_settings.py` —
31 passed.

## 17.12.2026 — «Связь с Google Календарём»: выбор файла ключа окном Windows

Требование: в «Настройках» → «Связь с Google Календарём» убрать браузерную
кнопку выбора файла (`type="file"`) и поставить серверную кнопку «Выбрать
файл» — стандартное окно Windows на компьютере портала, как в
«Наследственных делах» («Выбрать файл» + «Проверить и сохранить»).

Причина: браузер отдаёт только имя файла, полного пути нет, а ключ
OAuth-клиента (`client_secret_*.json`) должен лежать на компьютере портала —
там же, где выполняется вход в Google.

`app/templates/_google_calendar_panel.html` — форма без
`enctype="multipart/form-data"` и без `type="file"`; поле «Файл
client_secret_*.json» (`id="google_credentials_path"`,
`name="credentials_path"`); кнопки «Выбрать файл» (основная, `btn--primary`,
`formaction` → `/settings/google-calendar/credentials/pick`) и «Загрузить
ключ» (вторичная, `btn--ghost`, `POST .../credentials`); предупреждения
`google_cancelled` и `google_failed`.

`app/modules/settings/routes.py` — адреса `GOOGLE_CALENDAR_CREDENTIALS_URL` /
`GOOGLE_CALENDAR_CREDENTIALS_PICK_URL`; `POST .../credentials` принимает
`credentials_path`; новый `POST .../credentials/pick` —
`folder_dialog.pick_file(description=…, start_dir=…,
file_filter="Ключ OAuth-клиента (*.json)|*.json|Все файлы (*.*)|*.*")`, отмена →
`?cancelled=1`, `FolderDialogError` → `?failed=1`; общий
`_save_google_credentials` читает файл на машине портала
(`MAX_CREDENTIALS_SIZE + 1`) и проверяет через
`google_calendar.save_credentials`; `_google_credentials_start_dir` — папка
пути из поля или «Загрузки».

`tests/test_settings.py` — 8 новых тестов (разметка панели без `type="file"`
и порядок кнопок, выбор файла, стартовая папка, отмена, ошибка окна,
сохранение по пути, плохие пути → 400, аноним → вход).
**Проверки:** `pytest tests/test_settings.py -q` — 31 passed (PostgreSQL поднят
`scripts\start_pg.bat`).

Документы: `docs/modules/settings.md`, `docs/modules/google_calendar.md`,
`SetupCal.md`, `.cline/ARCHITECTURE.md` (маршрутов settings — 29).

## 17.12.2026 — «Ответы из Росреестра»: переход в карточку дела открывает вкладку «Росреестр»

Требование: при переходе из раздела «Ответы из Росреестра» в карточку
наследственного дела — по номеру дела в столбце «Дело» списка или кнопкой
«Открыть дело» в карточке ответа — активной должна быть вкладка «Росреестр»,
а не «Подробно».

Причина: обе ссылки вели на `/cases/{id}` без параметра, а `cases_detail`
без `tab` показывает «Подробно». Сам маршрут уже умеет `?tab=rosreestr`
(`tab_name == "rosreestr"` → `is_rosreestr` в `cases/detail.html`), поэтому
менялись только адреса ссылок.

`app/templates/rosreestr/list.html` — ссылка столбца «Дело» ведёт на
`/cases/{{ item.case_id }}?tab=rosreestr`.

`app/templates/rosreestr/detail.html` — кнопка «Открыть дело» ведёт на
`/cases/{{ case.id }}?tab=rosreestr`.

Маршруты (`app/web/routes.py`, `app/web/rosreestr_routes.py`), стили и
скрипты не менялись; версии статики не поднимались; миграций нет.

`tests/test_rosreestr.py` — новый тест `test_links_to_case_open_rosreestr_tab`:
ручная привязка ответа к делу, в списке — `<a class="table__link"
href="/cases/{id}?tab=rosreestr">`, в карточке ответа — `<a class="btn
btn--primary" href="/cases/{id}?tab=rosreestr">Открыть дело</a>`, голого
`href="/cases/{id}"` нет, переход по ссылке открывает «Ответы из
Росреестра» в карточке дела.

Проверка: `pytest tests/test_rosreestr.py::test_links_to_case_open_rosreestr_tab`
+ `test_html_list_detail_and_case_tab`, `test_html_link_form_by_number`,
`test_manual_link_and_unlink` — 3 passed до правок (baseline), 4 passed после.

Документы: `PROJECT_MAP.md` §9 (новая подсказка «Ссылка в карточку
наследственного дела из другого раздела»), `docs/modules/rosreestr.md`
(столбец «Дело» и кнопка «Открыть дело»), `memory-bank/activeContext.md`
(«Последние изменения»).

## 17.12.2026 — «Ответы из Росреестра»: выписки после регистрации двух форматов

Требование: в разделе «Ответы из Росреестра» архивы `test-zip/RegOld` должны
получать тип «Выписка после регистрации», `test-zip/RegNew` — «Выписка после
регистрации:» (с «:» в конце), как в `test_zip.txt`; архивы `test-zip/EGRN`
остаются «Выпиской рег. прав.».

Причина: у всех 19 архивов корень `extract_base_params_room/land`, поэтому
`ROOT_TAG_MAP` относил их к одному типу. Вид выписки различается структурой
XML (не именем файла и не текстом): новый формат —
`details_statement/group_lower_requisites` или `record_info/record_number`;
старый — у корня нет `guid`/`qr` и нет `registration_number`; отсутствие
атрибутов само по себе не признак (часть выписок ЕГРН тоже без них).

`app/adapters/rosreestr_rules.py` — новые внутренние ключи
`DOC_TYPE_RIGHTS_AFTER_REG` / `DOC_TYPE_RIGHTS_AFTER_REG_NEW` (равны
отображаемым именам, в `DOCUMENT_TYPES` стоят сразу после «Выписка рег.
прав.»), `DISPLAY_TITLES`, `COLON_PREFIXES`, признаки структуры
`AFTER_REG_NEW_MARKERS`, `AFTER_REG_EGRN_ATTRS`, `REGISTRATION_NUMBER_TAIL`;
`classify_document(root_tag, paths, attributes)` уточняет тип
`extract_base_params_*` (метод `structure`); `display_name` узнаёт заголовок
`Выписка после регистрации-<дата>` (двоеточие заменено дефисом).

`app/adapters/rosreestr_parser.py` — `_document_paths` обходит XML и отдаёт
пути элементов, `parse_attachment` передаёт их и имена атрибутов корня
в `classify_document`.

`app/adapters/mail_receiver.py` — `_typed_head`: у типа с «:» дата
отделяется дефисом (`Выписка после регистрации-2026-12-16_Помещение_…zip`),
используется в `_template_file_name` и `short_download_name`; старый формат —
`Выписка после регистрации_<дата>_…`.

`tests/test_rosreestr.py` — 9 схем → 7 типов, порядок фильтра и подписи,
синтетические `AFTER_REG_OLD_XML` / `AFTER_REG_NEW_XML`, имена скачивания
и экрана, реальные архивы `test-zip/EGRN|RegOld|RegNew` со сверкой
с `test_zip.txt`; в `VYPISKA_XML` и `vypiska_with_address` добавлен
`registration_number`.

Документация: `docs/modules/rosreestr.md`, раздел «Дополнение портала»
в `rosreestr_rules.md`, комментарий в `app/models/rosreestr.py`.
Проверено: `pytest tests/test_rosreestr.py` — 109 passed, 2 skipped
(нет папки `Test` и одного PDF-архива); временный скрипт сверил все 19
архивов `test-zip` с `test_zip.txt` — 0 расхождений. Миграций, правок
шаблонов, стилей и зависимостей нет: `doc_type` — `String(100)`, фильтр
и карточка читают типы из `rosreestr_rules`; уже импортированные строки
не переклассифицируются.

## 17.12.2026 — кнопка «Открыть»: окно проводника поверх всех окон

Требование: на вкладке «Запросы» карточки наследственного дела при нажатии
«Открыть» проводник Windows должен открываться поверх всех окон — до правки
он уходил под активное окно браузера.

Причина: проводник запускает фоновый процесс сервера (`os.startfile`), а без
прав переднего плана Windows не отдаёт ему передний план — окно появляется
под активным окном браузера.

`app/core/case_folder.py` — подъём окна средствами `ctypes` (Win32), без новых
зависимостей и только на Windows: `_explorer_windows()` перечисляет окна
проводника (`EnumWindows`, классы `CabinetWClass`/`ExploreWClass`,
`hwnd → заголовок`); `_match_new_explorer_window(before, after, title)` (чистая
функция) ищет новое окно с именем папки дела в начале заголовка
(«<имя папки> — Проводник»), иначе — любое новое окно проводника;
`_raise_window(hwnd)` — `ShowWindow(SW_RESTORE)`,
`SetWindowPos(HWND_TOPMOST → HWND_NOTOPMOST)`, `SetForegroundWindow` после
нажатия и отпускания Alt (`keybd_event` — обход foreground-lock);
`_bring_explorer_to_front(title, before, timeout=3.0)` опрашивает окна каждые
0.15 с и глотает ошибки Win32 (`OSError`, `AttributeError`,
`ctypes.ArgumentError`): папка уже открыта, подъём окна не должен давать
ошибку. `open_folder` запоминает окна до `_start_file`, после — поднимает
нужное; `_start_file` остаётся точкой подмены в тестах. `app/web/routes.py` —
только docstring `cases_open_folder`. Миграции не нужны.

`tests/test_cases.py` — в `test_html_open_case_folder` подменён
`_bring_explorer_to_front` (иначе ожидание 3 с) и проверяется, что передано
имя папки; новый `test_match_new_explorer_window` (совпадение по имени,
fallback на любое новое окно, новых окон нет). Прогон
`pytest tests/test_cases.py -k "folder or requests_tab"` — 13 passed; до
правок три целевых теста — passed. Живая проверка на машине портала: после
`_start_file` + `_bring_explorer_to_front` новое окно проводника с заголовком
«<имя папки> — Проводник» появилось и стало окном переднего плана
(`GetForegroundWindow`). Сервер на 8000 после правок перезапущен (uvicorn без
`--reload` держал старый код); экземпляр на 8010 не трогали. Вне области
задачи: «Резервное копирование → Открыть папку» (`modules/backup/routes.py`)
и трей (`desktop/launcher.py`).

Документация: `docs/modules/cases.md`, `memory-bank/activeContext.md`.

## 17.12.2026 — «Проверить почту»: спиннер отодвинут от кнопки втрое

Требование: в разделе «Ответы из Росреестра» расстояние между индикатором
загрузки и кнопкой «Проверить почту» увеличить в три раза; сама кнопка
остаётся на месте.

`app/static/css/styles.css` — в `.registry-sync` зазор `gap: 8px` → `24px`
(больше это правило нигде не используется: в импорте дел из
`cases/export.html` — свой контейнер, общий только `.sync-loader`).
Кнопка не сдвигается, потому что группа `.registry-actions` прижата
к правому краю шапки (`margin-left: auto`): форма со спиннером растёт
влево, спиннер отъезжает на 16px, а «Проверить почту» и «Загрузить ZIP»
остаются на прежних местах. Комментарии к правилам обновлены.
`app/templates/base.html` — `styles.css?v=60`. Тестов на CSS нет; разметка
не менялась — прогон `tests/test_rosreestr.py::test_html_sync_and_upload_forms`
(«Проверить почту» и «Загрузить ZIP») — 1 passed.

Документация: `docs/modules/rosreestr.md`, `memory-bank/activeContext.md`.

## 17.12.2026 — подсветка активных заголовков сортировки при наведении

Требование: «Получено» в «Ответах из Росреестра» и «Номер дела» в реестре
наследственных дел должны, как и остальные заголовки-ссылки сортировки,
подсвечиваться при наведении курсора (`--gold`).

Причина: оба столбца отсортированы по умолчанию (`sort=received` и
`sort=number`) и помечены `is-sorted`; правило активного столбца
`.table th.is-sorted .table__sort { color: var(--navy); }` (специфичность
0,3,1) перекрывало базовое `.table__sort:hover { color: var(--gold); }`
(0,2,0), поэтому у них цвет при наведении не менялся. У неактивных
столбцов («Дата и документ», «ФИО наследодателя») подсветка работала.

`app/static/css/styles.css` — добавлено
`.table th.is-sorted .table__sort:hover { color: var(--gold); }` (0,4,1)
с комментарием; правило общее для всех таблиц, так что подсветка теперь
есть у любого активного заголовка. `app/templates/base.html` —
`styles.css?v=59`. Тестов на CSS нет; прогон `tests/test_cases.py::
test_html_list_page`, `tests/test_rosreestr.py::{test_html_list_sort_by_received,
test_html_list_sort_by_document}` — 3 passed.

Документация: `docs/modules/rosreestr.md`, `docs/modules/cases.md`,
`memory-bank/activeContext.md`.

## 17.12.2026 — сортировка списка ответов Росреестра: «Получено» и «Дата и документ»

Требование: заголовки «Получено» и «Дата и документ» в списке раздела
«Ответы из Росреестра» сортируют список по клику (как «ФИО наследодателя»
и «Номер дела» в реестре дел); по умолчанию — по «Получено» вниз, дата
и время. «Получено» — `created_at` (с датой и временем), «Дата и документ» —
дата документа `received_at` (подтверждено заказчиком: отдельного поля даты
документа нет).

`app/schemas/rosreestr.py` — `ROSREESTR_SORT_FIELDS = ("received", "document")`,
`RosreestrListParams.sort_by: Literal["received", "document"] = "received"`,
`sort_dir = "desc"`. `app/repositories/rosreestr_repository.py` — маппинг
`_SORT_COLUMNS` (`received` → `created_at`, `document` → `received_at`,
неизвестный ключ → `created_at`), `id` — второй ключ. Сервис
`list_responses` пробрасывает `sort_by`/`sort_dir` в обе ветки (включая
поиск по тексту). `app/web/rosreestr_routes.py` — параметры `sort`/`order`
(неизвестные → умолчания), `_sort_link(params, field)` (активный столбец
переворачивает направление, неактивный включается по `desc`), `_list_query`
несёт `sort`/`order` (пагинация сохраняет порядок). Шаблон
`app/templates/rosreestr/list.html` — заголовки «Получено» и «Дата
и документ» — ссылки `.table__sort` с `icon_sort()`, активный столбец —
`is-sorted`/`aria-sort`, скрытые поля `sort`/`order` в форме фильтров. CSS:
«Получено» 104px → 124px, `min-width` 832px → 852px, `styles.css?v=58`;
«Дата и документ» — столбец с остаточной шириной (≥ 248px), правок
не потребовалось. Миграция не нужна.

`tests/test_rosreestr.py` — `test_html_list_sort_by_received`
и `test_html_list_sort_by_document` (порядки по `created_at` и `received_at`
намеренно различаются; дефолт, asc/desc, ссылки-переключатели, сохранение
поиска, скрытые поля, мусорные значения), в `test_html_list_pdf_preview_column`
подписи `th` сравниваются без разметки. Прогоны: 4 + 4 теста — 8 passed.

Документация: `docs/modules/rosreestr.md`, `memory-bank/activeContext.md`.

Проверка на рабочей базе (76 ответов, `id` 150/151 с датой документа
10.12.2026 при `created_at` 17.12.2026): `received`/`desc` — `153, 152,
151, 150, 149…`; `document`/`desc` — `153, 152, 148, 147, 149…` (записи
с 10.12 уходят вниз); `document`/`asc` — `112, 113, 108, 70, 150, 151…`.
Правки кода не потребовались: оба процесса uvicorn (`start.bat` 8000,
`start_test.bat` 8010) были запущены раньше правок (9:44 и 10:04 против
10:08) и держали в памяти старый маршрут без `sort`/`order` и
`sort_links`; шаблоны Jinja (auto_reload) подхватились с диска, поэтому
заголовки-ссылки были видны, но вели на ту же страницу. Серверы
перезапущены (10:17), `/auth/login` — 200, `/rosreestr/` — 303 на вход.
Вывод на будущее: после правок Python-кода портал нужно перезапускать,
шаблоны и CSS перечитываются сами.

## 17.12.2026 — «Получено»: время в часовом поясе компьютера

Требование: время в столбце «Получено» должно совпадать с часами компьютера
(документ получен в 09:37 — в списке показывалось 04:37). Причина: `created_at`
— `DateTime(timezone=True)`, PostgreSQL отдаёт его в UTC, а шаблон печатал
`strftime` без перевода в местный пояс (машина — UTC+5).

`app/models/rosreestr.py` — свойство `RosreestrResponse.created_at_local`:
момент с поясом переводится `astimezone()`, наивное значение считается UTC
(`replace(tzinfo=timezone.utc).astimezone()`).

`app/templates/rosreestr/list.html` — «Получено» берёт `item.created_at_local`
(дата и время); `app/templates/rosreestr/detail.html` — «Запись создана»
берёт `response.created_at_local` (то же время, что в списке). CSS, роуты,
миграции и JSON-API не менялись.

`tests/test_rosreestr.py` — `test_html_list_received_and_doc_columns` считает
ожидание через `astimezone()` и проверяет «Запись создана» в карточке; новый
`test_created_at_local_converts_utc_to_computer_time` (момент с поясом и наивное
значение). Прогон 7 тестов — 7 passed.

Документация: `docs/modules/rosreestr.md`, `memory-bank/activeContext.md`.

## 17.12.2026 — список ответов Росреестра: «Получено» с временем, «Дата и документ»

Требование: в списке раздела «Ответы из Росреестра» заголовок «Дата» заменить
на «Получено», показывать дату и под ней время (значение — `created_at`, как
«Запись создана» в карточке ответа); заголовок «Документ» заменить на «Дата и
документ» — дата получения ответа (прежнее значение столбца «Дата»),
разделитель « | » и прежнее имя документа.

`app/templates/rosreestr/list.html` — `<th>Получено</th>` и
`<th>Дата и документ</th>`; ячейка «Получено»: дата в `<span class="mono">`,
под ней время в `<div class="panel__hint">` (две строки, как кадастровый номер
и вид объекта в столбце «Объект»); ячейка «Дата и документ»: `received_at` в
`.mono`, « | » и прежняя ссылка `<a class="table__link" href="/rosreestr/{id}">`;
комментарии шапки шаблона обновлены.

`tests/test_rosreestr.py` — `test_html_list_pdf_preview_column` (новые
заголовки), `test_case_rosreestr_tab_columns` (дата списка ищется по
`<span class="mono">…</span> |`), `test_upload_received_at_is_document_date`
(ассерт по «Дата и документ»), новый `test_html_list_received_and_doc_columns`.

CSS не менялся (дата и заголовок «ПОЛУЧЕНО» влезают в 104px столбца,
`styles.css?v=57`), миграций нет. Проверка: 6 тестов `tests/test_rosreestr.py`
— passed.

## 15.12.2026 — вкладка «Росреестр» карточки дела: кнопки просмотра и скачивания

Требование: в таблице «Ответы из Росреестра» вкладки «Росреестр» карточки
наследственного дела перед столбцом «Дата» добавить кнопки «Просмотр
документа» и «Скачать архив» с теми же свойствами и функционалом, что
аналогичные кнопки в списке раздела «Ответы из Росреестра».

`app/services/rosreestr_response_service.py` — `preview_links(items)`:
расчёт ссылок просмотра (`id ответа → /files/archive-pdf?token=…`) перенесён
из `_preview_links` в `app/web/rosreestr_routes.py`; один расчёт на список
и на вкладку дела. `app/web/rosreestr_routes.py` — `rosreestr_list` вызывает
`rosreestr_response_service.preview_links`, локальная `_preview_links` удалена.

`app/web/routes.py` — `cases_detail` считает `preview_urls`
(`asyncio.to_thread(preview_links, responses)`) только для вкладки
«Росреестр» и передаёт в шаблон; добавлен `import asyncio`.

`app/templates/cases/detail.html` — в таблице «Ответы из Росреестра» первым
столбцом `<th aria-label="Просмотр"></th>` и ячейка `.table__actions` с теми
же кнопками, что в `rosreestr/list.html`: глаз (`/files/archive-pdf?token=…`,
`target="_blank" rel="noopener"`, title/aria-label) при наличии PDF в архиве,
скачивание (`/rosreestr/{id}/download`, title «Скачать архив») при
`stored_path`, иначе тире. Импорт макросов `icon_eye`, `icon_download`.

`app/static/css/styles.css` — `.table__actions { white-space: nowrap; }`;
`app/templates/base.html` — `styles.css?v=56`.

Тесты `tests/test_rosreestr.py`: `test_html_list_detail_and_case_tab` и
`test_case_rosreestr_tab_columns` — четыре столбца (`["", "Дата", "Документ",
"Объект"]`, `aria-label="Просмотр"` в шапке); новый
`test_case_rosreestr_tab_preview_buttons` — кнопки, порядок «глаз → скачивание»,
токен открывает тот же PDF, без PDF только скачивание, без архива тире.

Проверки: `py_compile`, компиляция Jinja — чисто; целевые 7 тестов — passed;
весь `tests/test_rosreestr.py` + `tests/test_cases.py` — 1 skipped (реальные
архивы), остальные passed.

Документы: `docs/modules/cases.md`, `docs/modules/rosreestr.md`,
`memory-bank/activeContext.md`, `memory-bank/progress.md`.

## 15.12.2026 — вкладка «Росреестр» карточки дела: «Дата», без «Тип» и адреса

Требование: в карточке наследственного дела на вкладке «Росреестр» в столбце
«Объект» убрать адрес объекта под кадастровым номером; убрать столбец «Тип»;
столбец «Получено» переименовать в «Дата» и показывать дату документа по тем
же правилам, что столбец «Дата» в списке раздела «Ответы из Росреестра».
Блок «Объекты недвижимости» не менялся.

`app/templates/cases/detail.html` — в таблице «Ответы из Росреестра» три
столбца: «Дата», «Документ», «Объект». Дата — `item.received_at` в формате
`%d.%m.%Y`, то же выражение, что в `rosreestr/list.html` (правила совпадали,
поэтому менялась только подпись). Ячейка «Тип» (`display_titles`) удалена;
в «Объекте» остался только кадастровый номер (`—`, если пуст), блок адреса
`.panel__hint` убран.

`app/web/routes.py` — `cases_detail` больше не передаёт `display_titles` и не
импортирует `DISPLAY_TITLES`: в шаблоне он больше не используется. Список и
карточка ответа Росреестра по-прежнему показывают подписи типов из
`DISPLAY_TITLES` через свои маршруты.

Тесты `tests/test_rosreestr.py`: обновлён `test_html_list_detail_and_case_tab`
(заголовки `Дата / Документ / Объект`), новый `test_case_rosreestr_tab_columns`
(кадастровый номер без адреса и типа объекта, дата совпадает со столбцом
«Дата» в `/rosreestr/`, блок «Объекты недвижимости» прежний).

Проверки: baseline 3 passed (`test_html_list_detail_and_case_tab`,
`test_html_delete_property_from_case_card`, `test_cases.py::test_html_detail_tabs`);
после правок те же три + `test_case_rosreestr_tab_columns` — 4 passed;
дополнительно `test_html_detail_shows_end_date_and_transfer`,
`test_html_detail_title_with_death_date`,
`test_html_document_fields_in_form_and_card`, `test_html_create_redirects_to_card`
— 4 passed; компиляция всех шаблонов Jinja, `py_compile`, `git diff --check` —
чисто.

Документы: `docs/modules/rosreestr.md`, `docs/modules/cases.md`,
`memory-bank/activeContext.md`, `memory-bank/progress.md`.

## 15.12.2026 — карточка дела: дата смерти в заголовке

Требование: в заголовке карточки наследственного дела рядом с номером и ФИО
наследодателя показывать дату смерти — «Дело № 44187267-244/2026 Любина
Ирина Семеновна (дата смерти 14.11.2026 г.)».

`app/templates/cases/detail.html` — рядом с `fio` вычисляются
`death_date_text` (`deceased_death_date` в формате `%d.%m.%Y`) и
`case_title`; `<h1 class="panel__title">` выводит `case_title`. Без даты
смерти — прежний «Дело № … ФИО», без скобок. Заголовок в шапке панели,
поэтому одинаков на всех вкладках («Подробно» / «Запросы» / «Росреестр»).
`<title>` страницы не менялся. Модель, JSON-API, маршруты, миграции, CSS и
версия статики не затронуты.

Тесты `tests/test_cases.py`: новый `test_html_detail_title_with_death_date`
(заголовок с датой на всех вкладках; без даты — прежний вид).

Проверки: не запускались по просьбе заказчика (проверит сам).

Документы: `docs/modules/cases.md`, `memory-bank/activeContext.md`,
`memory-bank/progress.md`.

## 15.12.2026 — справка о правах отдельного лица: полное ФИО в названии

Требование: у документов типа «Справка о правах отдельного лица» в названии
(в списке «Ответы из Росреестра» и в шапке карточки) показывать ФИО
полностью — «Любина Ирина Семеновна» вместо «Любина И.С.».

`app/adapters/rosreestr_rules.py` — `display_name(file_name, doc_type,
person_fio=None)`: у `DOC_TYPE_PERSON_RIGHTS` хвост не сокращается
до «Фамилия И.О.», полное ФИО берётся из `person_fio` (пробелы
схлопываются); при известном ФИО имя документа собирается и для архива
с произвольным названием. Без `person_fio` остаётся хвост имени файла как
есть; остальные типы не изменились (хвост-ФИО по-прежнему сокращается).

`app/adapters/rosreestr_parser.py` — `parse_attachment` передаёт `person_fio`
третьим аргументом `display_name`. Комментарий к `display_name` в
`app/models/rosreestr.py` обновлён.

`alembic/versions/0009_person_rights_fio.py` — миграция (PostgreSQL):
у строк `doc_type = 'Справка о правах отд. л.'` с непустым `person_fio`
`display_name` = «Справка о правах отдельного лица » + полное ФИО
(`btrim` + `regexp_replace`, `IS DISTINCT FROM` — идемпотентно);
`downgrade` возвращает прежнее сокращение (фамилия и инициалы, строки
из 2–3 слов). `doc_type`, `file_name` и остальные поля не меняются, поэтому
имя скачиваемого архива и копии в папку дела прежние.

Шаблоны (`rosreestr/list.html`, `rosreestr/detail.html`, `cases/detail.html`)
не менялись: они уже выводят `display_name` — полное ФИО появилось и
в `aria-label` кнопок, тексте подтверждения удаления и JSON-API. CSS
и версия статики не менялись.

Тесты `tests/test_rosreestr.py`: новый
`test_display_name_person_rights_full_fio` (4 случая: полный хвост,
приоритет `person_fio`, произвольное имя архива, сокращение у другого типа),
обновлены `test_display_name_rules`, `test_parse_person_rights`,
`test_import_autolinks_by_fio_and_api`,
`test_download_file_name_follows_person_rights_rule`,
`test_html_list_detail_and_case_tab` (список, `<h1>` карточки, вкладка дела;
проверка, что «Иванов И.И.» на странице нет).

Проверки: `pytest tests/test_rosreestr.py -q` — 96 passed, 1 skipped;
полный `pytest -q` — 270 passed, 1 skipped; `compileall app alembic tests` —
0; `alembic upgrade head` на рабочей БД → `0009_person_rights_fio`, строки
80, 83, 108, 109 получили полное ФИО («Буракаева Тамара Геннадьевна»,
«Иванов Юрий Николаевич», «Королев Владимир Дмитриевич», «Любина Ирина
Семеновна»), `downgrade 0008` вернул прежние «Т.Г.», «Ю.Н.», «В.Д.»,
«И.С.», повторный `upgrade head` — снова полные; `git diff --check` чисто.

Документы: `docs/modules/rosreestr.md`, `memory-bank/activeContext.md`,
`memory-bank/progress.md`.

## 15.12.2026 — карточка ответа: кнопка «Скачать архив» рядом с «Просмотр документа»

Требование: в карточке ответа Росреестра после кнопки «Просмотр документа»
добавить такую же кнопку «Скачать архив» с теми же свойствами и функционалом;
подпись «Дата» сдвинуть вправо, расположение поля «Дата» и других полей
не меняется.

`app/templates/rosreestr/detail.html` — импорт `icon_download`; в подписи поля
«Дата» (`case-field__label case-field__label--action`) после кнопки-глаза
добавлена ссылка `btn btn--ghost btn--icon` на `/rosreestr/{id}/download`
с `title="Скачать архив"` и `aria-label="Скачать архив: <имя документа>"`,
иконка `icon_download(18)`; показывается при `response.stored_path` (то же
условие, что у кнопки «Скачать архив» в шапке карточки). Подпись «Дата»
уезжает вправо на ширину второй кнопки с зазором (42 + 8 = 50px), два `&nbsp;`
перед «Д» сохранены; колонка подписи `--case-label-w` = 168px не менялась,
содержимое подписи ≈135px, поэтому поле «Дата» и остальные поля остаются
на прежних местах.

`app/static/css/styles.css` — только комментарий у
`.case-field__label--action` (правила не менялись, `styles.css?v=55`).

`tests/test_rosreestr.py::test_html_detail_pdf_preview_button` — порядок
«поле → глаз → скачивание → `<span>&nbsp;&nbsp;Дата</span>` → Тип документа»,
две кнопки `btn btn--ghost btn--icon`, `title`/`aria-label` скачивания; архив
без PDF — только скачивание; ответ с `stored_path=None` — кнопок в подписи
нет.

Проверки: `pytest tests/test_rosreestr.py -k html` — 10 passed; весь
`tests/test_rosreestr.py` — 92 passed, 1 skipped; полный `pytest -q` —
266 passed, 1 skipped.

## 15.12.2026 — список ответов: кнопка «Скачать архив» в первом столбце

Требование: в таблице «Ответов из Росреестра» рядом с кнопкой «Просмотр
документа» добавить кнопку «Скачать архив», как в карточке. Согласовано:
вариант 1 — обычная ссылка на `/rosreestr/{id}/download` (как кнопка
в шапке карточки), без копирования в папку наследственного дела.

`app/templates/_macros.html` — новая иконка `icon_download(size=16)`
(Lucide «download»: полка и стрелка вниз, `stroke="currentColor"`).

`app/templates/rosreestr/list.html` — импорт `icon_download`; в первой ячейке
после кнопки-глаза — `<a class="btn btn--ghost btn--icon"
href="/rosreestr/{{ item.id }}/download" title="Скачать архив"
aria-label="Скачать архив: …">` при `item.stored_path`; тире — только если
нет ни просмотра, ни сохранённого файла (XML без PDF получает кнопку
скачивания). Комментарии шапки обновлены.

`app/static/css/styles.css` — первый столбец `.table--rosreestr` 68 → 112px
(40 + 4 + 40 кнопки, между ссылками пробел 4px, отступы ячейки 16 + 8),
`min-width` 788 → 832px, комментарии-метрики пересчитаны;
`app/templates/base.html` — `styles.css?v=54` → `?v=55`.

`tests/test_rosreestr.py` — `test_html_list_pdf_preview_column` обновлён
(у XML-ответа теперь кнопка скачивания, тире нет); новый
`test_html_list_download_button` — порядок «глаз → скачивание», `title` /
`aria-label`, XML без PDF, тире при `stored_path=None`, GET отдаёт тот же
архив (`application/zip`, `attachment`, байты совпадают).

Проверки: те же, что в записи выше.

## 14.12.2026 — карточка ответа: надпись «Дата» сдвинута на два символа

Требование: в карточке ответа Росреестра надпись к полю «Дата» сдвинуть
вправо на два символа (как будто перед «Д» поставили два пробела); остальные
поля и подписи — на прежних местах.

`app/templates/rosreestr/detail.html` — в подписи поля «Дата»
(`case-field__label case-field__label--action`) текст заменён на
`<span>&nbsp;&nbsp;Дата</span>`: два неразрывных пробела перед «Д» сдвигают
только эту надпись (обычные пробелы во flex-подписи схлопнулись бы). Кнопка
просмотра, поле ввода, ширина колонки `case-field--doc` и остальная разметка
не менялись; CSS не трогали.

`tests/test_rosreestr.py::test_html_detail_pdf_preview_button` — проверка
порядка ищет `<span>&nbsp;&nbsp;Дата</span>`.

Проверки: не запускались по просьбе пользователя (проверит вручную).

## 14.12.2026 — поиск наследодателя и «Поиск» Росреестра без учёта регистра

Требование: поиск «Наследодатель» в реестре дел (`/cases/`, параметр
`deceased`) и поле «Поиск» в «Ответах из Росреестра» (`/rosreestr/`, параметр
`search`) не должны зависеть от регистра кириллицы; схема БД и интерфейс
не меняются.

Причина: база создана с `datcollate`/`datctype = 'C'`, поэтому `ILIKE` и
`lower()` в PostgreSQL не сворачивают регистр кириллицы
(`'Космонавтов' ILIKE '%космонавт%'` ложно). Как в «Базе знаний»
(`templates_db`) и `tasks._matches_query`, сравнение делается в Python через
`casefold()`.

`app/repositories/case_repository.py` — условие по `deceased` убрано из
`_conditions`; `list_cases(limit: int | None = None, offset: int = 0)` при
`limit=None` не добавляет `LIMIT/OFFSET` (выборка целиком для фильтрации).
`app/services/case_service.py` — при заданном `deceased` строки берутся из
репозитория с прочими фильтрами и сортировкой, фильтруются в Python по
`_fio_key`/`casefold()` (пробелы в запросе нормализуются), затем срез
страницы и точный `total`. `app/repositories/rosreestr_repository.py` —
SQL-условие `search` и `_like_pattern` убраны,
`list_responses(limit: int | None = None, offset: int = 0)`.
`app/services/rosreestr_response_service.py` — `_matches_search(item, needle)`
по шести полям (`display_name`, `person_fio`, `cadastral_number`, `address`,
`file_name`, `subject`) на `casefold()`; при заданном `search` — фильтрация
в Python и срез, иначе прежний SQL-путь с пагинацией. Автопривязка
(`rosreestr_link_service`) тоже стала регистронезависимой — она вызывает
`case_service.list_cases(deceased=...)`. Устаревший JSON-API
`CaseListParams.search` не тронут (по-прежнему SQL `ILIKE`).

`tests/test_cases.py` — в `test_list_panel_filters_and_sorting` добавлены
`deceased="петров"` и `deceased="ПЕТРОВ СЕМЁН"`; `tests/test_rosreestr.py` —
в `test_import_autolinks_by_fio_and_api` добавлены `?search=СПРАВКА` и
`?search=иванов`.

Проверки: точечные прогоны `test_list_panel_filters_and_sorting` и
`test_import_autolinks_by_fio_and_api` — passed (вывод снят из временных
файлов: shell integration терминала не отдавала результат).

## 14.12.2026 — «База знаний»: кнопки строки поиска у правого края

Требование: кнопки «Найти», «Сбросить фильтр», «Добавить» и «Добавить раздел»
(кнопка со знаком «+») сдвинуть к правой стороне страницы; раньше они шли
сразу после поля «Поиск по тегам».

`app/static/css/styles.css` — третья колонка сетки `.calc__form .cards`
стала `1fr` вместо `max-content`, а
`.calc__form .cards > .field:last-child > .calc__row` получила
`justify-content: flex-end`: колонка занимает остаток строки, кнопки прижаты
к правому краю панели. На окнах до 1240px ряд кнопок по-прежнему переносится
под поля целиком (медиазапрос) и тоже выровнен вправо.
`app/templates/templates_db/index.html` — обновлён комментарий к строке
поиска. `app/templates/base.html` — `styles.css?v=54`.

Документы: `docs/modules/templates_db.md`, `memory-bank/activeContext.md`,
`memory-bank/progress.md`.

**Проверки:** парность скобок `styles.css` — 385/385; headless Chrome на
макете с настоящим `styles.css`: окно 1366px — колонки `400px 300px 488px`,
ряд кнопок `justify-content: flow-end`, зазор от последней кнопки до правого
края ряда 0px; окно 1024px — медиазапрос переносит кнопки под поля, ряд тоже
`flow-end`, зазор 0px; Jinja-разбор изменённых шаблонов — OK;
`git diff --check` — чисто.

## 14.12.2026 — карточка дела: активна только выбранная вкладка

Требование: на вкладках «Подробно» / «Запросы» / «Росреестр» карточки
наследственного дела активным должен быть заголовок только выбранной
вкладки. Причина ошибки — в `app/templates/cases/detail.html` вкладка
«Подробно» проверялась условием `not is_requests`: при `?tab=rosreestr`
она оставалась активной вместе с «Росреестром».

`app/templates/cases/detail.html` — добавлен явный признак
`is_details = tab == 'details'`; «Подробно» получает `is-active` и
`aria-current="page"` только при `details`, «Запросы» — при `requests`,
«Росреестр» — при `rosreestr`.

`tests/test_cases.py::test_html_detail_tabs` — проверяет все три вкладки и
неизвестный `tab=junk`: в `.case-tabs` ровно один `is-active`, один
`aria-current="page"` и активна именно выбранная вкладка.
`docs/modules/cases.md` — описаны три вкладки и единственная активная.

Проверки: `pytest tests/test_cases.py::test_html_detail_tabs` и
`tests/test_rosreestr.py::test_html_list_detail_and_case_tab` — 2 passed;
`git diff --check` — чисто.

## 14.12.2026 — кнопки «Назад»: возврат по истории браузера (`data-back`)

Требование: кнопки «Назад» в портале возвращают на предыдущую страницу
браузера, а не на жёстко прописанный `href`. Дополнение пользователя: для
страниц с POST-редиректом на ту же страницу (например, «Корзина» →
`/tasks/trash?restored=1`) проверять referrer и отдавать обычный переход
по `href`.

`app/static/js/app.js` — второй IIFE: делегированный обработчик клика по
`[data-back]` (обходит предков от `event.target`). Если `history.length > 1`,
`document.referrer` задан и путь referrer не совпадает с текущим (другой
origin/host или pathname), делается `preventDefault()` и `history.back()`.
Иначе (нет истории, прямой вход/закладка, referrer пуст или ведёт на тот же
pathname после `POST` → `303` на `?restored=1`/`?purged=1`) ссылка работает
обычно по `href`. Клики с Ctrl/Cmd/Shift/Alt не перехватываются. Ссылки
пагинации (`?page=N-1`) не тронуты — они листают список, а не историю.

`app/templates/cases/detail.html`, `rosreestr/detail.html`,
`tasks/contacts.html`, `tasks/trash.html`, `templates_db/block_view.html` —
на кнопки «Назад» добавлен `data-back`, `href` сохранён запасным адресом.
`app/templates/base.html` — `js/app.js?v=1`.

Проверки: `node --check app/static/js/app.js` — код 0, `python -m compileall -q
app` — код 0, разбор всех 44 Jinja-шаблонов, `git diff --check` — чисто.
Точечно прогнаны `tests/test_cases.py::test_html_detail_tabs`,
`test_html_list_pager_above_and_below_table` и
`tests/test_rosreestr.py::test_html_list_detail_and_case_tab` — 3 passed. В
`tests/test_cases.py` проверяется `data-back` и `href` у кнопки карточки дела
и отсутствие `data-back` в пагинации реестра; в `tests/test_rosreestr.py` —
кнопка карточки ответа.

Документы: `docs/modules/cases.md`, `rosreestr.md`, `tasks.md`,
`templates_db.md` (включая таблицу скриптов и версию `app.js?v=1`),
`.cline/PROJECT_MAP.md`, `.cline/CONVENTIONS.md`, `memory-bank/activeContext.md`,
`memory-bank/progress.md`.

## 14.12.2026 — карточка ответа: «Тип документа» по одной вертикали, «№ дела» шире на 40%

Требование: в карточке просмотра документа левый край поля «Тип документа»
выровнять по левому краю полей «Кадастровый номер», «Адрес объекта»,
«Имя файла»; ширину поля «№ дела» увеличить на 40%.

`app/templates/rosreestr/detail.html` — кнопка «Просмотр документа» перенесена
внутрь подписи «Тип документа»: `<span class="case-field__label
case-field__label--action">` с якорем-кнопкой (прежние `btn btn--ghost
btn--icon`, `icon_eye(18)`, `target="_blank" rel="noopener"`, `title` и
`aria-label` «Просмотр документа (PDF файл из ответа)»), затем текст подписи;
обёртка `.case-card__actions` в строке больше не нужна. Поле осталось
`case-field case-field--grow` в `.case-row`, поэтому его сетка
`[подпись --case-label-w | значение]` не меняется: поле ввода «Тип документа»
начинается на той же вертикали, что значения «Кадастровый номер», «Адрес
объекта» и «Имя файла». В блоке «Наследственное дело» поле «№ дела» получило
модификатор `case-field--num-40`.

`app/static/css/styles.css` — новые правила: `.case-field__label--action`
(flex, `align-items: center`, `gap: 8px`) и `.case-field__label--action > .btn
{ flex: 0 0 auto; }`; кнопка (40px) с зазором (8px) и текстом (~92px)
укладываются в колонку подписи `--case-label-w` = 168px, высота строки
остаётся 41px. `.case-field.case-field--num-40 > input { width: 213px; }`
(152 × 1,4 = 212,8 → 213) — правило после `.case-field.case-field--num`,
поэтому при равной специфичности выигрывает; в карточке и форме
наследственного дела «№ дела» остаётся 152px. `app/templates/base.html` —
`styles.css?v=53`. Миграции, модели, маршруты и зависимости не менялись.

Проверки: `test_html_detail_pdf_preview_button` в `tests/test_rosreestr.py` —
в строке «Тип документа» есть `case-field__label case-field__label--action`
и `case-field--grow`, `.case-card__actions` в ней нет, кнопка с `title`
идёт в разметке раньше текста «Тип документа»; открытие PDF и отсутствие
кнопки у XML-ответа проверяются по-прежнему. `pytest -q` — весь набор зелёный.

Документы: `docs/modules/rosreestr.md` (разметка строки, выравнивание,
`case-field--num-40`, версия статики), `docs/modules/file_preview.md`
(описание кнопки в карточке и правило подписи с кнопкой),
`memory-bank/activeContext.md`, `memory-bank/progress.md`.

## 14.12.2026 — кнопка просмотра в карточке ответа: перед подписью «Тип документа»

Требование: в карточке просмотра документа (карточка ответа Росреестра) кнопка
просмотра стоит **перед надписью** к полю «Тип документа», а не после поля.

`app/templates/rosreestr/detail.html` — в строке `.case-row` блок
`.case-card__actions` с кнопкой-глазом (`icon_eye(18)`) перенесён первым
элементом, поле `case-field case-field--grow` с подписью «Тип документа» —
вторым; комментарий к строке обновлён. Ссылка, подписи `title`/`aria-label`,
условие вывода при `preview_url` и маршрут `/files/archive-pdf` не менялись.
Стили не нужны: `.case-row` — флекс с `gap: 10px 18px`, `.case-row >
.case-card__actions` берёт ширину по кнопке (`flex: 0 0 auto`), поле тянется
на остаток строки; на узком экране (≤1180px) группа действий и так встаёт
слева (`justify-content: flex-start`), а с ≤900px строка идёт в столбик, и
кнопка остаётся над подписью. `styles.css` не менялся, версия статики
`styles.css?v=52` прежняя; миграции и зависимости не менялись.

Проверки: `test_html_detail_pdf_preview_button` в `tests/test_rosreestr.py`
дополнен — в строке «Тип документа» есть `.case-card__actions` и
`case-field--grow`, и кнопка с `title="Просмотр документа (PDF файл из
ответа)"` идёт в разметке раньше подписи «Тип документа»; остальные проверки
(открытие PDF, отсутствие кнопки у XML) прежние. `pytest -q` — весь набор
зелёный.

Документы: `docs/modules/rosreestr.md` (описание кнопки в карточке),
`docs/modules/file_preview.md` (пример подключения), `memory-bank/activeContext.md`,
`memory-bank/progress.md`.

## 14.12.2026 — просмотр PDF из архива в списке «Ответов из Росреестра»

Требование: в списке документов каждая строка получает кнопку просмотра
документа — ту же, что в карточке ответа: иконка глаза открывает PDF из архива
ответа в новой вкладке. По уточнению заказчика кнопка стоит **первым
столбцом, перед «Получено»**, и заголовок «Просмотр» не выводится. Механика
прежняя и общая (`services/file_preview.py` + `GET /files/archive-pdf`),
новых маршрутов нет.

`app/web/rosreestr_routes.py` — новый `_preview_links(items)`: по строкам
страницы собирает `preview_urls` (id ответа → адрес), путь берёт у
`rosreestr_response_service.file_path()`, а сам вызов уходит в
`asyncio.to_thread` один раз на страницу — оглавления ZIP читаются в рабочем
потоке (PAGE_SIZE = 15), содержимое PDF не читается. `_render_list` получает
обязательный параметр `preview_urls`, `rosreestr_list` передаёт его в шаблон.

`app/templates/rosreestr/list.html` — первый столбец: `btn btn--ghost
btn--icon`, `icon_eye(16)`, `target="_blank" rel="noopener"`, `title` —
«Просмотр документа (PDF файл из ответа)», `aria-label` — с именем документа;
у ответа без архива или без PDF в ячейке тире (ссылки в 404 нет). Подписи
у столбца нет: `<th aria-label="Просмотр"></th>` — пустая ячейка ради сетки
таблицы и чтения с экрана; дальше «Получено», «Документ», «Объект», «Дело».
Пустая строка «ответов пока нет» — `colspan="5"`.

`app/static/css/styles.css` — `.table--rosreestr` пересчитан под новый порядок
столбцов: «Просмотр» первым, 68px (ширину задаёт кнопка 40px + отступы
ячейки, подписи нет), «Получено» стало `nth-child(2)` (104px), «Объект»
и «Дело» — `nth-child(4)`/`(5)`, `min-width` 824 → 788px, ячейка кнопки
центрирована и имеет вертикальные отступы 6px (строка не растёт на 20px),
`overflow-wrap` остался на «Объекте» и «Деле». `app/templates/base.html`
— `styles.css?v=52`. Миграции, модели и зависимости не менялись.

Проверки: новый `test_html_list_pdf_preview_column` в `tests/test_rosreestr.py`
— у первого `th` пустой видимый текст и `aria-label="Просмотр"`, порядок
заголовков «(пусто), Получено, Документ, Объект, Дело», по 5 ячеек в строках,
кнопка в первой ячейке (за ней дата, документ, кадастровый номер), одна
кнопка на страницу (второй ответ без PDF — тире), открытие ссылки отдаёт
`application/pdf` с побайтовым совпадением PDF. `pytest -q` — весь набор
зелёный.

Документы: `docs/modules/rosreestr.md` (состав страницы, маршрут списка,
описание кнопки и столбца), `docs/modules/file_preview.md` (пачечный расчёт
ссылок, шаг для списка), `PROJECT_MAP.md` (§9 — шаг 3 про `preview_urls`),
`README.md`, `memory-bank/activeContext.md`, `memory-bank/progress.md`.

## 14.12.2026 — просмотр PDF из архива в карточке ответа Росреестра

Требование: рядом с полем «Тип документа» карточки ответа — кнопка «Просмотр
документа» (иконка глаза, подсказка «Просмотр документа (PDF файл из ответа)»),
которая открывает PDF из сохранённого архива в отдельной вкладке браузера.
Механика сделана общей для всех разделов, а не росреестровской.

`app/services/file_preview.py` (новый) — `sign_path`/`verify_token`:
base64url(`<срок>.<абсолютный путь>`) + HMAC-SHA256 на `SECRET_KEY`, TTL
`PREVIEW_TTL_SECONDS = 3600`; подпись не даёт подменить путь, `verify_token`
дополнительно проверяет, что файл существует. `pdf_names`/`pdf_from_file`
читают только центральный каталог ZIP (`zipfile`), отдельный `.pdf` отдают
целиком, из нескольких PDF выбирают обычный документ — «Уведомление
о получении ответа» остаётся запасным (та же очерёдность, что в
`adapters/rosreestr_parser.pdf_document`), лимит `MAX_PDF_BYTES = 32 МиБ`.
`preview_url()` возвращает `/files/archive-pdf?token=…` или `None`;
`content_disposition()` — `inline` с именем в UTF-8 и запасным
`document.pdf`.

`app/web/files_routes.py` (новый) — `GET /files/archive-pdf`: `CurrentUser`,
чтение файла в `asyncio.to_thread`, `200` с `application/pdf` +
`Content-Disposition: inline`, `Cache-Control: private, no-store`,
`X-Content-Type-Options: nosniff`; `404` на подделанную/просроченную ссылку,
удалённый файл и архив без PDF; `303` на `/auth/login` без сессии. Роутер
подключён в `app/main.py` после веб-маршрутов Росреестра.

`app/web/rosreestr_routes.py` — `rosreestr_detail` получает путь
у `rosreestr_response_service.file_path(response)` и строит `preview_url`
в `asyncio.to_thread`. `app/templates/rosreestr/detail.html` — строка «Тип
документа» стала `case-row`: поле `case-field--grow` и ссылка
в `.case-card__actions` (`btn btn--ghost btn--icon`, `icon_eye`,
`target="_blank" rel="noopener"`, `title`/`aria-label`), выводится только при
`preview_url`. `styles.css` не менялся, версии `?v=` не поднимались; миграции
не было, новых зависимостей нет (`hmac`, `hashlib`, `base64`, `zipfile`).

Проверки: новый `tests/test_file_preview.py` — 7 тестов (подпись и срок,
подделанный/просроченный токен, выбор PDF в архиве, ZIP без PDF и битый
архив, выдача `inline` с побайтовым совпадением, `404` на битую ссылку
и архив без PDF, `303` без сессии) и `test_html_detail_pdf_preview_button`
в `tests/test_rosreestr.py` (кнопка и открытие PDF из карточки; у ответа
без PDF кнопки нет). `pytest -q` — все тесты портала зелёные (1 skipped),
целевые наборы проверены отдельно.

Документы: новый `docs/modules/file_preview.md`, `docs/modules/rosreestr.md`,
`PROJECT_MAP.md` (§4 — строка модуля, §5.1 — маршрут, §9 — как подключить
просмотр в своём разделе), `memory-bank/activeContext.md`,
`memory-bank/progress.md`.

## 14.12.2026 — «Справка о правах отдельного лица» на экране

Требование: тип документа показывается полным названием «Справка о правах
отдельного лица» везде — в фильтре и списке ответов, в карточке ответа,
в именах документов и на вкладке «Росреестр» карточки дела. Имя скачиваемого
архива и `file_name` в БД не меняются.

`app/adapters/rosreestr_rules.py` — в `DISPLAY_TITLES` подпись типа
`DOC_TYPE_PERSON_RIGHTS` заменена на «Справка о правах отдельного лица»;
внутренний ключ `Справка о правах отд. л.`, `DOCUMENT_TYPES` и `PREFIXES`
не тронуты, поэтому импорт, фильтрация по `value` и имена файлов
(`<тип>_<дата>_<ФИО>.zip`) остались прежними.

`app/templates/cases/detail.html` — колонка «Тип» вкладки «Росреестр»
показывала внутренний ключ (`Справка о правах отд. л.`), теперь берёт
подпись из `display_titles`; `app/web/routes.py` (`cases_detail`) передаёт
`display_titles=DISPLAY_TITLES` (импорт из `app.adapters.rosreestr_rules`).
Остальные места уже использовали `DISPLAY_TITLES` (фильтр `rosreestr/list.html`,
поле карточки `rosreestr/detail.html`) или сохранённый `display_name`.

`alembic/versions/0008_rosreestr_person_title.py` — миграция (PostgreSQL):
у строк `doc_type = 'Справка о правах отд. л.'` заменяется только префикс
`display_name` («Справка о правах отд. лица» → полное название; покрыты также
варианты «отд. л.» и «Справка о правах»), ФИО в хвосте сохраняется. UPDATE
идемпотентны (`NOT LIKE` пропускает уже переименованные строки),
`downgrade()` возвращает прежний префикс. Внутренний ключ и `file_name`
не меняются. Идентификатор ревизии — 27 символов: `alembic_version.version_num`
имеет тип `varchar(32)` (первый вариант id длиной 34 уронил запись версии,
откат транзакции оставил БД на `0007`).

Тесты `tests/test_rosreestr.py`: ожидания подписей и `display_name`
обновлены (фильтр, список, карточка, `test_display_name_rules`,
`test_download_file_name_follows_person_rights_rule`, HTML-тест), в тест
вкладки дела добавлена проверка, что внутреннего ключа «Справка о правах
отд. л.» на экране нет; тесты имени файла и `Content-Disposition`
не менялись.

Документация: `docs/modules/rosreestr.md` (абзац о подписях типов и миграции,
имя файла для справки), комментарии в `app/models/rosreestr.py`,
`app/adapters/mail_receiver.py`, `app/services/rosreestr_files.py`.

Проверки: `pytest tests/test_rosreestr.py -q` — 90 passed, 1 skipped;
`pytest tests/test_cases.py -q` — 44 passed; `compileall app tests alembic` — 0;
`alembic upgrade head` на рабочей БД → `0008_rosreestr_person_title`;
`downgrade 0007` + `upgrade head` вернули те же две строки, `file_name`
не изменился; строки `id` 80 и 83 получили «Справка о правах отдельного лица
Буракаева Т.Г.» и «Справка о правах отдельного лица Иванов Ю.Н.».

## 14.12.2026 — скачивание ответа Росреестра под коротким именем файла

Требование: браузер сохраняет архив как
`<тип>_<дата>_<тип объекта>_<улица>, <дом>-<квартира>.zip`; это же имя
показывает поле «Имя файла» в карточке и получает копия в папке дела,
а заголовок карточки, список, поиск и `file_name` в БД остаются прежними.

`app/adapters/rosreestr_parser.py` — в `ParsedProperty` новое поле
`address_short` (в БД не пишется). Оно собирается из структурированного
адреса XML: ближайший блок `address`/`address_gar`/`address_fias` вокруг
первого `street` (`_street_block`), название улицы (`_street_name`:
`name_street`/`name`), дом и квартира (`_house_and_flat`: `house/name`,
`level1/name_level1`, `apartment/name_apartment`), затем `_short_address_tail`
берёт сегмент с улицей и всё, что после неё, и заменяет дом/квартиру на
`дом-квартира`. Дом без квартиры — `улица, дом` без «д.», для единообразия
с `дом-квартира`. Границы слов ищутся регуляркой, поэтому слитные
`ул.Октябрьская`/`д.29` распознаются; список квартир («кв. 1, 2, 3…»)
остаётся как в XML. Полный `address` не меняется.

`app/adapters/mail_receiver.py` — `short_download_name(data, received_at)`
строит `<тип>_<дата>_<объект>_<address_short>` через новый `_finalize_name`
(он же теперь отвечает за расширение, санитизацию и лимит длины
в `_download_file_name` — поведение импорта прежнее, байт в байт); дата —
новый `_issued_on` (вынесен из `_template_file_name`). Пустая строка — имя
менять не нужно: справка о правах отд. лица, тип не определён, нет объектов,
нет улицы, неразборчивый архив.

`app/services/rosreestr_files.py` — `download_name(stored_path, fallback,
received_at)` читает архив в потоке (`asyncio.to_thread`), только если он
не больше `MAX_ATTACHMENT_BYTES`, и возвращает короткое имя или сохранённое.
Функция живёт рядом с `copy_to_case_folder`: одно имя на скачивание, карточку
и папку дела, без цикла импортов между сервисами.
`app/services/rosreestr_response_service.py` — `shown_file_name(response)`
зовёт её для ORM-записи (`stored_path` / `file_name` / `received_at`).
`app/web/rosreestr_routes.py` и `app/api/v1/rosreestr.py` — оба маршрута
скачивания отдают `FileResponse` с этим именем. Карточка
(`rosreestr_detail` → `file_name_shown`, `templates/rosreestr/detail.html`)
показывает то же имя в поле «Имя файла»; `link_response`
(`rosreestr_link_service`) передаёт его в `copy_to_case_folder`, поэтому
копия в папке дела называется как скачанный файл. `file_name`,
`display_name`, список и поиск не тронуты, миграций и бэкфилла нет.

Тесты (`tests/test_rosreestr.py`):
`test_short_download_name_uses_street_house_and_flat`, `…_keeps_house_without_flat`,
`…_keeps_land_tail`, `…_keeps_apartment_list`, `…_skips_territory_without_street`,
`…_keeps_person_rights_fio`, `test_parse_address_short_does_not_replace_address`,
`test_download_gets_short_name_while_stored_name_is_kept` (оба маршрута: заголовок
`Content-Disposition` с коротким именем, поле «Имя файла» = короткое имя,
заголовок карточки = `display_name`, `file_name` в БД прежнее),
`test_detail_file_name_falls_back_without_short_address` (справка о правах
отд. лица: карточка и скачивание — сохранённое имя),
`test_detail_file_name_falls_back_without_archive` (файл удалён: карточка
открывается и показывает `file_name`),
`test_link_copies_short_name_to_case_folder` (копия в папке дела = имя
скачивания, повторная привязка не создаёт дубль). Фикстуры `GAR_ROOM_ADDRESS`,
`FIAS_ROOM_ADDRESS` и `vypiska_with_address()` повторяют реальные блоки
`address_gar`/`address_fias` из `test-zip`.

Документация: `rosreestr_rules.md` раздел 11, `docs/modules/rosreestr.md`.

**Проверки:** `pytest -q` — 251 passed, 1 skipped; прогон нового кода по всем
`test-zip/*.zip` (`%TEMP%\check_short.py`) даёт ожидаемые имена, в том числе
`…_Помещение_ул.Бурангулова, 29.zip` (дом без квартиры),
`…_Квартира_ул. Ленина, 30-20.zip`, `…_Квартира_ул. Калинина, д. 39, кв. 1, 2, 3, 4, 5, 6.zip`
(список квартир); справки о правах отд. лица и архивы с `снт`/`тер.` — без изменений.

## 14.12.2026 — дубли ответов Росреестра по содержимому файла

Причина повторов: Росреестр выдаёт на один документ новую ссылку с одноразовым
`token`, поэтому история ссылок дубль не ловила и письмо скачивалось дважды.

`app/adapters/rosreestr_fingerprint.py` (новый) — отпечаток скачанного файла:
SHA-256 каждого PDF в ZIP (подписи `.sig` не учитываются), при отсутствии PDF —
XML, нечитаемый архив — SHA-256 всего файла; `is_duplicate` срабатывает на
любое совпадение, `history_hashes` разбирает историю, `make_record` пишет
запись для JSON. `app/services/mail_settings.py` — история последних десяти
скачанных файлов `config/rosreestr/recent_files.json` (`recent_files()`,
`remember_files()`, `files_path()`; атомарная запись, чтение устойчиво к порче).
`app/adapters/mail_receiver.py` — `fetch_attachments(..., recent_files=())`:
файл с известным отпечатком не импортируется, письмо только помечается
прочитанным; если в письме есть новые файлы, импортируются только они;
`MailFetchResult.used_files` отдаёт отпечатки в историю.
`app/services/rosreestr_response_service.py` — `sync_mailbox` читает
`recent_files`, передаёт их в адаптер и сохраняет `used_files`; дубли
прибавляются к `skipped`. Ручная загрузка ZIP/XML не проверяется — сотрудник
может загрузить «двойник» уже импортированного файла. Документация:
`docs/modules/rosreestr.md`. Тесты: `tests/test_rosreestr_fingerprint.py`
(новый), в `tests/test_rosreestr.py` — 4 теста дедупликации писем, в
`tests/test_mail_settings.py` — история файлов и передача её в проверку почты.

**Проверки:** `pytest tests/test_rosreestr.py tests/test_mail_settings.py
tests/test_rosreestr_fingerprint.py -q` — 126 passed, 1 skipped; три пары
дубликатов из `test-zip` — SHA-256 PDF внутри ZIP совпадает.

## 13.12.2026 — порядок кнопок фильтров: «Найти» слева, «Обновить» слева

`app/templates/cases/list.html` и `app/templates/rosreestr/list.html` —
кнопки строки действий поменяны местами: первой идёт «Найти» (btn--primary),
за ней «Сбросить фильтр» (btn--ghost); цвета не менялись. Обновлены
комментарии шаблона и `app/static/css/styles.css` (описания строки
`.registry-filters__actions`). `app/templates/tasks/index.html` — кнопка
«Обновить» (значок, btn--ghost btn--icon) встала перед «Сброс»
(btn--primary): порядок «Обновить» → «Сброс» → «Контакты» → «Корзина»;
цвета прежние. Docstring `tests/test_cases.py` приведён к новому порядку.
Версия `styles.css` не поднималась: в файле изменились только комментарии.

**Проверки:** по просьбе пользователя не выполнялись (проверяет сам).

## 13.12.2026 — «База знаний»: «Сбросить фильтр» и ширина поля поиска

`app/templates/templates_db/index.html` — надпись на кнопке сброса «Сброс» →
«Сбросить фильтр»; всплывающая подсказка осталась прежней
(`title="Сбросить поиск и фильтры"`). `app/static/css/styles.css` — строка
поиска `.calc__form .cards`: было `minmax(0, 1fr) 300px max-content`, стало
`minmax(0, 400px) 300px max-content`; поле «Поиск в заголовке и в содержании»
больше не растягивается на всю строку, поэтому подпись, оба поля и кнопки
(«Найти», «Сбросить фильтр», «Добавить», значок) остаются в одной строке,
а при нехватке места сжимается именно поле поиска. Медиазапрос
`max-width: 1240px` переносит ряд кнопок под поля целиком — иначе на узком
окне поле поиска сжималось до десятков пикселей и подпись рвалась по буквам
(пустая метка над кнопками там скрыта). `app/templates/base.html` —
`styles.css?v=50`. Документация: `docs/modules/templates_db.md` (описание
панели поиска), `memory-bank/activeContext.md`, `memory-bank/progress.md`.

**Проверки:** разбор шаблонов Jinja (`base.html`, `templates_db/index.html`) —
OK; парность скобок `styles.css` — 378/378; headless Chrome на стенде
с настоящим `styles.css`: окно 1366px — подпись, оба поля и все кнопки
в одной строке, 1024px — поля в первой строке, кнопки ровным рядом под ними;
`git diff --check` — чисто (13.12.2026, venv).

## 13.12.2026 — «Импорт наследственных дел»: переименование и индикатор

`app/templates/cases/export.html` — заголовок «Импорт наследственных дел»,
кнопка «Выполнить импорт» (было «Экспорт наследственных дел» /
«Выполнить экспорт»), «Итог импорта»; подпись «За какой год», поле и кнопки
(«Выполнить импорт», «К списку дел») стоят в одной строке, между полем
и кнопками 18px; слева от кнопки — пустой `span.sync-loader[data-sync-loader]`,
форма помечена `data-sync-form`, подсказка вынесена второй строкой.
`app/static/css/styles.css` — спиннер стал общим `.sync-loader`
(`@keyframes sync-loader-spin`), раскладка `.cases-export` и перенос строки
на экранах до 600px; `styles.css?v=49` в `app/templates/base.html`.
`app/static/js/rosreestr.js` заменён общим `app/static/js/form-sync.js`
(ES5: обрабатывает все формы `[data-sync-form]`, ставит `aria-busy`,
блокирует вторую отправку, гасит индикатор по `pageshow` и через 120 с);
`app/templates/rosreestr/list.html` переведён на общий скрипт. Тесты:
обновлён `test_html_sync_and_upload_forms`, новый
`test_import_page_has_sync_indicator`. Документация: `README.md`,
`PROJECT_MAP.md`, `docs/modules/cases.md`, `docs/modules/rosreestr.md`,
`memory-bank/activeContext.md`, `memory-bank/progress.md`.

**Проверки:** `pytest tests/test_inheritance_export.py tests/test_rosreestr.py tests/test_cases.py -q` — 163 теста, 1 skipped, `exit=0`;
`node --check app/static/js/form-sync.js` — OK; разбор всех шаблонов Jinja —
44 OK; `git diff --check` — чисто (13.12.2026, venv, PostgreSQL для тестов).


## 13.12.2026 — «Проверить почту»: индикатор загрузки слева от кнопки

`app/templates/rosreestr/list.html` — форма проверки почты получила
`class="registry-sync"` и `data-rosreestr-sync`; слева от кнопки стоит
пустой `span.registry-sync__loader[data-sync-loader]`. Новый
`app/static/js/rosreestr.js` (ES5, подключается в `{% block scripts %}`)
по submit показывает спиннер и ставит `aria-busy`, вторую отправку до ухода
со страницы игнорирует, возврат «Назад» из кеша индикатор гасит (плюс
страховочный сброс через две минуты на случай отменённой отправки).
`app/static/css/styles.css` — спиннер 20×20 (дуга `--navy` на `--divider`,
`@keyframes registry-sync-spin`); по умолчанию `visibility: hidden`, поэтому
место под индикатор зарезервировано и кнопки шапки не сдвигаются.
`styles.css?v=48` в `app/templates/base.html`. Тест
`test_html_sync_and_upload_forms` проверяет разметку индикатора и его
позицию перед кнопкой. Документация: `docs/modules/rosreestr.md`, `README.md`.

**Проверки:** `pytest tests/test_rosreestr.py tests/test_mail_settings.py -q` —
111 тестов, 1 skipped, `exit=0`; `node --check app/static/js/rosreestr.js` — OK;
разбор всех шаблонов Jinja — 44 OK; `git diff --check` — чисто (13.12.2026,
venv, PostgreSQL для тестов).

## 13.12.2026 — Письма-дубли Росреестра: история последних 10 ссылок

Росреестр присылает один документ несколькими письмами с одной и той же
ссылкой `lk.rosreestr.ru/filestorage/download?token=…`, и проверка почты
скачивала файл столько раз, сколько писем пришло. Теперь
`app/services/mail_settings.py` хранит историю последних десяти ссылок в
`config/rosreestr/recent_links.json` (рядом с `mail.json`, атомарная запись
через `temp` + `os.replace`): `recent_links()` читает файл устойчиво к порче,
`remember_links()` ставит новые ссылки в начало, убирает повторы и обрезает
хвост; ошибка записи уходит в журнал и не отменяет импорт.

`app/adapters/mail_receiver.py` — `fetch_attachments()` получил параметр
`recent_links`; `MailFetchResult` — поля `used_links` и `duplicates`.
Письмо, в котором встретилась ссылка из истории или уже скачанная в этом же
прогоне, не импортируется (вложения тоже не собираются), только помечается
`\Seen`, счётчик `duplicates` растёт. Ссылки письма добавляются в историю
только при полной обработке: при ошибке скачивания письмо остаётся
непрочитанным и повтор качает файл снова (иначе повтор пропустил бы письмо
и потерял остальные файлы).

`app/services/rosreestr_response_service.py` — `sync_mailbox()` читает
историю перед проверкой почты, передаёт её в адаптер, сохраняет `used_links`
и прибавляет `duplicates` к `skipped` (видно в баннере «пропущено»).
Миграция не нужна. `tests/test_rosreestr.py` — три теста (дубль в пачке,
ссылка из истории, отсутствие записи после частичного сбоя);
`tests/test_mail_settings.py` — история (10 записей, повторы, порча файла)
и `sync_mailbox` с сохранением ссылок. Документация: `docs/modules/rosreestr.md`.

**Проверки:** `pytest tests/test_rosreestr.py -q` — 66 passed, 1 skipped;
`pytest tests/test_mail_settings.py -q` — 46 passed (13.12.2026, venv,
PostgreSQL для тестов).

## 13.12.2026 — Карточка ответа Росреестра: «Связь» под № дела, кнопки в строке

`app/templates/rosreestr/detail.html` — в блоке «Наследственное дело»:
«Связь» с меткой источника перенесена вторым рядом в блок «№ дела»;
«Наследодатель» получил класс `case-field--grow-40` — поле на 40% шире
базовой строки; кнопки «Открыть дело» и «Отвязать» стоят в той же строке,
что и поля («Отвязать» переехала из шапки карточки, где остались «Назад»,
«Скачать архив» и «Удалить»). Блок «Объекты недвижимости» из карточки ответа
убран — объекты по-прежнему создаются при привязке и видны в карточке дела.

`app/static/css/styles.css` — `.case-row > .case-field--grow-40` (базис 420px
вместо 300px, `min-width: 0`), `.case-row > .case-card__actions` (кнопки не
сжимаются, подписи без переноса); `app/templates/base.html` —
`styles.css?v=47`. `tests/test_rosreestr.py` —
`test_html_list_detail_and_case_tab` теперь проверяет, что блока «Объекты
недвижимости» в карточке ответа нет (в карточке дела блок остался).
Документация: `docs/modules/rosreestr.md`.

**Проверки:** не запускались — по просьбе заказчика проверяет он сам.

## 13.12.2026 — Имя файла ответа: без «Российской Федерации», «Республика» → «Респ.»

`app/adapters/mail_receiver.py` — `_template_file_name()` берёт адрес из XML не
напрямую, а через новую `_short_address()`: «Российская Федерация» вырезается
вместе с прилегающей запятой, «Республика » заменяется на «Респ.» без пробела
после точки. Регулярки `COUNTRY_IN_ADDRESS_RE` и `REPUBLIC_IN_ADDRESS_RE`
регистронезависимые, в конце результата срезаются висячие `, ;` и пробелы.
Пример: `Выписка рег. прав._2026-12-11_Комната_Российская Федерация, Республика
Башкортостан, г.о. город Салават, …` → `Выписка рег. прав._2026-12-11_Комната_
Респ.Башкортостан, г.о. город Салават, …`. Правило действует на всех путях, где
строится имя (`rename_by_rules` → `_download_file_name`): скачивание по ссылке из
письма, ручная загрузка ZIP/XML и копия в папку дела. Уже сохранённые в БД имена
не переписываются, миграция не нужна. Отображаемое имя (`display_name` в
`app/adapters/rosreestr_rules.py`) собирается из имени файла и наследует
сокращение: «Выписка из ЕГРН о правах Респ.Башкортостан, …». Обрабатывается только
именительный падеж («Республика Башкортостан»); «в Республике …» в выгрузках ЕГРН
не встречается.

`tests/test_rosreestr.py` — `test_download_file_name_follows_extract_rule` обновлён
под `Респ.Башкортостан`; добавлены
`test_download_file_name_drops_country_and_shortens_republic` (в адрес дописана
«Российская Федерация») и `test_short_address_matches_user_example` (пример
заказчика: `б-р Космонавтов, д. 6, кв. 105`). Документация: `rosreestr_rules.md`
(раздел 11 — новое правило сокращения адреса), `docs/modules/rosreestr.md`
(переименование при импорте), `memory-bank/activeContext.md`.

**Проверки:** `python -m pytest tests/test_rosreestr.py -q -k "file_name or rename
or short_address"` — 8 passed, exit 0; `-k "short_address or drops_country or
follows_extract_rule"` — 3 passed, exit 0; `python -m py_compile
app/adapters/mail_receiver.py` — код 0; `git diff --check` — замечаний нет. Прямой
вызов `_short_address()` на примере заказчика даёт
`Респ.Башкортостан, г.о. город Салават, г. Салават, б-р Космонавтов, д. 6, кв. 105`.

## 13.12.2026 — Карточка ответа Росреестра: без блока «Письмо» и полей наследодателя

`app/templates/rosreestr/detail.html` (+8/−41) — из карточки ответа убран блок
«Письмо» (тема, отправитель, «Получено», подсказка «Схема XML: root_tag») и поля
«Наследодатель» и «Дата рождения» под «Тип документа». Данные по-прежнему
сохраняются в `rosreestr_responses` и используются при привязке к делу; модель,
парсер, сервисы, роуты и миграции не менялись. Строка «Наследодатель» в карточке
«Наследственное дело» осталась — это ФИО из самого дела. Список ответов
(`rosreestr/list.html`) и его «Получено» не менялись.

**Проверки:** тесты не запускались по договорённости с заказчиком; шаблон
проверен разбором через Jinja2 `Environment.get_template()`, `git diff --check`
по правленому файлу — замечаний нет. Документация: `docs/modules/rosreestr.md`
(описание роута карточки), `memory-bank/activeContext.md`.

## 13.12.2026 — «Ответы из Росреестра»: «Получено» — дата файла в архиве

Поле «Получено» (`rosreestr_responses.received_at`) у новых ответов равно дате
создания XML-файла в ZIP — той же, что проводник показывает в свойствах
(«Создан», `ZipInfo.date_time`, 00:00 UTC). Пример: в `Test_zip/rezult.zip`
файл `report-…-Vedomstvo-2025-09-11-398296-02-01[0].xml` создан 11.09.2025
(`date_time=(2025, 9, 11, 11, 7, 6)`) → «Получено» 11.09.2025. Дата одна для
обоих путей — почты (включая скачивание по ссылке) и ручной загрузки через
`POST /rosreestr/upload`; это уточняет записи ниже, где `received_at` был
моментом загрузки.

`app/adapters/rosreestr_parser.py` — `MEMBER_DATE_RE` перенесён из
`mail_receiver.py`; в `ParsedDocument` два поля дат: `document_date` (из имени
XML `Vedomstvo-<дата>`; по ней `mail_receiver._template_file_name()` строит имя
файла — поведение прежнее) и `archive_date` (дата файла в ZIP, `_archive_date()`;
нулевое время DOS 1980 года считается отсутствующим). `_read_zip_xml()`
возвращает дату выбранной записи. `app/services/rosreestr_response_service.py` —
`import_attachment()` пишет в `received_at` дату файла из архива; если ZIP её
не хранит — дату из имени XML; иначе прежний источник (дата письма / момент
загрузки). Шаблоны `rosreestr/list.html`, `rosreestr/detail.html`,
`cases/detail.html` — поле показывает только `%d.%m.%Y`, без времени.
Миграция не нужна (тип колонки не менялся), старые строки не пересчитываются;
сортировка списка `ORDER BY received_at DESC` идёт по этой дате. В 19 из 133
архивов `Test_zip` дата файла на 1–3 дня позже даты `Vedomstvo` — «Получено»
показывает дату файла, а имя файла по-прежнему строится по дате из имени XML
(раздел 11 правил).

`tests/test_rosreestr.py` — `zip_bytes()` принимает `date_time`; три теста:
`test_parse_document_date_from_member_name`,
`test_import_received_at_is_archive_file_date`,
`test_upload_received_at_is_document_date`. Документация:
`docs/modules/rosreestr.md`, `README.md`, `memory-bank/activeContext.md`,
`memory-bank/progress.md`.

**Проверки:** `pytest -q` — 215 тестов, 214 passed, 1 skipped (нет папки
`Test` с реальными архивами; 211,9 с), exit 0;
`python -m compileall -q app tests` — код 0; `git diff --check` по правленым
файлам — замечаний нет (trailing whitespace остаётся только в давнем
`clinerules/01-carcass.md`). Разовый прогон по `Test_zip`: `rezult.zip` →
`archive_date=2025-09-11`; у всех 133 архивов `archive_date` совпал с датой
файла в ZIP (расхождений 0).

## 13.12.2026 — «Ответы из Росреестра»: загрузка ZIP/XML вместо автопривязки

`app/web/rosreestr_routes.py` — маршрут `POST /rosreestr/autolink` удалён,
вместо него `POST /rosreestr/upload`: принимает `files` (один или несколько),
читает байты с пределом `MAX_ATTACHMENT_BYTES` и отдаёт их
`rosreestr_response_service.import_files`; итог возвращается в адресе
(`?uploaded=1&added=…&skipped=…&linked=…&errors=…`), пустой выбор —
`?error=Файлы не выбраны`. `rosreestr_list` читает эти параметры рядом
с `synced`. `app/templates/rosreestr/list.html` — `label` скрытого
`input type=file` (`multiple`, `accept=".zip,.xml"`, `data-autosubmit`:
окно выбора по щелчку, отправка после выбора), баннер итога загрузки и
строка предупреждения об ошибках; без JS остаётся кнопка «Загрузить»
из `<noscript>`.

`app/services/rosreestr_response_service.py` — `import_files()` (лимит
`MAX_UPLOAD_FILES = 20`) и общий подсчёт пачки `_import_batch()`, которым
пользуется и `sync_mailbox`; `message_id` = `"upload:" + sha256(содержимого)`,
имя файла переписывается `mail_receiver.rename_by_rules()` — по правилам
раздела 11, как у документа по ссылке из письма. `received_at` — момент
загрузки (UTC), `subject`/`sender` пустые. `app/adapters/mail_receiver.py` —
`rename_by_rules()` стал публичным (внутри прежний `_download_file_name`).

`tests/test_rosreestr.py` — `test_html_sync_and_upload_forms` (форма с
`enctype`, кнопки, «Автопривязки» в разделе нет),
`test_html_upload_imports_and_renames` (имя по шаблону, автопривязка,
`case_number`), `test_html_upload_skips_duplicates` (пачка и повтор →
`skipped`, строка одна), `test_html_upload_rejects_foreign_file` (чужое
расширение и пустой выбор); `test_section_requires_login` проверяет
`/rosreestr/upload`. Документация: `README.md` (раздел «Ответы из
Росреестра: список ответов», галка автопривязки), `docs/modules/rosreestr.md`
(раздел о странице и таблица маршрутов), `memory-bank/activeContext.md`,
`memory-bank/progress.md`. **Проверки:** `tests/test_rosreestr.py` — 61 тест
(60 passed, 1 skipped); `tests/test_mail_settings.py` — 39 passed;
`compileall` — 0; `git diff --check` — по правленым файлам чисто (trailing
whitespace остался в `clinerules/01-carcass.md` от прежних правок).

## 12.12.2026 — Письма «Уведомление о приеме …»: пропуск без разбора

`app/adapters/mail_receiver.py` — в `NOTIFICATION_SUBJECTS` вместо «Уведомление
о приеме запроса» стоит «Уведомление о приеме»: тема сравнивается по вхождению
без учёта регистра (`_is_notification()`), поэтому подходит любое продолжение.
Письмо после проверки отправителя помечается `\Seen` и пропускается: ссылки не
ищутся, вложения не собираются, файлы не скачиваются. **Проверки:**
`pytest tests/test_rosreestr.py -q` — 56 тестов (55 passed, 1 skipped);
`-k notice` — 3 passed; `compileall` — 0; `git diff --check` — чисто.

## 12.12.2026 — Письма-уведомления Росреестра: прочитано без разбора

`app/adapters/mail_receiver.py` — `NOTIFICATION_SUBJECTS` (две темы:
«Уведомление о приеме запроса», «Уведомление об изменении плановой даты») и
`_is_notification()`. В `fetch_attachments()` такое письмо помечается
прочитанным и пропускается; письма чужого отправителя остаются
непрочитанными. **Проверки:** `tests/test_rosreestr.py` — 55 тестов
(54 passed, 1 skipped); `-k notice` — 2 passed;
`tests/test_mail_settings.py` — 39 passed.

## 12.12.2026 — Поле «Проверять письма от адресата» в настройках ящика

`app/services/mail_settings.py` — `DEFAULT_SENDER_FILTER` =
`noreply-site@rosreestr.ru`, `MAX_SENDER_FILTER_LEN = 300`; поле
`sender_filter` у `MailAccount` и `MailAccountView`, в чтении и записи,
`add_account` и
`update_account`. Файл прежней версии читается со значением по умолчанию;
фильтр учитывается при разборе писем в `app/adapters/mail_receiver.py`.
Затронуты настройки (`app/modules/settings/*`) и панель
`_rosreestr_mail_panel.html`. **Проверки:**
`pytest tests/test_mail_settings.py tests/test_rosreestr.py -q` — зелёные;
`compileall` — 0.

## 12.12.2026 — Проверка доступа к папке при сохранении ящика

`app/adapters/mail_receiver.py` — `MailFolderStatus(folder, messages)` и
блокирующий `check_mailbox()`: `IMAP4_SSL` с отдельным таймаутом
`MAIL_CHECK_TIMEOUT = 15`, `login`, `_select_folder(..., readonly=True)`,
`logout` — папка открывается только на чтение. Вызывается из настроек,
результат — в панели ящика. **Проверки:**
`tests/test_mail_settings.py` — 31 зелёный; `tests/test_rosreestr.py` — 50;
`compileall` — 0.

## 12.12.2026 — Настройки ящика Росреестра и две галки обработки

Новый сервис `app/services/mail_settings.py`: ящики в
`config/rosreestr/mail.json` (атомарная запись через временный файл),
`MailAccount`/`MailAccountView`, `add_account`, `update_account` (пустой пароль
не меняет сохранённый), `delete_account`, `set_active`, `seed_from_env`,
`effective_account()`. В настройках — две галки обработки ответов:
автопривязка к делу и копия файла в папку дела; они доходят до сервисов
ответов и планировщика. **Проверки:** `tests/test_mail_settings.py` — 26 тестов
(файл настроек, схема формы, страница настроек, галки в импорте); автофикстура
`mail_settings` в `tests/conftest.py`.

## 12.12.2026 — Повторная привязка ответа сохраняет долю

`app/services/rosreestr_link_service.py` — `_properties_for_link()` стал единым
источником объектов для ручной и автоматической привязки: сначала берутся уже
созданные строки ответа, после отвязки сохранённый ZIP/XML разбирается заново
через `parse_attachment()`; сводные поля — резерв, если архив недоступен.
**Проверки:** в `tests/test_rosreestr.py` сценарий «отвязка → ручная привязка →
отвязка → автопривязка»: доля `1/2` сохраняется обеими привязками, источник
связи — `manual` / `auto_fio`.

## 12.12.2026 — Отвязка ответа сохраняет архив

`rosreestr_link_service.unlink_response()` больше не удаляет сохранённый
ZIP/XML и не очищает `response.stored_path`: удаляются только объекты
`properties`, созданные этим ответом, сбрасываются `case_id` и `link_source`.
Запись ответа остаётся историей вместе с архивом, поэтому кнопка «Скачать
архив» в карточке (`app/templates/rosreestr/detail.html`,
`app/api/v1/rosreestr.py`, `app/web/rosreestr_routes.py`) продолжает работать.
**Проверки:** после `POST /api/v1/rosreestr/{id}/unlink` файл существует,
`stored_path` не пуст, `GET .../download` отвечает 200 и начинается с `PK`,
ссылка в HTML-карточке осталась.

## 12.12.2026 — Привязка ответа: без дублей и с копией архива

Привязка не добавляет объект, если в деле уже есть объект с таким же
кадастровым номером (проверка по всем строкам `properties` дела, номер
сравнивается без учёта регистра и лишних пробелов). Архив копирует
`copy_to_case_folder` (`app/services/rosreestr_files.py`);
`rosreestr_link_service.py` получил
`LinkOutcome` и дедупликацию. **Проверки:** `pytest tests/test_rosreestr.py -q`
— 39 зелёных (было 35): привязка не дублирует объект, архив копируется,
повторная привязка не создаёт второй файл.

## 12.12.2026 — Удаление ответа Росреестра из карточки

В карточке `/rosreestr/{id}` рядом со «Скачать архив» появилась кнопка
«Удалить»: `POST /rosreestr/{id}/delete`, подтверждение в своём `<dialog>`
(`app/static/js/cases.js`, без `window.confirm()`); удаляются строка ответа и
сохранённый ZIP/XML, объект дела остаётся, затем возврат к списку с сообщением.
Затронуты `app/repositories/rosreestr_repository.py`,
`app/services/rosreestr_response_service.py`, `app/api/v1/rosreestr.py`,
`app/web/rosreestr_routes.py`, `app/templates/rosreestr/*`.
**Проверки:** `pytest tests/test_rosreestr.py` — 35 зелёных; `compileall` — 0;
`node --check app/static/js/cases.js` — ES5 в порядке.

## 12.12.2026 — Документы Росреестра по ссылкам из писем

Письма приходят без вложений: документ лежит ссылкой
`https://lk.rosreestr.ru/filestorage/download?token=…` в HTML, а
`fetch_attachments` собирал только MIME-вложения и безусловно ставил `\Seen`.
Теперь `app/adapters/mail_receiver.py` отбирает такие ссылки и скачивает файлы:
имя — по шаблону правил для справки и выписки, дата — из имени XML, имя — из
содержимого при скачивании, серверное имя — запасной вариант; `\Seen`
ставится только после успешной обработки, письма без документов пропускаются.
**Проверки:** `pytest tests/test_rosreestr.py` — 33 зелёных (10 новых).

## 10.12.2026 — XML наследодателя для запросов в Росреестр

На вкладке «Запросы» карточки дела под строкой «Папка наследственного дела»
появилась строка «Данные наследодателя в XML формате для запросов в Росреестр»
(надпись слева, кнопка «Создать» справа, `.case-xml` в `cases/detail.html`).
Файл «Фамилия Имя Отчество.xml» собирает новый `app/core/rosreestr_xml.py` по
`образец.xml`; пустые Memo-поля получают `TODO`; имя чистит
`app/core/case_folder.py` (`clean_name`). **Проверки:** `pytest -q` — 112
зелёных; сверка с образцом через `difflib` (единственное отличие — `snils`,
в карточке его нет); вёрстка — headless Chrome.

## 10.12.2026 — правки по замечаниям к строке «Папка наследственного дела»

Кнопка «Создать»/«Открыть» стоит справа от поля в той же строке на любой
ширине, поле стало вдвое короче (форма занимает половину карточки, 6 из 12
колонок). Правило `.case-field--folder` заменено на
`.case-card__body .case-field--folder` (специфичность выше). Блок «Заявка на
регистрацию дела в ЕИС» удалён из `app/templates/cases/detail.html`.
**Проверки:** `pytest -q` — 106 зелёных; живой сервер на 8016: подсказка
«Будет создана папка … в папке …», блока ЕИС нет.

## 10.12.2026 — кнопка «Создать»/«Открыть» папки наследственного дела

В карточке (`GET /cases/{id}?tab=requests`) строка «Папка наследственного
дела» перестроена в одну линию: подпись, поле с полным путём (`readonly`, путь
копируется) и кнопка справа; под полем — подсказка с будущим именем папки и
каталогом. Имя папки строит новый `app/core/case_folder.py`, каталог хранится
в новой колонке (миграция `alembic/versions/0006_case_folder.py`).
**Проверки:** `pytest -q` — 104 зелёных, в том числе
`test_case_folder_name_built_from_case_number`,
`test_html_requests_tab_folder_line`, `test_html_create_case_folder`.

## 10.12.2026 — `DB_ND.md`: поля базы наследственных дел

Новый `DB_ND.md` в корне (439 строк): где живут данные (Access `.mdb` и
PostgreSQL), все 27 полей таблицы `Inheritance` (тип, заполненность, смысл,
куда переносится), вложенные XML-поля `Testator`, `AddTestatorInfo`,
`CaseInfo`, соответствие 22 полям PostgreSQL. **Проверки:** скрипт-валидатор —
14 разделов, все поля описаны, у таблиц одинаковое число колонок, блоков кода
без закрытия нет, реальных ФИО и адресов нет — «проблем не найдено»;
однострочник `access_parser` из §13 — 27 колонок.

## 10.12.2026 — «Директорий по умолчанию» вместо «Данные для экспорта»

Секция «Данные для экспорта» (`type="file"`, `multipart/form-data`, «Удалить
файл») удалена из `app/templates/_inheritance_cases_panel.html`; вместо неё
панель «Директорий по умолчанию»: `readonly`-поле
`#inheritance_default_directory`, кнопка «Выбрать папку»
(`POST …/directory/pick`, окно Windows через новый
`app/core/folder_dialog.py`) и «Очистить поле». Настройка хранится в
`app/modules/inheritance_export/service.py`. **Проверки:** `pytest -q` — 93
зелёных (7 новых в `tests/test_settings.py`); `compileall` — 0; Jinja — 40
шаблонов; `check_pages.py` на 8010 — 12 адресов 200.

## 10.12.2026 — «№ дела» по ширине как «Серия и номер»

`app/static/css/styles.css`: `.case-field--num > input` — 132px → 152px, ровно
как у «Серии и номера» (`--doc`); `app/templates/base.html` —
`styles.css?v=30`. **Проверки:** `pytest -q` — 86 зелёных; скобки CSS 359/359;
uvicorn на 8010 отдаёт `width: 152px` для обоих правил.

## 10.12.2026 — карточка дела: «Состояние» в строке реквизитов

«Состояние» перенесено четвёртым полем в строку «№ дела — Дата открытия —
Дата окончания производства» (`app/templates/cases/detail.html`); класс поля —
`case-field case-field--status` без `--12`, бейджи больше не занимают
отдельную строку; `styles.css?v=29`. **Проверки:** `pytest -q` — 86 зелёных;
в `test_html_detail_shows_end_date_and_transfer` добавлена проверка порядка
полей и общего `.case-row`.

## 10.12.2026 — карточка дела: короткие поля потоком, зазор 18px

Короткие поля занимали `span 4`, а поле ввода было фиксированной ширины —
справа оставалось пустое место. Введён контейнер `.case-row` (флекс,
`gap: 10px 18px`, `flex-wrap`): поле получает ширину «подпись + значение»,
ширина акта — 222px, есть правила для ≤900px. Правки в
`app/templates/cases/{detail,form}.html` и `app/static/css/styles.css`.
**Проверки:** Jinja — 40 шаблонов; `detail.html` 36/36 `<div>`,
`form.html` 36/36, скобки CSS 357/357; `pytest -q` — 86 зелёных.

## 10.12.2026 — карточка дела: одна вертикаль полей, перенос, кегль

Колонка подписи в «Наследодателе» стала фиксированной
(`--case-label-w: 168px` вместо `max-content`), поэтому «ФИО наследодателя»,
«Место рождения», «Адрес наследодателя», «Дата смерти» и «Наименование ЗАГС»
стоят на одной вертикали; реквизиты документа переносятся, кегль выровнен.
**Проверки:** Jinja — 40 шаблонов; `detail.html` 33/33 `<div>`,
`form.html` 33/33, скобки CSS 352/352; `pytest -q` — 86 зелёных.

## 10.12.2026 — карточка наследственного дела по макету `карточка_нд.jpg`

Карточка `/cases/{id}` перерисована: заголовок «Дело № … ФИО наследодателя»,
вкладки «Подробно» / «Запросы», реквизиты четырьмя группами в рамках
(«Наследодатель», «Сведения о документе, удостоверяющем личность»,
«Наследственное дело», «Примечание»); значения — `disabled`-поля, карточка
только для просмотра; `block title` в `base.html`, `styles.css?v=26`.
**Проверки:** `compileall` — 0; Jinja — 40 шаблонов;
`node --check app/static/js/cases.js` — ES5 в порядке; `pytest -q` — 86
зелёных (обновлены 3 теста на новые подписи).

## 10.12.2026 — Этап 1-3: инвентаризация и память проекта

Режим — план (read-only), затем создание только `.cline/*`. Прочитан код
(`app/*`, модули, `alembic/versions/0001…0004`, `tests/conftest.py`,
`clinerules/*`, `memory-bank/*`, `README.md`, `PROJECT_MAP.md`). Факты: FastAPI
/ Uvicorn 0.32.1 / SQLAlchemy 2.0.36 / asyncpg / PostgreSQL / Alembic head
`0004`, 95 маршрутов, 40 шаблонов, 17 JS-файлов, 85 тестов; зафиксированы
10 решений пользователя. Созданы `.cline/PROJECT_MAP.md`, `ARCHITECTURE.md`,
`REQUIREMENTS.md`, `CONVENTIONS.md`, `RISKS.md`, `CHANGELOG_WORK.md`.
**Проверки (read-only):** `git status` — изменённых tracked-файлов нет;
HEAD `2c87c1f`; Python 3.12.10; Node v24.21.0; `pytest --collect-only -q` — 85
тестов; Jinja-разбор — 40 шаблонов OK. Код, БД, стили и зависимости не
менялись. Найдено: упоминание `_ensure_indexes()` без кода; устаревшие
докстринги `settings/models.py` и `tasks/models.py` (занесено в `RISKS.md`,
Р-9).

## Архив

- 2026-10: `memory-bank/archive/progress-2026-10.md`,
  `memory-bank/archive/activeContext-2026-10.md`
- 2026-11: `memory-bank/archive/progress-2026-11.md`,
  `memory-bank/archive/activeContext-2026-11.md`
- 2026-12: `memory-bank/archive/progress-2026-12.md` — хроника задач месяца
  (отдельный снимок `activeContext` за декабрь не создавался)

## Шаблон записи

```markdown
## ДД.ММ.ГГГГ — <короткое название задачи>

<что сделано: файлы и суть>. **Проверки:** `pytest -q` — N зелёных;
`compileall` — 0; `node --check` — OK; `check_pages.py` — все 200.
```
