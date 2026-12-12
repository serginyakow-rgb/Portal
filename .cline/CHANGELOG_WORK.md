# CHANGELOG_WORK — журнал работ по порталу

Формат записи: дата → режим (план/работа) → что сделано → проверки →
изменённые файлы → git-состояние. Новые записи сверху.

---

## 12.12.2026 — Письма «Уведомление о приеме …»: пропуск без разбора

**Режим:** работа.

### Причина

Исключение из разбора знало только полную фразу «Уведомление о приеме
запроса», поэтому другие письма о приёме («…о приеме заявления»,
«…о приеме документов») попадали в разбор: портал искал в них ссылки
и держал их непрочитанными.

### Что сделано

1. `app/adapters/mail_receiver.py` — в `NOTIFICATION_SUBJECTS` вместо
   «Уведомление о приеме запроса» стоит «Уведомление о приеме»: тема
   сравнивается по вхождению без учёта регистра (`_is_notification()`),
   поэтому подходит любое продолжение. Письмо после проверки отправителя
   помечается прочитанным (`uid("store", uid, "+FLAGS", "\Seen")`)
   и пропускается: ссылки не ищутся, вложения не собираются и файлы
   не скачиваются. Прежние темы обрабатываются как раньше.
2. `tests/test_rosreestr.py` — в `test_fetch_marks_notice_read_without_processing`
   добавлен случай «Уведомление о приеме заявления № 1234567».
3. `README.md`, `PROJECT_MAP.md` — формулировка в разделе «Ответы
   из Росреестра».

### Проверки

- `pytest tests/test_rosreestr.py -k notice -q` — 3 passed.
- `pytest tests/test_rosreestr.py -q` — 56 тестов, 55 passed, 1 skipped.
- `python -m compileall -q app tests` — без ошибок.
- `git diff --check` — без замечаний.

### Изменённые файлы

`app/adapters/mail_receiver.py`, `tests/test_rosreestr.py`, `README.md`,
`PROJECT_MAP.md`, `progress.md`, `.cline/CHANGELOG_WORK.md`.

### Git-состояние

- Ничего не закоммичено (HEAD `08e2159`); правка добавлена к изменениям
  того же рабочего дерева.

---

## 12.12.2026 — Письма-уведомления Росреестра: прочитано без разбора

**Режим:** работа.

### Причина

Вместе с ответами Росреестр присылает письма-уведомления («Уведомление
о приеме запроса», «Уведомление об изменении плановой даты»). Документов
в них нет, но раздел считал их непрочитанными письмами: ящик держал их
в «непрочитанных», а каждая проверка тратила время на поиск ссылок.

### Что сделано

1. `app/adapters/mail_receiver.py` — `NOTIFICATION_SUBJECTS` (две темы)
   и `_is_notification()`: тема сравнивается без учёта регистра по вхождению,
   поэтому номер обращения и слова вокруг не мешают. В `fetch_attachments()`
   после проверки отправителя такое письмо помечается прочитанным
   (`uid("store", uid, "+FLAGS", "\Seen")`) и пропускается: ссылки не ищутся,
   вложения не собираются, файлы не скачиваются. Вид письма описан
   в docstring функции; письма чужого отправителя по-прежнему остаются
   непрочитанными.
2. `tests/test_rosreestr.py` — у `html_letter()` появился параметр `subject`,
   добавлен `test_fetch_marks_notice_read_without_processing` (тема с номером
   КУВД и тема в верхнем регистре): письмо прочитано, `_download_link`
   не вызывался, вложений и ошибок в итоге нет.
3. `README.md`, `PROJECT_MAP.md` — новое поведение в разделе
   «Ответы из Росреестра».

### Проверки

- `pytest tests/test_rosreestr.py -k "fetch or collect_links or
  download_file_name or decode or sender" -q` — 17 passed.
- `pytest tests/test_rosreestr.py -k notice -q` — 2 passed.
- `pytest tests/test_rosreestr.py -q` — 55 тестов, 54 passed, 1 skipped
  (образцы реальных архивов не подключены).
- `pytest tests/test_mail_settings.py -q` — 39 passed.
- `python -m compileall -q app tests` — без ошибок.

### Изменённые файлы

`app/adapters/mail_receiver.py`, `tests/test_rosreestr.py`, `README.md`,
`PROJECT_MAP.md`, `progress.md`, `.cline/CHANGELOG_WORK.md`.

### Git-состояние

- Ничего не закоммичено: два файла кода и тестов изменены (HEAD `08e2159`),
  документация правится в этом же рабочем дереве.

---

## 12.12.2026 — Поле «Проверять письма от адресата» в настройках ящика Росреестра

**Режим:** работа.

### Причина

В папке нотариуса лежат письма от разных адресатов, а раздел забирал
ZIP/XML у всех непрочитанных писем. Ответы Росреестра приходят только
с `noreply-site@rosreestr.ru`, поэтому нужно было ограничить чтение
одним адресом — и настраивать это так же, как остальные параметры ящика.

### Что сделано

1. `app/services/mail_settings.py` — `DEFAULT_SENDER_FILTER =
   "noreply-site@rosreestr.ru"`, `MAX_SENDER_FILTER_LEN = 300`; поле
   `sender_filter` у `MailAccount` и `MailAccountView`, в чтении и записи
   записи, в `add_account`/`update_account`. Запись без поля (файл
   прежней версии) читается со значением по умолчанию; ящик из `mail.env`
   тоже получает его, поэтому новый ящик открывается заполненным.
2. `app/modules/settings/schemas.py` — `MailAccountInput.sender_filter`
   и `validate_sender_filter`: не длиннее предела, без кавычек и пробелов
   (адрес уходит в команду `SEARCH FROM` IMAP), требует «@»; пустое
   значение разрешено — «читать все письма».
3. `app/modules/settings/routes.py` — `_mail_form_values`,
   `_mail_form_from_post` и `_mail_account_input` знают новое поле.
   В `Form()` значения по умолчанию нет: FastAPI подставляет default
   и для пустой строки, поэтому стереть поле («все письма») было бы
   нельзя; адрес по умолчанию даёт сама форма.
4. `app/services/rosreestr_response_service.py` — `sender_filter`
   передаётся в `mail_receiver.Mailbox`.
5. `app/adapters/mail_receiver.py` — `Mailbox.sender_filter`,
   `_search_from()` (критерий `FROM "<адрес>"` в `uid("search", ...)`)
   и `_sender_matches()` (`parseaddr`, регистр не важен). Заголовок `From`
   проверяется повторно: чужое письмо не импортируется, не скачивается
   и остаётся непрочитанным. Без фильтра поиск — прежний `UNSEEN`.
6. `app/templates/_rosreestr_mail_panel.html` — поле
   `id="mail_sender_filter"` с подсказкой, после папки и перед галками;
   `form_sender_filter` нового ящика заполнен адресом Росреестра.
7. Тесты: `tests/test_mail_settings.py` — значения по умолчанию (новый
   ящик, `mail.env`, старая запись), сохранение своего и пустого адреса,
   проверки схемы, поле на странице, передача в `Mailbox`;
   `tests/test_rosreestr.py` — `html_letter(..., sender=…)`, `FakeImap`
   запоминает поисковые запросы,
   `test_sender_matches_ignores_case_and_display_name`,
   `test_fetch_reads_only_letters_from_sender_filter`,
   `test_fetch_without_sender_filter_searches_all_unread`.

### Проверки

- `pytest tests/test_mail_settings.py tests/test_rosreestr.py -q` — <итог>.
- `python -m compileall -q app tests` — без ошибок.

### Изменённые файлы

`app/services/mail_settings.py`, `app/modules/settings/schemas.py`,
`app/modules/settings/routes.py`, `app/services/rosreestr_response_service.py`,
`app/adapters/mail_receiver.py`, `app/templates/_rosreestr_mail_panel.html`,
`tests/test_mail_settings.py`, `tests/test_rosreestr.py`, `README.md`,
`PROJECT_MAP.md`, `progress.md`.

### Git-состояние

- Ничего не закоммичено: раздел «Росреестр» целиком ещё untracked.


## 12.12.2026 — Проверка доступа к папке при сохранении ящика Росреестра

**Режим:** работа.

### Причина

Ящик сохранялся без проверки: опечатка в имени папки или старый пароль
приложения обнаруживались только кнопкой «Проверить почту» или ночным
планировщиком, когда ответы Росреестра уже не приходили.

### Что сделано

