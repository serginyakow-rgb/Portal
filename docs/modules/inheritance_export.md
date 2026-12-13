### 4.7. `app/modules/inheritance_export` — данные для импорта дел из базы Access

| Файл | Назначение |
| --- | --- |
| `service.py` | путь к файлу базы Access на компьютере портала, его проверка и хранение; папка по умолчанию; резервная копия файла; выбор источника для импорта |
| `reader.py` | чтение таблицы `Inheritance` и отбор дел выбранного года; проверка файла для настроек (`probe_cases`) |
| `mdb_memo.py` | дочитывание Memo-полей, которые теряет `access-parser` (см. §5.8) |
| `__init__.py` | модуль используется как `from app.modules.inheritance_export import service` |

Ключевые константы `service.py`:

| Константа | Значение | Смысл |
| --- | --- | --- |
| `EXPORT_DIR` | `config/inheritance_cases` | каталог настроек и копии (в `.gitignore`) |
| `EXPORT_FILE_NAME` | `cases.mdb` | фиксированное имя копии: разбор не зависит от имени файла нотариуса |
| `META_FILE_NAME` | `cases.json` | сведения о копии: имя файла, дата, размер и время источника |
| `SETTINGS_FILE_NAME` | `settings.json` | путь к файлу базы на компьютере портала и сведения о его проверке |
| `DEFAULT_DIRECTORY_KEY` | `default_directory` | ключ `settings.json`: полный путь к папке по умолчанию |
| `MAX_EXPORT_SIZE` | 64 МБ | предел размера файла базы |
| `EXPORT_SUFFIX` | `.mdb` | допустимое расширение (база Access 97–2003) |
| `ACCESS_SIGNATURE` | `Standard Jet DB` | сигнатура базы Access после четырёх служебных байт |

Ключевые константы `reader.py`:

| Константа | Значение | Смысл |
| --- | --- | --- |
| `CASES_TABLE` | `Inheritance` | таблица наследственных дел в базе Access |
| `REQUIRED_COLUMNS` | `Fio`, `CaseNumber`, `CaseDate`, `CaseCloseDate`, `Deleted` | без них таблицу не разобрать |
| `COLUMN_TESTATOR` | `Testator` | XML с реквизитами наследодателя |
| `COLUMN_ADD_TESTATOR_INFO` | `AddTestatorInfo` | XML с документом наследодателя (вид, номер, кем и когда выдан) |
| `DOCUMENT_TYPES` | код → название | справочник видов документов, удостоверяющих личность (коды ФНС: `21` — паспорт РФ, `22` — загранпаспорт и т. д.) |
| `UNKNOWN_DOCUMENT_TEMPLATE` | `Документ, код {code}` | незнакомый код вида документа не теряется: так он попадает в карточку |
| `MAX_ERRORS` | 20 | сколько пояснений к пропущенным строкам показывает отчёт |
| `EMPTY_DATE_YEAR` | 1900 | пустая дата Access (`1899-12-30`) — «дата не задана» |

Публичные функции: `get_status()` → `InheritanceExportStatus` (`uploaded`,
`file_name`, `size_text`, `uploaded_at` — копия; `source_path`,
`source_available`, `source_size_text`, `source_modified_at`, `source_rows`,
`source_in_use`, `source_error`, `copy_stale` — файл по пути;
`default_directory` — папка по умолчанию),
`get_source_path()`, `validate_source_path(raw) -> (путь, ошибка)`,
`remember_source_path(path, rows=None)`, `delete_source_path()`,
`get_default_directory()`, `remember_default_directory(path)` (ошибка или
`None`), `delete_default_directory()`,
`resolve_source()` → `SourceFile` (`path`, `file_name`, `size_text`,
`modified_at`, `from_path`) или `None`, `copy_from_source()` (ошибка или `None`),
`save_export(raw, file_name)` (текст ошибки или `None`), `delete_export()`,
`probe_cases(path)` → число строк таблицы `Inheritance`, `read_cases(path, year)`
→ `ReadResult` (`year`, `cases`, `total_rows`, `year_rows`, `deleted_rows`,
`invalid_rows`, `errors`), `build_cases(table, year)` (то же на обычном словаре —
для тестов). Ошибка чтения — `MdbReadError` с русским текстом для нотариуса.

Как работает:

1. Страница `/settings/inheritance-cases` показывает путь к базе, его состояние
   (доступен, размер, дата изменения, число строк при проверке, открыта ли база
   в Access) и состояние резервной копии; без источника — предупреждение
   «Данные для экспорта не загружены».
2. `validate_source_path()` проверяет полноту пути, расширение, размер и
   сигнатуру `Standard Jet DB`, затем маршрут читает таблицу `Inheritance`
   (`reader.probe_cases`) и только после этого `remember_source_path()` пишет
   `settings.json`. Так нотариус сразу видит, что путь ведёт к базе дел.
3. `resolve_source()` отдаёт странице `/cases/export` файл: сначала базу по
   сохранённому пути (актуальные данные), а если она недоступна — резервную
   копию. Копия пишется во временный файл и подменяет прежнюю атомарно
   (`os.replace`) — и при копировании с диска (`copy_from_source`), и при
   загрузке через браузер (`save_export`: маршрут сохранён, но кнопки загрузки
   в разделе настроек больше нет — см. ниже).
4. `reader.read_cases()` разбирает таблицу `Inheritance` библиотекой
   `access-parser` (чистый Python, драйвер ODBC не нужен) — подробности
   и правила отбора в §5.8.
5. «Копия отстала» (`copy_stale`) сравнивает размер и время изменения файла,
   сохранённые при копировании; для копии, загруженной через браузер, эти
   сведения неизвестны — ответ `None` («неизвестно», а не «устарела»).
6. Папка по умолчанию (`default_directory`) — настройка окна выбора папки,
   а не источник дел: маршрут `/settings/inheritance-cases/directory/pick`
   открывает окно Windows (`app/core/folder_dialog.py`, §4.8) и пишет
   выбранный путь целиком в `settings.json`. Пока настройки нет, окно
   открывается в папке файла базы (`get_source_path()`).

