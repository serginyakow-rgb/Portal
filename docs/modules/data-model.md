## 7. Модель данных

```mermaid
erDiagram
    users ||--o{ template_blocks : "created_by"
    users ||--o{ tasks : "assignee_id / created_by"
    sections ||--o{ template_blocks : "section_id"
    template_blocks ||--o{ block_tags : "block_id"
    tags ||--o{ block_tags : "tag_id"

    users {
        int id PK
        string full_name
        string name_key UK
        string hashed_password
        string password_plain
        string role
        bool is_active
        datetime created_at
    }

    sections {
        int id PK
        string name UK
        text description
        int sort_order
        datetime created_at
    }

    template_blocks {
        int id PK
        int section_id FK
        string title
        text body
        int created_by FK
        datetime created_at
        datetime updated_at
    }

    tags {
        int id PK
        string name UK
    }

    block_tags {
        int block_id PK
        int tag_id PK
    }

    inheritance_tariffs {
        int id PK
        string asset_type
        int rate
    }

    tasks {
        int id PK
        string title
        string contact
        date due_date
        text description
        int assignee_id FK
        string card_type
        string status
        json checklist
        int created_by FK
        datetime created_at
        datetime updated_at
        datetime deleted_at
        int position
    }

    contacts {
        int id PK
        string name
        string phone
        string email
    }

    card_templates {
        int id PK
        string title
        json checks
        datetime created_at
    }
```

Ограничения и поведение:

- `users.name_key` уникален: регистр и повторные пробелы не создают дублей.
- `sections.name` уникально; `sort_order` задаёт порядок разделов.
- `template_blocks.section_id` обязателен, `created_by` может быть пустым.
- `block_tags` — составной первичный ключ, при удалении блока или тега связи
  удаляются каскадно.
- `SectionNotEmptyError` не даёт удалить раздел, в котором есть заготовки.
- `inheritance_tariffs` — плоский справочник без связей: `asset_type` и `rate`;
  дубли контролируются только формой и соглашением администратора.
- `tasks.deleted_at` переводит карточку в корзину, `position` хранит порядок на
  доске (0..n-1 в каждом столбце, без дырок), но показываемый порядок задаёт
  срок: `list_board` сортирует столбцы по `due_date`, а `position` остаётся
  вторичным ключом при одинаковых сроках; `checklist` — JSON-словарь пунктов.
- `tasks.card_type` хранит `id` шаблона из `card_templates` строкой (`'1'`,
  `'5'`, …). Внешнего ключа нет: шаблон можно удалить, не трогая созданные
  по нему карточки, — список «Тип задачи» строится по текущим шаблонам.
  У карточек прежних версий здесь встроенные значения (`gift`, `sale_minor`,
  …): при сохранении они заменяются типом по умолчанию из настроек (§5.6).
- `tasks.updated_at` пишет Python (`models.now_utc`), а не `CURRENT_TIMESTAMP`:
  по `updated_at` строится версия доски для синхронизации экранов — две правки
  внутри одной секунды обязаны давать разные метки, а значение должно быть
  в UTC независимо от часового пояса сервера. `server_default` оставлен для
  строк, вставленных в обход ORM.
- Индексы `tasks` подобраны под сортировку доски: `ix_tasks_board`
  (`deleted_at`, `status`, `position`), `ix_tasks_due` (`deleted_at`,
  `due_date`) и `ix_tasks_due_position` (`deleted_at`, `due_date`, `position`).
  PostgreSQL читает их индексом, поэтому сортировка по сроку и порядку не уходит
  в отдельный шаг `Sort`; выборка доски по одному `deleted_at` покрывается
  индексом `ix_tasks_due_position`. Сортировку по выражению «без срока —
  в конце» (`ORDER BY due_date IS NULL, …`) индекс не покрывает. Все индексы
  объявлены в `__table_args__` модели и создаются миграцией Alembic.
- `notary_probate.cases` — реестр наследственных дел: отдельная схема, связей
  с таблицами портала нет, поэтому на ER-диаграмме её нет. Реквизиты: номер
  (уникальный индекс), даты начала и окончания производства, ФИО и даты
  наследодателя (рождение, смерть, место рождения), акт о смерти (номер,
  дата, орган), документ наследодателя (`document_name`, `document_number`,
  `document_issued_by`, `document_issue_date` — все четыре необязательные,
  миграция `0004_case_documents`), последний адрес, примечание, флаги
  `opened_flag` и `is_transferred`, `created_at`.
- Схему ведут миграции Alembic: `lifespan` выполняет `alembic upgrade head`
  в отдельном потоке, поэтому новая таблица или колонка появляется миграцией,
  а не `create_all`.
- `contacts` — плоский справочник кнопки «Контакты» в разделе «Задачи»: имя
  обязательно, телефон и почта необязательны и лежат как `NULL`, если поля
  пусты. Внешних ключей нет, поэтому таблица не зависит ни от `users`, ни от
  `tasks` и попадает в резервную копию отдельным разделом (`order` 45).
- `card_templates` — шаблоны карточек раздела «Задачи» для раздела настроек:
  `title` (до 200 символов) и `checks` — JSON-список описаний пунктов проверки
  в нужном порядке (тот же приём, что `tasks.checklist`, только список, а не
  словарь). Пунктов не больше десяти (`schemas.MAX_TEMPLATE_CHECKS`), пустой
  список разрешён. Неотмеченные в окне строки в `checks` не попадают, поэтому
  порядок в списке совпадает с порядком пунктов в шаблоне. Связей с другими
  таблицами нет: справочник читают формы раздела «Задачи» (поле «Тип задачи»
  и пункты чек-листа, §5.6), а `tasks.card_type` ссылается на `id` шаблона
  без внешнего ключа.
- Таблиц у модуля `backup` нет: файл копии собирается из таблиц других модулей
  (см. §4.6), поэтому ER-диаграмма выше от резервного копирования не меняется.

