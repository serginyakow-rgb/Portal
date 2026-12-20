### 4.4. `app/modules/settings` — справочники и разделы настроек

| Файл | Назначение |
| --- | --- |
| `models.py` | `InheritanceTariff` (таблица `inheritance_tariffs`: `asset_type`, `rate`); `CardTemplate` (таблица `card_templates`: `title`, `checks` JSON) |
| `schemas.py` | `InheritanceTariffInput`: вид имущества до 200 символов, тариф — целое больше нуля; `CardTemplateInput`: название до 200 символов и до 10 пунктов проверки (`MAX_TEMPLATE_CHECKS`); `MailAccountInput`: ящик Росреестра — сервер, порт 1–65535, логин, пароль, папка (`inbox`/`custom`, без кавычки в имени), адрес отправителя (`sender_filter`); `MailProcessingInput`: общие настройки обработки ответов — автопривязка, копия в папку дела (вторая без первой снимается), переименование файлов в архиве, автопроверка почты и поле «минут» (1–1440, пустое — «не менять») |
| `service.py` | список, чтение, создание, правка и удаление строк справочника; `list_card_templates()`, `get_card_template()`, `create_card_template()`, `update_card_template()`, `delete_card_template()` — шаблоны карточек раздела «Задачи» |
| `routes.py` | `APIRouter(tags=["settings"])`: пользователи, тариф, наследственные дела (путь к базе, папка по умолчанию), шаблоны карточек, Google Календарь, почта Росреестра (`/settings/rosreestr-mail`, общие настройки обработки — `POST /settings/rosreestr-mail/processing`) |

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
  «Полный путь к файлу базы АРМ Экспресс (файл Inheritance2024.mdb)», кнопки
  «Выбрать файл» (основная, `btn--primary`; окно Windows на компьютере
  портала, `app/core/folder_dialog.py`, §4.8, — полный путь из браузера не
  приходит) и «Проверить и сохранить» (вторичная, `btn--ghost`; `formaction`
  у выбора файла — как «Очистить поле» у папки). Оформление кнопок совпадает
  с блоком «Директорий по умолчанию»: основная кнопка — у окна выбора,
  вторичная — у действия с полем. Рядом — резервная копия файла
  (`config/inheritance_cases/cases.mdb`).
  Путь проверяет и хранит модуль `inheritance_export` (§4.7): расширение,
  размер, сигнатура и чтение таблицы `Inheritance`. Кнопок «Обновить копию из
  файла» и «Забыть файл» в разделе нет (маршруты `/source/copy` и
  `/source/delete` сохранены); предупреждение об отставшей копии убрано.
  Из этого файла реестр дел переносит дела за выбранный год — см. §5.8;
- третья панель раздела — **«Директорий по умолчанию»**: поле «Выбор папки»
  только для чтения (`id="inheritance_default_directory"`) и кнопка
  «Выбрать папку», которая открывает стандартное окно Windows на компьютере
  портала (`app/core/folder_dialog.py`, §4.8) и записывает в поле полный путь
  выбранной папки. Рядом — «Очистить поле» (кнопка `formaction`), она убирает
  настройку. Окно открывается в сохранённой папке, а пока её нет — в папке
  файла базы. Загрузка файла через браузер (`type="file"`, `multipart/form-data`)
  из раздела убрана: копия обновляется только из файла по пути;
- раздел «Связь с Google Календарём» (`/settings/google-calendar`): поле
  «Файл client_secret_*.json» (`id="google_credentials_path"`,
  `name="credentials_path"`) хранит полный путь к ключу OAuth-клиента на
  компьютере портала; кнопка «Выбрать файл» (основная, `btn--primary`,
  `formaction` на `/settings/google-calendar/credentials/pick`) открывает
  стандартное окно Windows (`pick_file`, фильтр `*.json`) и сразу проверяет и
  сохраняет ключ, «Загрузить ключ» (вторичная, `btn--ghost`) сохраняет ключ по
  пути из поля — как «Выбрать файл» / «Проверить и сохранить» в
  «Наследственных делах». Загрузки файла через браузер (`type="file"`,
  `multipart/form-data`) в разделе больше нет. Окно открывается в папке файла
  из поля, иначе — в «Загрузках» пользователя. Отмена в окне — `?cancelled=1`,
  сбой окна — `?failed=1`, ошибка файла (пустое поле, папка, файла нет, не
  JSON) — `400` с текстом;
