# CHANGELOG_WORK — журнал работ по порталу

Формат: `## дата — задача`, ниже — что сделано (с файлами) и проверки. Новые
записи сверху. Последний коммит — `e2568c0` (13.12.2026, ветка `main`) —
закоммичены и отправлены на GitHub все накопленные правки, включая журнал.
Подробности за октябрь–ноябрь — в архиве (ссылки
в конце файла), декабрьская хроника — в `memory-bank/archive/progress-2026-12.md`.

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
