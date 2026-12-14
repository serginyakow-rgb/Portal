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

Страница `/templates-db/` (`templates_db/index.html`): в панели поиска —
поля «Поиск в заголовке и в содержании» и «Поиск по тегам», кнопки «Найти»,
«Сбросить фильтр» (ведёт на `/templates-db/`, очищая условия; пояснение
осталось в подсказке `title`), «Добавить» и значок нового раздела. Строка
задана сеткой `.calc__form .cards` в `styles.css`: поле поиска не шире
400px, поле тегов — 300px, третья колонка занимает остаток строки (`1fr`),
а ряд кнопок прижат к правому краю страницы
(`.calc__form .cards > .field:last-child > .calc__row` с
`justify-content: flex-end`); при нехватке места первым сжимается поле
поиска (`minmax(0, 400px)`), поэтому подпись, оба поля и кнопки остаются
в одной строке. На окнах уже 1240px ряд кнопок переносится под поля
целиком (медиазапрос в `styles.css`) и тоже выровнен вправо, чтобы
подпись поиска не рвалась по буквам.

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
Кнопка «Назад к базе» в `block_view.html` помечена `data-back`: `app.js`
возвращает по истории браузера, а `href="/templates-db/"` остаётся запасным
адресом (без скрипта, в новой вкладке, при прямом входе и после
POST-редиректа на ту же страницу).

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

## 6. Связка «шаблон → JavaScript»

`base.html` подключает `app.js` на всех страницах. Остальные скрипты
подключаются в `{% block scripts %}` конкретной страницы.

| Шаблон | Скрипты |
| --- | --- |
| `base.html` | `app.js` (общая логика: `data-autosubmit`, `data-back`) |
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
| `app.js` | общая логика портала: автоотправка форм по `data-autosubmit` (текстовые поля — через 500 мс после последнего ввода, списки и чекбоксы — сразу) и возврат по истории браузера для кнопок «Назад» с `data-back` (`href` остаётся запасным адресом; без истории, referrer или при том же пути в referrer после POST-редиректа работает обычный переход по `href`) |

Версия статики задаётся параметром `?v=`: `base.html` подключает
`css/styles.css?v=25`, `js/app.js?v=1`, доска `tasks/index.html` — `js/sync.js?v=2` и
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