- раздел «Резервное копирование» живёт в отдельном модуле — см. §4.6;

### 4.8. `app/core/folder_dialog.py` — стандартное окно Windows «Выберите папку»

| Имя | Назначение |
| --- | --- |
| `pick_folder(*, description, start_dir)` | открывает окно; возвращает полный путь, `None` — окно закрыли, `FolderDialogError` — окно не открылось |
| `pick_file(*, description, start_dir, file_filter)` | то же окно выбора файла (`OpenFileDialog`); фильтр по умолчанию «Все файлы (*.*)\|*.*» |
| `_run_script(script, env, *, subject)` | общий запуск скрипта в PowerShell и чтение пути; `subject` — слова для текста ошибки |
| `decode_result(raw)` | читает путь из ответа дочернего процесса (base64 UTF-8), пустой ответ — `None` |
| `FolderDialogError` | исключение с русским текстом причины для строки статуса |
| `TIMEOUT_SECONDS` | 600 — сколько ждём закрытия окна, дольше — ошибка |
| `DESCRIPTION_ENV`, `START_ENV`, `FILE_FILTER_ENV` | переменные окружения дочернего процесса: описание окна, стартовая папка, фильтр файлов |
| `CREATE_NO_WINDOW` | `0x08000000`: консоль PowerShell не мелькает поверх портала |