1. `app/adapters/mail_receiver.py` — `MailFolderStatus(folder, messages)`
   и блокирующий `check_mailbox(mailbox)`: `IMAP4_SSL` с отдельным таймаутом
   `MAIL_CHECK_TIMEOUT = 15` (страница настроек ждёт результат синхронно),
   `login`, `_select_folder(..., readonly=True)`, `logout`. Папка открывается
   только на чтение, поэтому проверка не помечает письма прочитанными и
   ничего не скачивает. `_select_folder` возвращает число писем через
   `_folder_count` — его показывает проверка почты. `MailError` различает
   неверный логин/пароль, недоступный сервер и отсутствующую папку; пароль
   в текст ошибки не попадает.
2. `app/modules/settings/routes.py` — `_mailbox_for_check()` собирает ящик из
   данных формы, `_mail_access_error()` вызывает проверку через
   `run_in_threadpool` (IMAP блокирующий). Проверка стоит перед
   `create_account`/`update_account`; при правке с пустым полем пароля
   используется сохранённый пароль. Отказ — 400 и форма с введёнными
   значениями, успех — редирект с `checked=1`; «Взять ящик из mail.env»
   проверку не запускает (там уже сохранённые значения).
3. `app/templates/_rosreestr_mail_panel.html` — блок «Проверка пройдена»,
   кнопка `name="skip_check" value="1"` «Сохранить без проверки» рядом
   с основной кнопкой формы, обновлённые подсказки формы и правки.
4. Тесты: в `tests/test_mail_settings.py` фикстура `mail_check_ok` подменяет
   `check_mailbox` и запоминает переданные ящики; новые
   `test_create_requires_available_folder`, `test_create_without_check_saves_account`,
   `test_update_requires_available_folder`; в существующих тестах добавлены
   проверки `checked=1`, пароля и папки. В `tests/test_rosreestr.py` —
   `test_check_mailbox_opens_folder_readonly`,
   `test_check_mailbox_reports_bad_login`,
   `test_check_mailbox_reports_unavailable_folder`,
   `test_check_mailbox_reports_unreachable_server`.
5. Документация: `README.md` (раздел о ящике), `PROJECT_MAP.md` (§4.4),
   `progress.md`.

### Проверки

- `pytest tests/test_mail_settings.py -q` — 31 зелёный.
- `pytest tests/test_rosreestr.py -q` — 50 зелёных.
- `python -m compileall -q app tests` — без ошибок.

### Изменённые файлы

`app/adapters/mail_receiver.py`, `app/modules/settings/routes.py`,
`app/templates/_rosreestr_mail_panel.html`, `tests/test_mail_settings.py`,
`tests/test_rosreestr.py`, `README.md`, `PROJECT_MAP.md`, `progress.md`.

### Git-состояние

- Ничего не закоммичено: раздел «Росреестр» целиком ещё untracked.


**Режим:** работа.

### Причина

Имя папки с письмами Росреестра можно было задать только латиницей: `imaplib`
кодирует аргументы команд как ASCII (`self._encoding = 'ascii'`), поэтому
`select('"Росреестр"')` падал с `UnicodeEncodeError`, и «Проверить почту»
отдавала страницу «Internal Server Error» вместо результата.

### Что сделано

1. `app/adapters/mail_receiver.py` — `_modified_utf7()` переводит имя папки
   в modified UTF-7 (RFC 3501, §5.1.3: UTF-16BE → base64 без padding, «/» → «,»,
   печатный ASCII как есть, «&» → «&-»), `_folder_candidates()` отдаёт имя
   в кавычках, `_select_folder()` выбирает папку: сначала UTF-7, при отказе
   сервера — UTF-8 байтами (`imaplib` байтовый аргумент не перекодирует).
   Группа не-ASCII начинается с «&» и заканчивается «-»; это сверено с именем
   из `LIST` (`&BCAEMAQxBD4EQgQw-/Rosreestr`) отдельным тестом
   `test_modified_utf7_matches_name_from_server`.
   Строка настроек и страница хранят читаемое имя («Работа/Rosreestr»),
   кодируется только команда IMAP.
2. Проверка на реальном ящике (`imap.mail.ru`, пробник `tmp_folder_probe.py`,
   папка выбиралась только для чтения): `LIST` отдаёт
   `&BCAEMAQxBD4EQgQw-/Rosreestr`, `SELECT` с UTF-7 — `NO [NONEXISTENT]`,
   `SELECT` с UTF-8 — `OK`, 420 писем, 2 непрочитанных, в каждом письме
   1 ссылка на скачивание (вложений в письмах нет). Отсюда и откат на UTF-8.
3. Там же: `UnicodeError` добавлен в `except` проверки почты — сбой кодировки
   становится `MailError` с текстом в разделе, а не 500.
4. `app/modules/settings/schemas.py` не менялся: кириллица в имени папки
   разрешена и раньше, запрещена только кавычка.
5. Тесты: `tests/test_rosreestr.py` — `FakeImap.select` кодирует строковый
   аргумент в ASCII (как настоящий imaplib), принимает байтовый и запоминает
   папку; добавлены `test_modified_utf7_encodes_russian_folder`,
   `test_fetch_selects_russian_folder`, `test_fetch_reports_unavailable_folder`,
   `test_folder_candidates_try_utf7_then_utf8`,
   `test_fetch_retries_folder_as_utf8` (сервер, как `imap.mail.ru`, отвечает
   на UTF-7 отказом и открывает папку только в UTF-8).
   `tests/test_mail_settings.py` — `test_create_account_with_russian_folder`
   (сохранение через форму и показ в правке) и
   `test_sync_reports_mail_error_instead_of_crashing` (ошибка IMAP в `errors`).
6. Документация: `README.md` (раздел «Ответы из Росреестра: почтовый ящик»),
   `PROJECT_MAP.md` (§4.4 «Настройки», абзац о ящике).

### Проверки

- `pytest tests/test_rosreestr.py tests/test_mail_settings.py -q` — 74 зелёных
  (72 + 2), код возврата `exit=0`.
- Реальный ящик: пробник вызвал production-функцию `_select_folder()` — папка
  «Работа/Rosreestr» открылась после отказа сервера на UTF-7, писем 420,
  непрочитанных 2, в каждом по ссылке на скачивание файла; письма читались
  `BODY.PEEK[]`, пометок прочитанным не ставилось, файлы по ссылкам не
  скачивались (ссылки одноразовые — токен не расходовался).

### Изменённые файлы

`app/adapters/mail_receiver.py`, `tests/test_rosreestr.py`,
`tests/test_mail_settings.py`, `README.md`, `PROJECT_MAP.md`, `progress.md`.

### Git-состояние

- Раздел «Росреестр» ещё не закоммичен (файлы раздела — untracked); правки
  внесены поверх него, коммит не делался.
- Временные файлы проверки (`tmp_folder_probe.py`, `pytest-fix.out`,
  `run_pytest_tmp.cmd`, `probe-folder.*`, `pytest-new.*`) удалены, в рабочем
  дереве их нет.

---

## 12.12.2026 — Настройки ящика Росреестра и две галки обработки ответов

**Режим:** работа.

### Причина

Ящик раздела «Ответы из Росреестра» задавался только в `mail.env`: ни папку,
ни автоматическую привязку ответов и копию архива в папку дела нельзя было
включить или выключить из портала.

### Что сделано

1. `app/services/mail_settings.py` — новый сервис: ящики в
   `config/rosreestr/mail.json` (атомарная запись через временный файл),
   `MailAccount`/`MailAccountView`, `add_account`, `update_account`
   (пустой пароль не меняет сохранённый), `delete_account`, `set_active`,
   `seed_from_env`, `effective_account()` (основной сохранённый ящик или
   `MAIL_*` из `mail.env` с обеими галками включёнными), `is_configured()`,
   `autolink_enabled()`.
2. `app/adapters/mail_receiver.py` — dataclass `Mailbox` и параметр
   `fetch_attachments(mailbox=None)`: ящик передаёт сервис, без параметра
   адаптер берёт `MAIL_*` из `mail.env` (прежние тесты не меняются).
3. `rosreestr_response_service.sync_mailbox()` собирает `Mailbox` из
   `effective_account()`; сообщение «Почта не настроена» — из сервиса.
4. `rosreestr_scheduler.start_scheduler()` проверяет почту через
   `mail_settings.is_configured()`.
5. `rosreestr_link_service.py` — галки внутри процедур:
   `link_response(..., copy_file=True)` копирует архив только при включённой
   настройке; `autolink_response()` не связывает ответ при выключенной
   автопривязке и передаёт вторую галку; `link_manual()` передаёт вторую
   галку. `import_attachment()` и `autolink_all()` не менялись.
6. `modules/settings/schemas.py` — `MailAccountInput`: порт 1–65535,
   кавычка в имени папки запрещена (ломает выбор папки в IMAP), своя папка
   требует имя, вторая галка без первой снимается.
