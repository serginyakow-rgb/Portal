### 4.6. `app/modules/backup` — резервное копирование

| Файл | Назначение |
| --- | --- |
| `registry.py` | контракт раздела `BackupSection`, реестр `SECTIONS`, `register()`, `ordered_sections()`, `sections_by_key()`, ошибка `BackupValidationError`, флаги выгрузки `export_options()`/`options()`, накопитель предупреждений `collect_warnings()`/`warn()` |
| `sections.py` | семь разделов портала (`users`, `inheritance`, `card_templates`, `templates_db`, `tasks`, `contacts`, `google_calendar`) и `register_sections()` |
| `schemas.py` | `BackupEnvelope` (оболочка файла), `BackupFile` (файл в папке), `RestoreReport` (отчёт), константы формата, имя файла и предел загрузки 20 МБ |
| `service.py` | `build_backup`, `dumps`, `load`, `restore_backup`, `save_to_disk`, `list_backups`, `read_backup_file` |
| `routes.py` | `APIRouter(tags=["backup"])`: страница раздела, создание копии, список файлов, скачивание, восстановление |
| `models.py` | таблиц нет — файл с docstring для единообразия структуры модуля |
| `__init__.py` | регистрирует разделы при импорте: единственная «точка подключения» в `main.py` |

Контракт раздела — `registry.BackupSection`:

| Поле | Смысл |
| --- | --- |
| `key` | ключ раздела в файле копии и в отчёте (`users`, `tasks`, ...) |
| `title` | подпись раздела для сообщений нотариусу |
| `order` | место в порядке зависимостей: вставка по возрастанию, очистка по убыванию |
| `export(db)` | выгрузка plain-данных (даты — ISO-строки), пригодных для `json.dumps` без своих кодировщиков |
| `import_(db, data)` | восстановление через ORM с сохранением `id`; при несоответствии формы — `BackupValidationError` с русским текстом |
| `clear(db)` | удаление своих строк перед вставкой; `None` — таблиц у раздела нет |
| `after_commit` | раздел пишет файлы: `import_` вызывается после commit БД, а сбой попадает в предупреждения |

Порядок разделов (`order`): `users` 10 → `inheritance` 20 → `card_templates` 25 →
`templates_db` 30 → `tasks` 40 → `contacts` 45 → `google_calendar` 50 (файлы,
после commit). Раздел, чьи строки ссылаются на `users.id`, обязан идти после
`users`; очистка таблиц идёт в обратном порядке — от «детей» к «родителям».
У `contacts` и `card_templates` внешних ключей нет, поэтому 45 и 25 — просто
места: контакты между «Задачами» и файлами Google, шаблоны карточек сразу
за региональными тарифами.

Формат файла — один JSON: `format` = `notary-portal-backup`, `format_version`
= 1, `created_at` (UTC без пояса), `app_commit`, `counts` и `sections`. Имя
файла — `portal-backup-YYYYMMDD-HHMMSS.json` (время сервера; при совпадении
секунды добавляется `-2`, `-3`…). Папка — `BACKUP_DIR` из настроек
(`backups/`), создаётся в `lifespan` (`app/main.py`).

Полная копия портала (БД через `pg_dump`, `.env`, `mail.env`, `config/`)
правилами модуля не делается и в проект не входит: 22.12.2026 её собрали
вручную в папке `Rezerv/`, и пользователь перенёс папку из каталога
проекта — в каталоге проекта её нет, имя `Rezerv/` осталось в `.gitignore`.

Секреты в копии:

- `hashed_password` и `password_plain` попадают в файл только с флагом
  «Включить открытые пароли». Без него восстановление сохраняет прежние
  пароли существующих сотрудников, а новых импортирует неактивными и пишет
  предупреждение в отчёт: пароль им выдаёт нотариус.
- Ключ и токен Google — только с флагом «Включить ключ и токен Google
  Календаря» (`google_calendar.export_state()` / `import_state()`). Файлы,
  которых в копии нет, не удаляются: старая копия не рвёт настроенную связь.