Почему так: браузер не отдаёт полный путь выбранной папки (File System Access
API возвращает только дескриптор, поле `type="file"` — имя файла). Портал
запускается на компьютере нотариуса, поэтому окно рисует серверная часть:
`powershell.exe -NoProfile -NonInteractive -STA -EncodedCommand <base64 UTF-16LE>`.
Оба окна — современный проводниковый диалог Windows: выбор файла —
`System.Windows.Forms.OpenFileDialog`, выбор папки — тот же COM-интерфейс
`IFileOpenDialog` с режимом `FOS_PICKFOLDERS` (класс C# собирается `Add-Type`
при каждом открытии окна). `FolderBrowserDialog` не используется: в .NET
Framework он рисует старое дерево каталогов, и окна двух кнопок выглядели
по-разному. Оба окна открываются с владельцем — окном переднего плана
(`GetForegroundWindow()`, как правило браузером): папка —
`IFileOpenDialog.Show(hwndOwner)`, файл — `OpenFileDialog.ShowDialog(owner)`
(`owner` — `System.Windows.Forms.NativeWindow` с этим hwnd, `AssignHandle` /
`ReleaseHandle`). Без владельца фоновый процесс сервера Windows показывает
диалог под активным окном браузера, и его не видно (так и было у кнопки
«Выбрать файл» до 20.12.2026).
Скрипт приходит в base64 — кириллица в описании окна не зависит от кодовой
страницы консоли, — а путь уходит обратно base64 от UTF-8, поэтому читается
одинаково при любой кодировке. Вызов идёт через `run_in_threadpool`, цикл
uvicorn не блокируется; новых зависимостей нет — PowerShell и .NET Framework
есть в Windows.
Ограничение: на не-Windows (или если PowerShell недоступен) окно не
откроется — маршрут вернёт редирект с флагом `?directory_failed=1`,
а раздел покажет предупреждение; при запуске портала службой без рабочего
стола Windows окно тоже не покажется.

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
| GET | `/settings/inheritance-cases` | admin | `settings_inheritance_cases_page` | `settings/index.html` + `_inheritance_cases_panel.html`; флаги `?uploaded=`, `?deleted=`, `?source_saved=`, `?source_deleted=`, `?source_cancelled=`, `?source_failed=`, `?directory_saved=`, `?directory_deleted=`, `?directory_cancelled=`, `?directory_failed=` |
| POST | `/settings/inheritance-cases/source` | admin | `settings_inheritance_cases_source` | проверка пути к базе Access (формат, сигнатура, таблица `Inheritance`), `303` на `?source_saved=1` или `400` с текстом ошибки; общая проверка — `_save_cases_source` |
| POST | `/settings/inheritance-cases/source/pick` | admin | `settings_inheritance_cases_pick_source` | окно Windows «Выбрать файл» (`pick_file`, фильтр `База Access (*.mdb)`), затем та же проверка `_save_cases_source`; `303` на `?source_saved=1`, при отмене — `?source_cancelled=1`, при сбое окна — `?source_failed=1` |
| POST | `/settings/inheritance-cases/source/copy` | admin | `settings_inheritance_cases_copy_source` | копирование базы по сохранённому пути без браузера, `303` на `?uploaded=1` или `400` (кнопки в разделе нет, маршрут сохранён) |
| POST | `/settings/inheritance-cases/source/delete` | admin | `settings_inheritance_cases_forget_source` | путь убирается, копия остаётся, `303` на `?source_deleted=1` (кнопки в разделе нет, маршрут сохранён) |
| POST | `/settings/inheritance-cases/export` | admin | `settings_inheritance_cases_upload` | приём резервной копии `.mdb` (multipart), `303` на `?uploaded=1` или `400` с текстом ошибки (маршрут сохранён, кнопки в разделе нет) |
| POST | `/settings/inheritance-cases/export/delete` | admin | `settings_inheritance_cases_delete` | удаление резервной копии и сведений о ней, `303` на `?deleted=1` (маршрут сохранён, кнопки в разделе нет) |
| POST | `/settings/inheritance-cases/directory/pick` | admin | `settings_inheritance_cases_pick_directory` | окно Windows «Выберите папку» (`core/folder_dialog.py`), полный путь в `settings.json`, `303` на `?directory_saved=1`, при отмене — `?directory_cancelled=1`, при сбое окна — `?directory_failed=1`, при ошибке записи — `400` с текстом |
| POST | `/settings/inheritance-cases/directory/delete` | admin | `settings_inheritance_cases_clear_directory` | «Очистить поле»: папка по умолчанию убирается, путь к базе и копия остаются, `303` на `?directory_deleted=1` |
| GET | `/settings/card-templates` | admin | `settings_card_templates_page` | `settings/index.html` + `_card_templates_panel.html`; список из `card_templates`, `?edit=<id>` — окно «Редактирование шаблона» открыто и заполнено (устаревший `id` — `404` и сообщение), `?created=1`/`?updated=1`/`?deleted=1` — баннеры |
| POST | `/settings/card-templates` | admin | `settings_card_templates_create` | сохранение шаблона из окна «Добавить шаблон», `303` на `?created=1`; ошибка проверки — `400` с открытым окном и введёнными значениями |
| POST | `/settings/card-templates/{template_id}/update` | admin | `settings_card_templates_update` | сохранение правки из окна «Редактирование шаблона», `303` на `?updated=1`; ошибка проверки — `400` с открытым окном и введёнными значениями |
| POST | `/settings/card-templates/{template_id}/delete` | admin | `settings_card_templates_delete` | удаление шаблона (подтверждение спрашивает `#template-confirm`), `303` на `?deleted=1` |
| GET | `/settings/google-calendar` | admin | `settings_google_calendar_page` | `_google_calendar_panel.html`; флаги `?uploaded=`, `?deleted=`, `?disconnected=`, `?cancelled=`, `?failed=` |
| POST | `/settings/google-calendar/credentials` | admin | `settings_google_calendar_upload_credentials` | сохранение ключа по пути из поля `credentials_path` (файл читается на компьютере портала), `303` на `?uploaded=1` или `400` с текстом ошибки; общая проверка — `_save_google_credentials` |
| POST | `/settings/google-calendar/credentials/pick` | admin | `settings_google_calendar_pick_credentials` | окно Windows «Файл ключа OAuth-клиента» (`pick_file`, фильтр `*.json`), затем та же проверка `_save_google_credentials`; `303` на `?uploaded=1`, при отмене — `?cancelled=1`, при сбое окна — `?failed=1` |
| POST | `/settings/google-calendar/credentials/delete` | admin | `settings_google_calendar_delete_credentials` | удаление ключа вместе с токеном, `303` на `?deleted=1` |
| POST | `/settings/google-calendar/connect` | admin | `settings_google_calendar_connect` | вход в Google на loopback-адресе; с другого хоста — `400` с подсказкой |
| GET | `/settings/google-calendar/connect/status` | admin | `settings_google_calendar_connect_status` | `JSONResponse` — состояние фонового входа |
| POST | `/settings/google-calendar/disconnect` | admin | `settings_google_calendar_disconnect` | забыть токен, ключ остаётся, `303` на `?disconnected=1` |
| POST | `/settings/google-calendar/test-event` | admin | `settings_google_calendar_test_event` | создание тестового события; при ошибке `400` с текстом |

Раздел «Резервное копирование» в этом роутере не объявлен: у него свой роутер в
`app/modules/backup/routes.py`, адреса `/settings/backup*` — см. §5.7.