7. `modules/settings/routes.py` — раздел `/settings/rosreestr-mail`
   (`GET`, create, update, delete, active, from-env);
   `templates/_rosreestr_mail_panel.html`; пункт меню, партиал и
   `js/rosreestr-mail.js` в `settings/index.html`.
8. `web/rosreestr_routes.py` и `templates/rosreestr/list.html` — кнопка
   «Автопривязка» блокируется при выключенной настройке, POST возвращает
   `?autolink_disabled=1` с предупреждением.

### Проверки

- `tests/test_mail_settings.py` — 26 тестов: файл настроек, схема формы,
  страница настроек и галки в импорте (без автопривязки ответ не связывается;
  без копии файл не появляется в папке дела; с копией — появляется).
- `tests/conftest.py` — автофикстура `mail_settings_dir` (временный каталог
  вместо `config/rosreestr`) и общая фикстура `storage`.
- `tests/test_rosreestr.py` — заглушки `fetch_attachments` принимают `mailbox`.
- `pytest tests/test_mail_settings.py tests/test_settings.py
  tests/test_rosreestr.py -q` — 85 зелёных; полный `pytest -q` — 178 зелёных.

### Изменённые файлы

- `app/services/mail_settings.py` (новый), `app/services/rosreestr_link_service.py`,
  `app/services/rosreestr_response_service.py`, `app/services/rosreestr_scheduler.py`,
  `app/adapters/mail_receiver.py`, `app/modules/settings/schemas.py`,
  `app/modules/settings/routes.py`, `app/web/rosreestr_routes.py`,
  `app/templates/_rosreestr_mail_panel.html` (новый),
  `app/templates/settings/index.html`, `app/templates/rosreestr/list.html`,
  `app/static/js/rosreestr-mail.js` (новый).
- Тесты: `tests/conftest.py`, `tests/test_mail_settings.py` (новый),
  `tests/test_rosreestr.py`.
- Документация: `README.md`, `PROJECT_MAP.md`, `progress.md`, `.env.example`.

---


## 12.12.2026 — Повторная привязка ответа Росреестра сохраняет долю

**Режим:** работа.

### Причина

`rosreestr_responses` хранит только первый объект документа в сводных полях
`cadastral_number`, `object_type`, `address`; поля `share` у ответа нет.
При первичной привязке доля бралась из разобранного XML, но отвязка удаляла
строки `properties`. Ручная привязка и «Автопривязка» после этого собирали
объект из сводных полей ответа, где доли нет, поэтому в деле появлялся объект
без доли наследодателя.

### Что сделано

1. `rosreestr_link_service._properties_for_link()` — единый источник объектов
   для ручной и автоматической привязки. Сначала берутся уже созданные строки
   ответа, после отвязки — сохранённый ZIP/XML разбирается заново через
   `parse_attachment()`. Сводные поля ответа остаются только резервом, если
   архив недоступен или повреждён.
2. Повторный разбор возвращает не только долю, но и **все** объекты документа,
   а не только первый, сохранённый в полях для списка.
3. Чтение и разбор архива выполняются в пуле потоков (`asyncio.to_thread`),
   поэтому event loop не блокируется. В поток передаются путь, имя файла и id,
   а не ORM-объект.
4. `autolink_response()` и `link_manual()` используют общий помощник; тексты
   docstring описывают поведение после отвязки.

### Проверки

- В `tests/test_rosreestr.py` добавлен сценарий «отвязка → ручная привязка →
  отвязка → Автопривязка»: после обеих повторных привязок доля `1/2`
  сохраняется, источник связи — `manual` / `auto_fio`.
- Доля проверяется и в существующих тестах ручной (`1/3`) и автоматической
  (`1/2`) привязки.
- `pytest tests/test_rosreestr.py -q` — **40 зелёных**, exit code 0.
- `pytest -q` — **152 зелёных**, exit code 0.

### Изменённые файлы

- `app/services/rosreestr_link_service.py`, `tests/test_rosreestr.py`,
  `progress.md`, этот журнал.

### Git-состояние

- Правки внесены поверх незакоммиченного раздела «Росреестр»; коммит не
  выполнялся.

---

## 12.12.2026 — Отвязка ответа Росреестра сохраняет архив

**Режим:** работа.

### Что сделано

1. `rosreestr_link_service.unlink_response()` больше не удаляет сохранённый
   ZIP/XML и не очищает `response.stored_path`. Отвязка удаляет только
   объекты `properties`, созданные этим ответом, и сбрасывает `case_id` /
   `link_source`. Запись ответа остаётся историей вместе с архивом.
2. Поэтому кнопка **«Скачать архив»** в карточке `/rosreestr/{id}` не
   пропадает после отвязки: шаблон показывает её при заполненном
   `stored_path`, а маршрут `/rosreestr/{id}/download` отдаёт файл как
   раньше.
3. Тексты подтверждения и результата отвязки в
   `app/templates/rosreestr/detail.html` исправлены: архив не удаляется, а
   остаётся доступным для скачивания. Docstring’и модели, сервиса, API и
   HTML-маршрута приведены в соответствие.
4. Удаление самой записи ответа (`DELETE /api/v1/rosreestr/{id}` и кнопка
   «Удалить») по-прежнему удаляет архив: без записи ответа файл недоступен.

### Проверки

- В `tests/test_rosreestr.py` тест ручной привязки/отвязки теперь проверяет,
  что после `POST /api/v1/rosreestr/{id}/unlink` файл существует,
  `stored_path` не очищен, `GET .../download` отвечает 200 и начинается с
  `PK`, а в HTML-карточке осталась ссылка «Скачать архив».
- `pytest tests/test_rosreestr.py -q` — **39 зелёных**, exit code 0.
- `pytest -q` — **151 зелёный**, exit code 0.
- Портал перезапущен на `127.0.0.1:8010`: `/auth/login` — 200,
  `/rosreestr/` без сессии — 303 на форму входа.

### Изменённые файлы

- `app/services/rosreestr_link_service.py`,
  `app/api/v1/rosreestr.py`, `app/web/rosreestr_routes.py`,
  `app/models/rosreestr.py`.
- `app/templates/rosreestr/detail.html`, `tests/test_rosreestr.py`,
  `progress.md`, этот журнал.

### Git-состояние

- Правки внесены поверх незакоммиченного раздела «Росреестр»; коммит не
  выполнялся.

---

## 12.12.2026 — Привязка ответа Росреестра: без дублей и с копией архива

**Режим:** работа.

### Что сделано

1. Привязка ответа к наследственному делу больше не добавляет объект, если
   в деле уже есть объект с таким же кадастровым номером. Проверка идёт по
   **всем** строкам `properties` дела, а не только по объектам этого ответа;
   номер сравнивается без учёта регистра и лишних пробелов. Поэтому повторный
   ответ по той же квартире/участку не создаёт вторую строку в деле.
2. После успешной привязки архив ответа копируется в папку наследственного
   дела (`notary_probate.cases.case_folder`). Для этого в
   `rosreestr_files.py` появился `copy_to_case_folder()`:
   - имя из письма очищается от каталогов и запрещённых Windows символов
     (`PureWindowsPath(...).name` + `clean_name`), поэтому `..\..\file.zip`
     не выйдет за пределы папки дела;
   - файл пишется во временное имя и переименовывается через `os.replace` —
     обрыв не оставит недописанный ZIP/XML;
   - повторная привязка того же ответа не создаёт копию: совпадающий по
     содержимому файл остаётся один;
   - если имя занято другим документом, копия получает суффикс ` (2)`,
     ` (3)` и так далее.
3. `link_response`/`link_manual` возвращают `LinkOutcome` с полями
   `response`, `file_path`, `file_error`. Ошибка копирования (папка не задана,
   путь устарел, нет прав) **не откатывает** привязку: дело и объекты уже
   сохранены, а карточка ответа показывает предупреждение. При успехе —
   зелёное сообщение «Файл скопирован в папку дела: <полный путь>».
4. HTML-маршрут привязки передаёт итог в query (`file_copied` или
   `file_error`), карточка `/rosreestr/{id}` выводит его через
   `status_done`/`status_warn`.

### Проверки

- `pytest tests/test_rosreestr.py -q` — **39 зелёных** (было 35).
  Новые тесты: ручная привязка не дублирует уже существующий объект дела;
  архив копируется в папку дела и путь показывается в карточке; повторная
  привязка не создаёт второй файл; одинаковые имена с разным содержимым
  получают суффикс ` (2)`, а повторное копирование второго файла находит
  свою копию по содержимому и не создаёт ` (3)`.