Что важно при правках:

- ядро (`service.py`) не знает конкретных таблиц: всё про данные — в разделах;
- восстановление всегда «заменить всё» и всегда одной транзакцией: ошибка
  раздела откатывает БД, файл пользователя на диск не пишется;
- перед восстановлением портал собирает автобэкап текущего состояния
  (с паролями и секретами Google), поэтому даже отклонённый файл оставляет
  свежую копию;
- имя файла проверяется (`portal-backup-*.json`, без `../` и абсолютных
  путей), предел загрузки — 20 МБ, в журнал попадают только имена и счётчики.

### 5.7. Резервное копирование (`app/modules/backup/routes.py`)

`APIRouter(tags=["backup"])`, подключается в `main.py` без префикса: пути
прописаны целиком. Доступ — только `admin`.

| Метод | Путь | Обработчик | Шаблон / результат |
| --- | --- | --- | --- |
| GET | `/settings/backup` | `settings_backup_page` | `settings/index.html` + `_backup_panel.html`; флаги `?created=`, `?restored=`, `?saved=`, `?warn=`, `?opened=`, `?open_failed=`, `?error=` |
| GET | `/settings/backup/files` | `settings_backup_files` | `JSONResponse`: `files[]` с `name`, `size`, `size_label`, `created` |
| GET | `/settings/backup/download/{name}` | `settings_backup_download` | файл копии как вложение (`Content-Disposition: attachment`); плохое имя — `400` |
| POST | `/settings/backup/create` | `settings_backup_create` | `build_backup` + `save_to_disk`, `303` на `?created=<имя>`; чекбоксы `include_plain_passwords`, `include_google_credentials` |
| POST | `/settings/backup/open-folder` | `settings_backup_open_folder` | открывает `BACKUP_DIR` в проводнике компьютера портала (`os.startfile`), `303` на `?opened=1`; не Windows или сбой — `303` на `?open_failed=1` |
| POST | `/settings/backup/restore` | `settings_backup_restore` | поле `file` (multipart) или `name` (файл из папки), режим `mode=replace`: автобэкап → проверка → замена, `303` на `?restored=<имя>&saved=<автобэкап>` (+`&warn=<n>`); ошибка — `400` с текстом, БД не меняется |

### 8.8. Резервная копия: создание и восстановление

```text
Настройки → Резервное копирование (admin, /settings/backup)
  → «Создать и сохранить» (POST /settings/backup/create, флаги паролей и Google)
    → build_backup: registry.ordered_sections() → section.export(db) по порядку
    → counts и sections → dumps() → backups/portal-backup-YYYYMMDD-HHMMSS.json
    → 303 ?created=<имя>: файл в таблице, «Скачать» отдаёт его как вложение

  → «Восстановить» (POST /settings/backup/restore: file или name, mode=replace)
    1. read_backup_file(name) или чтение загрузки в память (предел 20 МБ)
    2. build_backup со всеми секретами → save_to_disk: автобэкап текущего состояния
    3. load(): format, format_version <= 1, известные разделы
    4. restore_backup(): clear по убыванию order → import_ по возрастанию order
       → один commit; ошибка любого раздела → rollback, база прежняя
    5. google_calendar (after_commit): файлы ключа и токена — после commit,
       сбой только в warnings
    → 303 ?restored=<имя>&saved=<автобэкап> (+&warn=<n>): в сообщении просьба
      войти заново, если учётная запись была изменена

  → «Открыть папку» (POST /settings/backup/open-folder, кнопка formaction)
    → _open_folder: mkdir BACKUP_DIR → os.startfile: проводник на машине портала
    → 303 ?opened=1 (сообщение) или ?open_failed=1 (предупреждение: открыть вручную)
    → ничего не меняет: страница рисуется заново, копии не создаются

  → JS backup.js показывает своё окно подтверждения для форм с data-confirm
```

