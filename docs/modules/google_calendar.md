### 4.5. `app/modules/google_calendar` — связь с Google Календарём

| Файл | Назначение |
| --- | --- |
| `service.py` | состояние связи, загрузка ключа, вход в Google, проверка токена, тестовое событие |
| `__init__.py` | пустой: модуль используется как `from app.modules.google_calendar import service` |

Ключевые константы `service.py`:

| Константа | Значение | Смысл |
| --- | --- | --- |
| `CONFIG_DIR` | `config/google_calendar` | каталог ключа и токена (в `.gitignore`) |
| `CREDENTIALS_PATH` | `.../credentials.json` | ключ OAuth-клиента, загруженный нотариусом |
| `TOKEN_PATH` | `.../token.json` | токен доступа, полученный после входа |
| `ACCOUNT_PATH` | `.../account.txt` | почта подключённого аккаунта |
| `SCOPES` | `https://www.googleapis.com/auth/calendar` | полный доступ к календарю |
| `MAX_CREDENTIALS_SIZE` | 64 КБ | предел размера загружаемого файла ключа |
| `CONNECT_TIMEOUT_SECONDS` | 300 | ожидание кода подтверждения от Google |
| `LOOPBACK_HOSTS` | `localhost`, `127.0.0.1`, `::1` | вход разрешён только на самом сервере |
| `DEFAULT_EVENT_TIME` | `09:00` | время события из карточки, если поле времени пустое |
| `EVENT_DURATION_MINUTES` | 60 | длительность события, созданного из карточки |

Публичные функции: `get_status()` → `GoogleCalendarStatus` (`libraries_installed`,
`has_credentials`, `has_token`, `connected`, `account`, `message`),
`save_credentials()`, `delete_credentials()`, `disconnect()`, `start_connect()`,
`connect_state()`, `create_test_event()`, `create_task_event()`, `last_test_event()`,
`is_connected()`, `is_loopback_host()`, `libraries_available()`.

Как работает:

1. Нотариус выбирает JSON OAuth-клиента типа **Desktop app** кнопкой
   «Выбрать файл» (окно Windows на компьютере портала,
   `POST /settings/google-calendar/credentials/pick`) или указывает полный путь
   к файлу в поле «Файл client_secret_*.json» и нажимает «Загрузить ключ»
   (`POST /settings/google-calendar/credentials`); файл читается по пути,
   проверяется по размеру и содержимому (`installed`/`web`, `client_id`,
   `client_secret`) и кладётся в `config/google_calendar/credentials.json`.
2. `start_connect()` поднимает фоновый поток: `InstalledAppFlow.run_local_server()`
   слушает loopback-порт, поэтому вход выполняется только на компьютере с
   порталом. Состояние опрашивает `google-calendar.js` через
   `/settings/google-calendar/connect/status`.
3. Полученный токен сохраняется в `token.json`; при истечении он обновляется по
   refresh-токену без участия пользователя.
4. `create_test_event()` создаёт событие «Проверка связи с Google Календарём» на
   завтра, 10:00, в часовом поясе сервера и возвращает ссылку на событие.
5. `create_task_event(title, due_date, start_time)` создаёт событие из карточки
   задачи: заголовок — «Заголовок карточки», дата — «Срок», время — поле
   `GoogCalTime` (пустое или некорректное — `DEFAULT_EVENT_TIME`), длительность —
   `EVENT_DURATION_MINUTES`. Вызывается из `tasks.routes.task_create` через
   `run_in_threadpool`, уже после сохранения карточки.
6. Ошибки входа переводятся в понятный текст функциями `_connect_error_message()`
   и `_connect_error_hint()` (тестовые пользователи, статус Testing, доступ к
   scope, `redirect_uri_mismatch`).

### 8.6. Подключение Google Календаря

```text
Настройки → Связь с Google Календарём (admin, только на localhost)
  → выбор client_secret.json Desktop-клиента: «Выбрать файл» (окно Windows,
    POST .../credentials/pick) или путь в поле + «Загрузить ключ» (POST .../credentials)
    → проверка размера (64 КБ) и полей client_id/installed → config/google_calendar/credentials.json
  → «Подключить календарь» (POST .../connect) → фоновый поток run_local_server()
    → браузер сервера открывает вход Google → код на loopback-адресе
    → token.json + account.txt
  → страница опрашивает GET .../connect/status и перезагружается
  → «Проверить связь» (POST .../test-event) → событие на завтра 10:00
```