- `pytest -q` — **151 зелёный**, 0 ошибок и пропусков.
- Прогон полного файла `tests/test_rosreestr.py` — 39/39.

### Изменённые файлы

- `app/services/rosreestr_files.py` — `copy_to_case_folder` и файловые
  помощники (`_copy_name`, `_same_content`, `_target_for_copy`).
- `app/services/rosreestr_link_service.py` — `LinkOutcome`, дедупликация по
  всем объектам дела, копирование архива после коммита.
- `app/web/rosreestr_routes.py`, `app/templates/rosreestr/detail.html` —
  итог копирования в карточке ответа.
- `tests/test_rosreestr.py`, `progress.md`, этот журнал.

### Git-состояние

- Правки внесены поверх незакоммиченного раздела «Росреестр»; коммит не
  выполнялся.

---

## 12.12.2026 — Удаление ответа Росреестра из карточки

**Режим:** работа.

### Что сделано

1. В карточке ответа `/rosreestr/{id}` рядом с «Скачать архив» появилась
   кнопка **«Удалить»**. Она отправляет `POST /rosreestr/{id}/delete` и после
   подтверждения в своём `<dialog>` (js/cases.js, без `window.confirm()`)
   удаляет строку ответа и сохранённый ZIP/XML-архив, затем возвращает
   список с сообщением «Ответ Росреестра удалён вместе с сохранённым
   архивом».
2. Объекты недвижимости, созданные ответом, остаются в наследственном деле:
   внешний ключ `properties.source_response_id` объявлен с
   `ON DELETE SET NULL`, поэтому у них очищается только источник. Так
   история объектов дела не теряется — это поведение уже было заложено
   схемой и миграцией `0007`.
3. Сервис `rosreestr_response_service.delete_response`: строка удаляется и
   коммитится, файл убирается после коммита через
   `rosreestr_files.remove_file` (проверка пути внутри `STORAGE_DIR`
   сохраняется). Отсутствующий ответ — `RosreestrNotFound` (404), повторная
   отправка формы — тот же итог.
4. Для паритета JSON-API добавлен `DELETE /api/v1/rosreestr/{id}` с ответом
   `204 No Content`; неизвестный id — 404 `ROSREESTR_NOT_FOUND`.
5. `js/cases.js` научился брать подпись кнопки подтверждения из
   `data-confirm-action` формы: в карточке ответа это «Отвязать» для
   отвязки и «Удалить» для удаления. Версия статики поднята до `?v=5` в
   обеих карточках.

### Проверки

- `python -m compileall -q` по изменённым модулям — без ошибок;
  `node --check app/static/js/cases.js` — синтаксис ES5 в порядке.
- `pytest tests/test_rosreestr.py` — **35 зелёных**. Новые тесты: удаление
  из карточки (строка и архив исчезают, объект остаётся с пустым
  `source_response_id`, повторный POST идемпотентен) и
  `DELETE /api/v1/rosreestr/{id}` (204, затем 404); маршруты удаления
  добавлены в проверку доступа без сессии.
- `pytest -q` — **147 зелёных**, 0 ошибок и пропусков.
- Живой портал на `127.0.0.1:8010` перезапущен: `/auth/login` — 200,
  `/rosreestr/` без входа — 303; в OpenAPI у `/api/v1/rosreestr/{id}` есть
  методы `delete,get`; отдаваемый `static/js/cases.js` содержит
  `data-confirm-action`.

### Изменённые файлы

- `app/repositories/rosreestr_repository.py`,
  `app/services/rosreestr_response_service.py`,
  `app/api/v1/rosreestr.py`, `app/web/rosreestr_routes.py`.
- `app/templates/rosreestr/{detail,list}.html`,
  `app/templates/cases/detail.html`, `app/static/js/cases.js`.
- `tests/test_rosreestr.py`, `progress.md`, этот журнал.

### Git-состояние

- Правки внесены поверх незакоммиченного раздела «Росреестр»; коммит не
  выполнялся.

---

## 12.12.2026 — Документы Росреестра по ссылкам из писем

**Режим:** работа.

### Что сделано

1. Причина жалобы «Проверить почту»: письма Росреестра приходили без
   вложений — документ лежал ссылкой `https://lk.rosreestr.ru/filestorage/
   download?token=…` в HTML. `fetch_attachments` собирал только MIME-вложения
   и в конце безусловно ставил `\Seen`, поэтому письма становились
   прочитанными, а документы в портал не попадали.
2. `mail_receiver.py`: из текстовой и HTML-части письма собираются ссылки
   (`_body_text`, `_collect_links`), берутся только `https` +
   `lk.rosreestr.ru` + `/filestorage/download` (`_allowed_link`), без
   повторов и не больше 10 на письмо; ответ проверяется на ZIP (`PK`) или
   XML (`<`), лимит 64 МиБ. Скачивание — системным `curl.exe` (Windows
   Schannel) с браузерными `User-Agent`/`Accept`: Python-TLS получает
   `tlsv1 alert decode error`, а `curl` без UA — 403. URL передаётся через
   `--config -` (stdin), чтобы токен не попадал в список процессов; `httpx`
   оставлен резервом для других ОС.
3. Имя скачанного файла — по шаблону правил (`rosreestr_rules.md`, раздел 11):
   `<тип документа>_<дата ISO>_<объект>.zip`. Тип определяется по XML
   внутри архива, дата — из имени XML (`Vedomstvo-<дата>`), иначе дата
   письма; объект — тип и адрес первого объекта, а для «Cправки о правах
   отд. л.» — ФИО. Поэтому `display_name` в списке и карточке тоже считается
   правилами: «Справка о правах Буракаева Т.Г.», «Выписка ЕГРН …». Если
   содержимое не разбирается, остаются прежние источники:
   `Content-Disposition`, иначе тема письма и номер КУВД. Обрезка длинного
   имени больше не съедает расширение.
4. `fetch_attachments` объединяет скачанные файлы и вложения; письмо
   импортируется целиком и помечается `\Seen` только если все ссылки
   скачаны. Частично скачанное письмо не отдаётся в импорт: иначе при
   повторе сместятся индексы в `message_id` и появится дубль. При ошибке
   письмо остаётся непрочитанным и повторяется при следующей проверке; от
   повторов уже импортированных писем защищает уникальный `message_id`.
5. Ошибки скачивания возвращаются в итог проверки (`errors`), а не молча
   теряются.

### Проверки

- `pytest tests/test_rosreestr.py` — 33 зелёных (10 новых: отбор ссылок,
  имя файла по шаблону правил для справки и выписки, дата из имени XML,
  имя из содержимого при скачивании, сохранение серверного имени как
  запасной вариант, скачивание со `Seen`, письмо без `Seen` при ошибке,
  повтор после частичного сбоя ссылок).
- Живой ящик 12.12.2026: 3 непрочитанных письма (UID 451659, 451665,
  451667) — справка, выписка и кадастровая выписка по объекту
  `02:59:070304:129`; все скачаны и разобраны.
- Боевой `sync_mailbox` (то же, что кнопка): `scanned=3, added=3, skipped=0,
  errors=[]`; у трёх строк `stored=True`, `message_id` уникальны; UNSEEN
  после проверки — 0. Импорт шёл до правки имени, поэтому у этих трёх строк
  остались имена по теме письма; новые скачивания уже различаются типом и
  объектом.
- Прогон нового имени на реальных архивах: справка →
  `Cправка о правах отд. л._2026-12-11_Буракаева Тамара Геннадьевна.zip`
  (`display_name` — «Справка о правах Буракаева Т.Г.»), выписка и кадастр —
  `<тип>_2026-12-11_<объект>_<адрес>.zip`.
- Портал перезапущен на 8010 с новым кодом, `GET /auth/login` — 200.

### Изменённые файлы

- `app/adapters/mail_receiver.py`, `tests/test_rosreestr.py`.
- Документация: `progress.md`, этот журнал.

### Git-состояние

- Раздел «Росреестр» ещё не закоммичен (файлы раздела — untracked); правки
  12.12.2026 внесены поверх.

---

## 10.12.2026 — XML наследодателя для запросов в Росреестр (вкладка «Запросы»)

**Режим:** работа.

### Что сделано

1. На вкладке «Запросы» карточки дела под строкой «Папка наследственного
   дела» появилась строка «Данные наследодателя в XML формате для запросов в
   Росреестр»: надпись слева, кнопка «Создать» справа (`.case-xml` в
   `cases/detail.html`, стили — сразу после `.case-folder__hint`). Строка
   остаётся одной линией и на узком экране. Ссылка на CSS в `base.html`
   поднята до `?v=33` — иначе браузер отдаёт старый файл из кэша.
2. Пока в поле «Папка наследственного дела» пусто, кнопка неактивна
   (`disabled` + подсказка «Сначала создайте папку наследственного дела»):
   файл писать некуда. Для неактивных кнопок добавлено общее правило
   `.btn:disabled` (opacity .5, `cursor: not-allowed`).
3. Новый модуль `app/core/rosreestr_xml.py`: `build_xml()` повторяет образец
   `образец.xml` из корня проекта (`n1:importRightHolder` →
   `n1:person` → `n1:idDocument`, порядок тегов сохранён), `build_file_name()`
   даёт «Фамилия Имя Отчество.xml», `create_xml_file()` пишет файл в папку
   дела (UTF-8, CRLF — как в образце). Сверка с образцом: файл побайтово
   совпал, кроме `snils` (СНИЛС в карточке дела не хранится — тег пуст).
4. Маршрут `POST /cases/{id}/rosreestr-xml`: `303` на `?tab=requests` с
   `xml_created=<полный путь>` (зелёная строка) или `xml_error=…`
   (предупреждение: папка не создана, папку переместили, запись не удалась).
   Параметры добавлены в `cases_detail` (`xml_created`, `xml_error`).
5. Что попадает в теги: ФИО, дата и место рождения, адрес, кем и когда выдан
   документ — из карточки; `country` = `848000000643` и `type` =
   `008001001000` — постоянные значения образца; `series`/`number` — первые
   четыре и последние шесть цифр поля «Серия и номер»; `sex` — по отчеству,
   без отчества — по имени (отдельного поля «пол» в деле нет).
6. `case_folder._clean_name` стал публичным `clean_name`: им же чистится имя
   XML-файла от запрещённых Windows символов.

### Проверки

- `python -m pytest -q` — 112 зелёных (44 в `test_cases.py`, 49 + 19 в
  остальных файлах).
- Сверка с образцом через `difflib` — единственное отличие `snils` (в
  образце `000-000-000 00`, в портале пусто): данных СНИЛС в карточке нет.
- Вёрстка — headless Chrome при 1440 и 820 px: кнопка справа от надписи
  (`btnRightOfText=true`), по центру строки (`centerDiff=0`), у неактивной
  `opacity=0.5`, `cursor=not-allowed`.

### Изменённые файлы

- `app/core/rosreestr_xml.py` (новый), `app/core/case_folder.py`
  (`clean_name`), `app/web/routes.py` (маршрут и параметры карточки),
  `app/templates/cases/detail.html` (строка XML и статусы),
  `app/static/css/styles.css` (`.case-xml`, `.btn:disabled`),
  `app/templates/base.html` (`?v=33`), `tests/test_cases.py` (шесть новых
  тестов и путь `POST /cases/1/rosreestr-xml` в проверке доступа).
- Документация: `README.md`, `PROJECT_MAP.md`, `.cline/PROJECT_MAP.md`,
  `.cline/ARCHITECTURE.md`, `.cline/CHANGELOG_WORK.md`,
  `memory-bank/activeContext.md`, `memory-bank/progress.md`.

### git

Рабочее дерево не закоммичено — в нём изменения этой задачи и предыдущих
(папка дела, выбор папки, импорт). Новый файл задачи:
`app/core/rosreestr_xml.py`; образец `образец.xml` лежит в
корне проекта.

---

## 10.12.2026 — правки по замечаниям к строке «Папка наследственного дела»

**Режим:** работа.

### Что сделано

1. Кнопка «Создать»/«Открыть» — справа от поля в той же строке на любой
   ширине, а само поле стало вдвое короче: форма занимает половину карточки
   (6 из 12 колонок), поле — остаток половины. Правило `.case-field--folder`
   заменено на `.case-card__body .case-field--folder` (специфичность выше,
   чем у `.case-field` и `.case-field--12`, иначе раскладку решал порядок
   правил), в `@media (max-width: 900px)` — `span 12` и своя сетка
   `max-content minmax(0, 1fr) max-content`. Ссылка на CSS в `base.html`
   поднята до `?v=32`: без смены версии браузер держал старый файл из кэша,
   и правки вёрстки не были видны (кнопка оставалась под полем).
2. Блок «Заявка на регистрацию дела в ЕИС» удалён из карточки (вкладка
   «Запросы»): задания показывать это поле не было. Данные не тронуты —
   `draft_state` остаётся в `notary_probate.cases`, обновляется экспортом из
   Access и отдаётся API.
3. Ложное «Папка для наследственных дел не выбрана…» при выбранной папке.
   Настройка на месте: в `config/inheritance_cases/settings.json` лежит
   `"default_directory": "E:\\01-19 РОСРЕЕСТР"`. Ложная надпись приходила
   из-за рассинхрона кода и шаблона: процесс портала (`start.bat 8010`,
   запущен 10.12 в 14:23) держал старый `app/web/routes.py`, где `cases_detail`
   не передавал `folder_base`, а Jinja перечитывает шаблоны с диска без
   перезапуска. Новый шаблон видел `folder_base` как Undefined (falsy) и
   показывал ветку «не выбрана». Теперь шаблон различает «настройки нет»
   (`folder_base` = None) и «маршрут не передал переменную»
   (`folder_base is undefined`) — во втором случае подсказка молчит. У
   пользователя надпись исчезнет сразу после обновления шаблона, а подсказку
   с каталогом «E:\01-19 РОСРЕЕСТР» вернёт перезапуск портала.

### Проверки

- `pytest -q` — 106 зелёных (38 + 49 + 19).
- Живой сервер на 8016, карточка 1701: подсказка «Будет создана папка
  «НД 2026-242 Федотов Е.А» в папке «E:\01-19 РОСРЕЕСТР»», блока «Заявка на
  регистрацию дела в ЕИС» нет, строка папки и заглушка «Запросы по делу пока
  не ведутся» на месте.
- `git diff --check` — чисто.

### Изменённые файлы

- `app/templates/cases/detail.html` — блок ЕИС удалён; подсказка различает
  «настройки нет» и «переменной нет в контексте»;
- `app/static/css/styles.css` — `.case-card__body .case-field--folder` и
  отдельная сетка строки папки в `@media (max-width: 900px)`;
- `tests/test_cases.py` — `test_html_requests_tab_hides_draft_state`,
  `test_html_requests_tab_hint_without_directory_setting`,
  `test_requests_tab_hint_is_silent_without_folder_base` (+ helper
  `_render_requests_tab` для рендера шаблона без `folder_base`);
- `tests/test_inheritance_export.py` — `test_export_saves_draft_state`,
  `test_export_updates_draft_state` (проверяют API, а не карточку);
- `README.md`, `DB_ND.md`, `PROJECT_MAP.md`, `memory-bank/activeContext.md`,
  `memory-bank/progress.md`.

### Git

Коммит не делался (отдельный шаг).

---

## 10.12.2026 — кнопка «Создать»/«Открыть» папки наследственного дела

**Режим:** работа.

### Что сделано

1. Карточка `GET /cases/{id}?tab=requests`: строка «Папка наследственного
   дела» перестроена — подпись, поле с полным путём и кнопка справа теперь
   стоят в одну линию (`.case-field--folder`, три колонки: подпись, путь,
   кнопка). Поле `readonly` (путь копируется), под ним подсказка с будущим
   именем папки и каталогом из настроек.
2. Новое поле `notary_probate.cases.case_folder` — миграция `0006_case_folder`
   (`varchar(500) NULL`); модель `Case`, схемы `CaseCreate`/`CaseUpdate`/
   `CaseRead` (`MAX_CASE_FOLDER = 500`). `draft_state` остался состоянием
   заявки в ЕИС и показывается отдельным блоком «Заявка на регистрацию дела
   в ЕИС»: экспорт из Access не затирает путь к папке.
3. Новый модуль `app/core/case_folder.py`: `build_folder_name()` — имя «НД
   год-номер Фамилия И.О.» (год — число после `/`, номер — число между `-`
   и `/`, ФИО — фамилия и инициалы; запрещённые Windows символы заменяются,
   точка в конце снимается — Windows её не разрешает), `create_folder()` —
   `mkdir` в каталоге из настроек «Наследственные дела» → «Выбор папки»,
   `open_folder()` — `os.startfile` в проводнике компьютера портала.
4. Маршруты `POST /cases/{id}/folder` и `POST /cases/{id}/folder/open`:
   итог — `303` на `?tab=requests` с `folder_created=1`, `folder_opened=1`
   или `folder_error=<текст>` (PRG: F5 не создаёт папку повторно). Файловые
   операции идут через `run_in_threadpool`; нет настройки, нет прав, папку
   убрали, портал не на Windows — предупреждение в карточке, а не 500.
5. `case_service.set_case_folder()` — запись пути и COMMIT; в форме создания
   и правки поля нет, поэтому правка дела путь не стирает.
6. Стили: `.case-field--folder` (в одну линию, на узком экране — в столбик)
   и `.case-folder__hint`; `_macros.html` — `status_done`/`status_warn` для
   сообщений карточки.

### Проверки

- `pytest -q` — 104 зелёных (36 в `test_cases.py`, 49 в
  `test_inheritance_export.py`, 19 в `test_settings.py`); новые:
  `test_case_folder_name_built_from_case_number`,
  `test_html_requests_tab_folder_line`, `test_html_create_case_folder`,
  `test_html_create_case_folder_without_directory`,
  `test_html_open_case_folder`, `test_html_open_missing_case_folder`,
  `test_html_folder_open_unavailable_outside_windows`.
- `py_compile` изменённых модулей — OK; `alembic current` —
  `0006_case_folder (head)` (применена на рабочей базе).
- Живой сервер (порт 8016, затем остановлен): карточка 1701 — строка
  `case-field--folder`, кнопка «Создать», поле `readonly`, подсказка
  «Будет создана папка … в папке «E:\01-19 РОСРЕЕСТР»», блок ЕИС отдельно;
  на «Подробно» подписи нет; `?folder_error=…` показывает предупреждение.
  Создание проверено с временной настройкой и откатом: `POST /folder` → `303`
  на `folder_created=1`, папка «НД 2026-242 Федотов Е.А» появилась, путь
  записан в `case_folder`, кнопка стала «Открыть»; настройка и путь
  восстановлены. `scripts/check_pages.py` — 12 адресов 200.

### Изменённые файлы

- новый: `alembic/versions/0006_case_folder.py`, `app/core/case_folder.py`;
- `app/models/case.py`, `app/schemas/case.py`,
  `app/services/case_service.py`, `app/web/routes.py`;
- `app/templates/cases/detail.html`, `app/static/css/styles.css`;
- `tests/test_cases.py`;
- документация: `README.md`, `DB_ND.md`, `PROJECT_MAP.md`,
  `.cline/PROJECT_MAP.md`, `memory-bank/activeContext.md`,
  `memory-bank/progress.md`.

### Git

Изменения не закоммичены (`git status` — modified/new; в дереве также
незакоммиченные изменения прошлых задач).

---


**Режим:** работа.

### Что сделано

1. Карточка `GET /cases/{id}?tab=requests`: блок «Папка наследственного дела»
   с полем только для чтения. Показывается значение `notary_probate.cases.draft_state`
   — текст колонки `DraftState` базы нотариуса для этой строки реестра
   (состояние заявки на регистрацию дела в ЕИС). Ниже осталась прежняя
   заглушка «Запросы по делу пока не ведутся».
2. Миграция `0005_case_draft_state` — `draft_state varchar(200) NULL`;
   поле в модели `Case`, в схемах `CaseCreate`/`CaseUpdate`/`CaseRead`
   (`MAX_DRAFT_STATE = 200`); в форме создания и правки поля нет — значение
   ведёт база нотариуса.
3. Импорт: `reader._build_case` читает колонку `DraftState`; `ImportResult.updated`
   — повторный экспорт того же года обновляет папку у уже скопированных дел
   (совпали номер и ФИО), пустое значение записанное не затирает. На странице
   `/cases/export` — счётчик «Обновлена папка наследственного дела».
4. `case_repository.list_case_identities` заменён на `list_cases_by_numbers`:
   для обновления нужны сами объекты дел, а не пары «номер + ФИО».

### Проверки

- `pytest -q` — 97 зелёных (29 в `test_cases.py`, 49 в
  `test_inheritance_export.py`, 19 в `test_settings.py`); новые тесты:
  `test_html_requests_tab_shows_case_folder`, `test_reads_case_folder`,
  `test_export_saves_case_folder`, `test_export_updates_case_folder`.
- `py_compile` изменённых модулей — OK; `alembic current` —
  `0005_case_draft_state (head)`.
- Живая база: повторный экспорт за 2026 год —
  `ImportResult(added=0, skipped_copied=244, skipped_conflict=0, updated=220)`;
  `draft_state` заполнен у 220 дел из 244.

### Изменённые файлы

- новый: `alembic/versions/0005_case_draft_state.py`;
- `app/models/case.py`, `app/schemas/case.py`,
  `app/repositories/case_repository.py`, `app/services/case_service.py`,
  `app/modules/inheritance_export/reader.py`;
- `app/templates/cases/detail.html`, `app/templates/cases/export.html`;
- `tests/test_cases.py`, `tests/test_inheritance_export.py`;
- документация: `DB_ND.md`, `.cline/PROJECT_MAP.md`,
  `memory-bank/activeContext.md`, `memory-bank/progress.md`.

### Git

Изменения не закоммичены (`git status` — modified/new).

## 10.12.2026 — `DB_ND.md`: поля базы наследственных дел с описанием

**Режим:** работа (документация структуры данных).

### Что сделано

1. Новый `DB_ND.md` в корне — справочник по всем полям наследственных дел:
   - §1 — где живут данные (Access `.mdb` нотариуса и PostgreSQL портала);
   - §2 — все 27 полей таблицы `Inheritance` (тип, заполненность, смысл,
     куда переносится);
   - §3–§5 — вложенные XML-поля `Testator`, `AddTestatorInfo`, `CaseInfo`
     с разбором тегов и встречаемости;
   - §6 — дочерние таблицы `InheritanceDocs` (20 полей), `InheritanceHeirs`
     (8), `InheritanceEpa` (5);
   - §7–§8 — все 22 поля `notary_probate.cases` (тип, NULL, default, подпись
     в интерфейсе) и индексы/ограничения;
   - §9 — соответствие «поле Access → поле PostgreSQL» и правила импорта
     (год, `Deleted`, пустые даты, кодировка, Memo, повторный экспорт);
   - §10 — справочник кодов вида документа; §11 — где поля используются;
     §12 — что сознательно не переносится; §13 — как повторить проверку;
     §14 — ограничения.
2. Факты сняты с живых баз 10.12.2026: `Inheritance2024.mdb` (27 колонок,
   23 025 строк) и `notary_probate.cases` (22 поля, 244 строки, 536 кБ);
   сверено с `reader.py`, `case_service.py`, `case_repository.py`,
   `models/case.py`, `schemas/case.py` и миграциями `0002…0004`.
3. Реальные персональные данные в файл не попали: примеры значений
   синтетические (правило `.cline/CONVENTIONS.md`, §8).

### Проверки

- Скрипт-валидатор: 14 разделов, все 22 поля PG и 27 полей Access описаны,
  у всех Markdown-таблиц одинаковое число колонок, непарных ``` нет,
  реальных ФИО/адресов/номеров нет — «проблем не найдено».
- Однострочник `access_parser` из §13 выполнен: `27 columns, 23025 rows`.
- `information_schema`/`pg_indexes` — совпадают с §7–§8.

### Изменённые файлы

- `DB_ND.md` — новый документ (439 строк).
- `.cline/CHANGELOG_WORK.md`, `.cline/PROJECT_MAP.md`,
  `memory-bank/activeContext.md`, `memory-bank/progress.md` — упоминания.

### Git

- Изменения не коммитились: по правилам проекта коммит — отдельным шагом.

---



## 10.12.2026 — «Директорий по умолчанию» вместо блока «Данные для экспорта»

**Режим:** работа (пятое замечание: настройки «Наследственные дела»).

### Что сделано

1. `_inheritance_cases_panel.html`: секция «Данные для экспорта» (`type="file"`,
   `multipart/form-data`, «Удалить файл») удалена. Вместо неё панель
   «Директорий по умолчанию»: поле `#inheritance_default_directory` (`readonly`)
   и кнопка «Выбрать папку» (`POST …/directory/pick`), плюс «Очистить поле»
   (`formaction` → `POST …/directory/delete`). Статусы: `?directory_saved=1`,
   `?directory_deleted=1`, `?directory_cancelled=1`, `?directory_failed=1`.
2. Новый `app/core/folder_dialog.py`: стандартное окно Windows
   `System.Windows.Forms.FolderBrowserDialog` в дочернем `powershell.exe` —
   `-NoProfile -NonInteractive -STA -WindowStyle Hidden -EncodedCommand`
   (скрипт base64 от UTF-16LE), стартовая папка и заголовок окна через
   переменные окружения, результат base64 от UTF-8, `CREATE_NO_WINDOW`,
   таймаут 600 с, `FolderDialogError` с русским текстом.
3. `inheritance_export/service.py`: `default_directory` в `settings.json`
   (`get_default_directory`, `remember_default_directory`,
   `delete_default_directory`, поле в `InheritanceExportStatus`).
4. `settings/routes.py`: `_start_directory()` (сохранённая папка → папка файла
   базы), маршруты `…/directory/pick` (окно в `run_in_threadpool`, редирект 303)
   и `…/directory/delete`; флаги статуса в контексте страницы.
5. `styles.css`: `.field input[readonly]`; `base.html`: `styles.css?v=31`;
   `settings/index.html`: подсказка пункта меню.
6. Маршруты `/export` и `/export/delete` оставлены рабочими — кнопок нет,
   но подготовку копии по-прежнему проверяют тесты.

### Проверки

- `pytest -q` — **93 теста зелёные** (7 новых в `tests/test_settings.py`).
- `compileall -q app tests` — 0 ошибок; `import app.main` — OK; Jinja2 — 40 шаблонов.
- `scripts/check_pages.py` на 8010 — 12 адресов 200, включая
  `/settings/inheritance-cases`.
- Отдельный прогон того же скрипта PowerShell без `ShowDialog()` вернул путь
  с кириллицей, stderr пуст.

### Изменённые файлы

- `app/core/folder_dialog.py` — новый модуль окна выбора папки.
- `app/modules/inheritance_export/service.py` — настройка `default_directory`.
- `app/modules/settings/routes.py` — два маршрута и хелпер стартовой папки.
- `app/templates/_inheritance_cases_panel.html` — панель «Директорий по умолчанию».
- `app/templates/base.html`, `app/static/css/styles.css`,
  `app/templates/settings/index.html` — стили и версия статики.
- `tests/test_settings.py`, `PROJECT_MAP.md`, `README.md`,
  `.cline/ARCHITECTURE.md`, `.cline/PROJECT_MAP.md`, `memory-bank/*`.

### Git

- Изменения не коммитились: по правилам проекта коммит — отдельным шагом.

---

## 10.12.2026 — «№ дела» по ширине как «Серия и номер»

**Режим:** работа (четвёртое замечание: ширина поля номера дела).

### Что сделано

1. `.case-field--num > input`: **132px → 152px** — ровно как у «Серии и номера»
   (`--doc`). Номер дела бывает не короче номера документа
   («31/2026-П», «08/2025-К»).
2. `styles.css?v=29` → `?v=30`.

### Проверки

- `pytest -q` — **86 тестов зелёные** (exit code 0).
- Скобки CSS 359/359; uvicorn на 8010 отдаёт оба правила `width: 152px`
  (`--num` и `--doc`); страница входа ссылается на `?v=30`.

### Изменённые файлы

- `app/static/css/styles.css` — ширина поля «№ дела».
- `app/templates/base.html` — `styles.css?v=30`.

### Git

- Изменения не коммитились: по правилам проекта коммит — отдельным шагом.

---


## 10.12.2026 — карточка дела: «Состояние» в строке с реквизитами дела

**Режим:** работа (третье замечание: блок «Наследственное дело»).

### Что сделано

1. **«Состояние» перенесено четвёртым полем в строку** «№ дела — Дата
   открытия — Дата окончания производства» (`app/templates/cases/detail.html`).
   Бейджи короткие, отдельная строка на всю ширину под них была лишней.
2. Класс поля: `case-field case-field--12 case-field--status` →
   `case-field case-field--status` (на всю ширину больше не растягивается).
3. **CSS:** правило `.case-row > .case-field--status` — подпись в общей
   колонке `--case-label-w`, значение по содержимому (`max-content`), чтобы
   бейджи шли вплотную к подписи. В брейкпоинте ≤900px поле, как и остальные
   в строке, получает одну колонку.
4. `styles.css?v=28` → `?v=29`.

### Проверки

- `pytest -q` — **86 тестов зелёные** (exit code 0). В
  `test_html_detail_shows_end_date_and_transfer` добавлено: «Состояние» идёт
  после «Даты окончания производства», стоит в том же `.case-row`
  (между ними строку не закрывают), класса `case-field--12 case-field--status`
  в карточке больше нет.
- Jinja2: 40 шаблонов разбираются; `detail.html` — `<div>` 36/36, 3 блока
  `.case-row`; скобки CSS 359/359.
- uvicorn на 8010: в отданном `styles.css` есть правило
  `.case-row > .case-field--status`, страница ссылается на `?v=29`.

### Изменённые файлы

- `app/templates/cases/detail.html` — «Состояние» внутри `.case-row`.
- `app/static/css/styles.css` — правило для поля состояния в строке.
- `app/templates/base.html` — `styles.css?v=29`.
- `tests/test_cases.py` — проверки расположения «Состояния».

### Git

- Изменения не коммитились: по правилам проекта коммит — отдельным шагом.

---


## 10.12.2026 — карточка дела: короткие поля идут потоком, зазор 18px

**Режим:** работа (правки по второму замечанию: пустые промежутки в строках).

### Что сделано

1. **Причина замечания.** Короткие поля занимали `span 4` — треть строки
   сетки, — а поле ввода внутри было фиксированной ширины. Значение
   заканчивалось, и до следующей подписи оставалось пустое место.
2. **Новый контейнер `.case-row`** (флекс, `gap: 10px 18px`, `flex-wrap`):
   поля в строке получают ширину «подпись + значение» и идут подряд. Зазор
   18px — тот же, что у сетки группы (`.case-card__body`), то есть ровно
   как между полем «ФИО наследодателя» и подписью «Дата рождения».
3. **Такие строки переведены на `.case-row`** — в карточке и в форме:
   «Дата смерти — Запись акта о смерти № — от», «Серия и номер — Дата
   выдачи — Кем выдан», «№ дела — Дата открытия — Дата окончания
   производства». Классы `case-field--4` у этих полей убраны (внутри
   `.case-row` колонки сетки не нужны).
4. **«Запись акта о смерти №»: 148 → 222px** (+50%, в прежнюю ширину данные
   не помещались).
5. **«Кем выдан»: модификатор `--grow`** — `flex: 1 1 300px` тянется на
   остаток строки (на широком экране в разы длиннее прежней трети), при
   тесноте переносится на свою строку.
6. **Узкий экран (≤900px):** `.case-row` становится колонкой, поля — на всю
   ширину.
7. `styles.css?v=27` → `?v=28`.

### Проверки

- Jinja2: **40 шаблонов** разбираются без ошибок.
- Баланс разметки: `detail.html` 36/36 `<div>`, `form.html` 36/36, скобки CSS
  357/357; в каждом шаблоне по 3 блока `.case-row`.
- `pytest -q` — **86 тестов зелёные** (exit code 0).
- uvicorn на **8010**: отданный `styles.css` содержит `.case-row`,
  `--grow` и `width: 222px`; страница входа ссылается на `?v=28`.

### Изменённые файлы

- `app/static/css/styles.css` — `.case-row`, `--grow`, ширина акта 222px,
  правила для ≤900px.
- `app/templates/cases/detail.html` — три строки коротких полей в `.case-row`.
- `app/templates/cases/form.html` — то же в форме.
- `app/templates/base.html` — `styles.css?v=28`.

### Git

- Изменения не коммитились: по правилам проекта коммит — отдельным шагом.

---


## 10.12.2026 — карточка дела: одна вертикаль полей, перенос реквизитов, кегль

**Режим:** работа (правки по замечаниям пользователя к карточке).

### Что сделано

1. **Одна вертикаль в «Наследодателе».** Колонка подписи стала фиксированной
   (`--case-label-w: 168px`); раньше она была `max-content`, поэтому значения
   начинались с разного места. Теперь «ФИО наследодателя», «Место рождения»,
   «Адрес наследодателя», «Дата смерти» и «Наименование ЗАГС» стоят
   на одной вертикали слева. `minmax(0, …)` — чтобы на тесном экране подпись
   переносилась, а поле не вылезало за рамку.
2. **«Дата окончания производства» и «Состояние»** перенесены из «Примечания»
   в группу «Наследственное дело» — и в карточке, и в форме. В «Примечании»
   осталось только поле заметки.
3. **Короткие поля — по размеру данных** (модификаторы вместо `span` на пол-
   строки): даты `--date` (118px текст / 144px `input type="date"`), запись
   акта о смерти `--act` (148px), серия и номер `--doc` (152px), номер дела
   `--num` (132px). Справа от такого поля остаётся пустое место — так и
   задумано.
4. **Документ в одну строку:** «Серия и номер» + «Дата выдачи» + «Кем выдан»
   (4 + 4 + 4 колонки), «Тип документа» — строкой выше на всю ширину.
5. **Кегль значений 13.5 → 15px**, подписи чек-боксов 13 → 14px (кегль
   подписи полей — 12px, оставлен: значение должно читаться первым).
6. **Блок «Примечание»**: подпись у поля убрана (её дублировал заголовок
   группы), текстовое поле идёт на всю ширину — класс `--case-field--wide`,
   в форме доступность держит `aria-label`.
7. Добавлен промежуточный брейкпоинт 1180px: три коротких поля в строке
   на среднем экране теснятся — встают по два.
8. `styles.css?v=26` → `?v=27` (иначе браузер показал бы старые стили).

### Проверки

- Jinja2: **40 шаблонов** разбираются без ошибок.
- Баланс разметки: `detail.html` 33/33 `<div>`, `form.html` 33/33, скобки CSS
  352/352.
- `pytest -q` — **86 тестов зелёные** (exit code 0); в
  `test_html_detail_shows_end_date_and_transfer` добавлена проверка порядка
  групп: «Дата окончания производства» и «Состояние» — до «Примечания».
- uvicorn на **8010**: `/auth/login` → 200, в отданном `styles.css` есть
  `--case-label-w`, все модификаторы и `font-size: 15px`.

### Изменённые файлы

- `app/templates/cases/detail.html` — раскладка групп и перенос реквизитов.
- `app/templates/cases/form.html` — то же в форме создания/правки.
- `app/static/css/styles.css` — фиксированная колонка подписи, модификаторы
  ширины, кегль 15px, брейкпоинт 1180px.
- `app/templates/base.html` — `styles.css?v=27`.
- `tests/test_cases.py` — проверка порядка групп в карточке.

### Git

- Изменения не коммитились: по правилам проекта коммит — отдельным шагом.


## 10.12.2026 — карточка наследственного дела по макету `карточка_нд.jpg`

**Режим:** работа (после подтверждения пользователя «Ок» и ответов на 5 вопросов).

### Что сделано

1. **Карточка дела `/cases/{id}`** — перерисована по макету: заголовок
   «Дело № … ФИО наследодателя», вкладки «Подробно» / «Запросы», реквизиты
   четырьмя группами в рамках: «Наследодатель», «Сведения о документе,
   удостоверяющем личность», «Наследственное дело», «Примечание».
   Значения — `disabled` поля: карточка только для чтения, правка идёт через
   форму (решение пользователя — режим правки не трогаем).
2. **Вкладка «Запросы»** — пока пустая заглушка. Состояние вкладки живёт в
   адресе (`?tab=requests`), скрипты не нужны; неизвестное значение `tab`
   показывает «Подробно», чтобы опечатка в ссылке не давала пустую карточку.
3. **Удаление дела** — своё окно `<dialog class="modal modal--confirm">` +
   `data-confirm` и новый `app/static/js/cases.js` вместо
   `onsubmit="return confirm(...)"` (правило проекта: без браузерного
   `window.confirm`). Без JS форма удаляется как обычная.
4. **Форма создания/правки (`form.html`)** — те же группы и подписи, что в
   карточке. Дата окончания производства и статусы («Дело открыто», «Дело
   передано») переехали в блок «Примечание» (ответ пользователя №2).
   Код подразделения не добавлялся — поля в БД нет (ответ №1).
5. **Подписи в сообщениях проверки** — `FIELD_LABELS` в `routes.py` приведены
   к новым подписям: «Дата открытия», «Запись акта о смерти №», «Наименование
   ЗАГС», «Адрес наследодателя», «Тип документа», «Серия и номер».
6. **`base.html`** — появился `block title` (карточка задаёт свой заголовок
   вкладки), версия стилей поднята до `?v=26`.

### Проверки

- `python -m compileall -q app` — без ошибок.
- Jinja2: разобраны все 40 шаблонов проекта — без ошибок.
- `node --check app/static/js/cases.js` — синтаксис ES5 в порядке.
- `pytest -q` — **86 тестов зелёные** (обновлены 3 теста на новые подписи,
  добавлен `test_html_detail_tabs`).
- uvicorn на порту **8010**: `/cases/` → 303 (нужен вход), `static/css/styles.css`
  (85 728 байт) и `static/js/cases.js` → 200 — приложение поднимается,
  статика отдаётся.
- Порт 8000 не использовался (правило проекта).

### Изменённые файлы

- `app/templates/cases/detail.html` — переписан под макет.
- `app/templates/cases/form.html` — группы и подписи как в карточке.
- `app/templates/base.html` — `block title`, `styles.css?v=26`.
- `app/web/routes.py` — параметр `tab` в `cases_detail`, обновлён `FIELD_LABELS`.
- `app/static/css/styles.css` — секция «Карточка наследственного дела»
  (`.panel--case`, `.case-tabs`, `.case-card`, `.case-field`).
- `app/static/js/cases.js` — новый файл: подтверждение удаления.
- `tests/test_cases.py` — новые подписи в проверках, тест вкладок.

### Git

- Изменения не коммитились: по правилам проекта коммит делается отдельным шагом.


## 10.12.2026 — Этап 1-3: инвентаризация и память проекта

**Режим:** план (read-only), затем создание только `.cline/*`.

### Что сделано

1. **Инвентаризация кода** (без изменений файлов): прочитаны
   `app/main.py`, `app/core/*`, `app/db/base.py`, `app/models/case.py`,
   `app/schemas/case.py`, `app/web/routes.py`, `app/api/v1/cases.py`,
   `app/services/case_service.py` (через отчёты), модули `auth`, `tasks`,
   `settings`, `templates_db`, `backup`, `inheritance_export`,
   `google_calendar`, `alembic/versions/0001…0004`, `tests/conftest.py`,
   `clinerules/*`, `memory-bank/*`, `README.md`, `PROJECT_MAP.md`.
2. **Собраны факты:** стек (FastAPI 0.115.6 / Uvicorn 0.32.1 /
   SQLAlchemy 2.0.36 / asyncpg / PostgreSQL only / Alembic head `0004`),
   93 обработчика в роутерах + 2 в `app/main.py` = 95 маршрутов,
   40 Jinja-шаблонов, 17 JS-файлов, 4 файла тестов = 85 тестов.
3. **Зафиксированы 10 решений пользователя** (см. `REQUIREMENTS.md` §5).
4. **Созданы файлы памяти** `.cline/`: `PROJECT_MAP.md`, `ARCHITECTURE.md`,
   `REQUIREMENTS.md`, `CONVENTIONS.md`, `RISKS.md`, `CHANGELOG_WORK.md`.

### Выполненные проверки (read-only)

| Команда | Результат |
| --- | --- |
| `git status --short --branch` | `## main...origin/main`; изменённых tracked-файлов нет; untracked: `REPORT.md`, `вид_до.jpg`, `вид_после.jpg`, `.cline/` |
| `git log` | HEAD `2c87c1f` |
| `python -V` (venv) | Python 3.12.10 |
| `node -v` | v24.21.0 |
| `pytest --collect-only -q` | 85 тестов (cases 27, inheritance_export 46, settings 12) |
| `pip list` | совпадает с `requirements.txt` |
| подсчёт обработчиков `@router.*` | 93 (web 9, settings 26, tasks 16, templates_db 14, calculators 11, backup 6, auth 6, api 5) |
| `Get-ChildItem templates` | 40 шаблонов |
| Jinja2-разбор всех шаблонов | `40 templates OK` |

Изменений в коде, БД, стилях, зависимостях — **нет**. Миграции не трогались.

### Уточнения, найденные при инвентаризации

- Реестр `/cases/` уже имеет фильтры, сортировку по ФИО/номеру и пагинацию
  по 20 (`PAGE_SIZE`); свободный поиск `search` есть только в JSON-API.
- `PROJECT_MAP.md` в корне упоминает `_ensure_indexes()`, которого в текущем
  коде нет (осталось от SQLite-периода) — в `.cline/*` не переносил.
- Докстринги `settings/models.py:28-29` и `tasks/models.py:112-113` устарели
  (пишут, что миграции не ведутся) — занесено в `RISKS.md` (Р-9).

### Следующий шаг

Согласовать план улучшений реестра `/cases/` (`REQUIREMENTS.md` §3.2-3.3:
У-1 поиск, У-2 сортировки, У-3 размер страницы, У-4 массовые операции) и
перейти в рабочий режим.

---

## Шаблон записи

```markdown
## ДД.ММ.ГГГГ — <короткое название задачи>

**Режим:** работа.
**Сделано:** <файлы и суть>.
**Проверки:** `pytest -q` — N зелёных; `compileall` — 0; Jinja — OK;
`node --check` — OK; `check_pages.py --url http://127.0.0.1:8010` — все 200.
**Не трогалось:** миграции, `app/static/css/styles.css`, зависимости.
**Git:** HEAD <хеш>, изменено N файлов.
```
