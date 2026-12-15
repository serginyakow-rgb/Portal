"""Полное ФИО в имени сохранённых справок о правах отдельного лица.

``rosreestr_responses.display_name`` записывается при импорте и живёт
в базе: у справок о правах в хвосте осталось сокращение «Фамилия И.О.»
(«Справка о правах отдельного лица Любина И.С.»). Теперь портал пишет
ФИО полностью — из ``person_fio`` XML (правило ``rosreestr_rules.display_name``).
Миграция переписывает ``display_name`` у уже сохранённых справок: заголовок
типа и полное ФИО из ``person_fio`` (пробелы схлопываются ``btrim`` и
``regexp_replace``). Записи без ``person_fio`` не трогаются, повторный
запуск безопасен (``IS DISTINCT FROM``). ``doc_type``, ``file_name`` и
остальные поля не меняются — имя скачиваемого архива и копии в папке дела
остаются прежними. Миграция — PostgreSQL.

``downgrade`` возвращает прежний вид «Фамилия И.О.» (фамилия и первые
буквы имени и отчества, как сокращал прежний ``display_name``); строки,
где ``display_name`` уже не равен «заголовок + полное ФИО», пропускаются.

Идентификатор ревизии короче 32 символов: ``alembic_version.version_num``
имеет тип ``varchar(32)``, более длинный id роняет запись версии.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_person_rights_fio"
down_revision: str | None = "0008_rosreestr_person_title"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Схема раздела «Нотариальная контора»
SCHEMA = "notary_probate"

# Внутренний ключ типа: в БД и именах файлов он остаётся сокращённым
DOC_TYPE_PERSON_RIGHTS = "Справка о правах отд. л."

# Заголовок, который видит сотрудник
TITLE = "Справка о правах отдельного лица"

# ФИО без лишних пробелов по краям и внутри
FIO = r"btrim(regexp_replace(person_fio, '\s+', ' ', 'g'))"

# Прежнее сокращение: фамилия и инициалы без пробела («Любина И.С.»)
INITIALS = (
    f"split_part({FIO}, ' ', 1) || ' '"
    f" || upper(left(split_part({FIO}, ' ', 2), 1)) || '.'"
    f" || CASE WHEN split_part({FIO}, ' ', 3) <> ''"
    f" THEN upper(left(split_part({FIO}, ' ', 3), 1)) || '.' ELSE '' END"
)


def upgrade() -> None:
    """Показывает у сохранённых справок ФИО полностью."""
    op.execute(
        sa.text(
            f"UPDATE {SCHEMA}.rosreestr_responses "
            f"SET display_name = :title || ' ' || {FIO} "
            "WHERE doc_type = :doc_type "
            "AND person_fio IS NOT NULL "
            "AND btrim(person_fio) <> '' "
            f"AND display_name IS DISTINCT FROM :title || ' ' || {FIO}"
        ).bindparams(title=TITLE, doc_type=DOC_TYPE_PERSON_RIGHTS)
    )


def downgrade() -> None:
    """Возвращает прежнее сокращение «Фамилия И.О.» (для откатов)."""
    op.execute(
        sa.text(
            f"UPDATE {SCHEMA}.rosreestr_responses "
            f"SET display_name = :title || ' ' || {INITIALS} "
            "WHERE doc_type = :doc_type "
            "AND person_fio IS NOT NULL "
            "AND btrim(person_fio) <> '' "
            f"AND array_length(string_to_array({FIO}, ' '), 1) BETWEEN 2 AND 3 "
            f"AND display_name = :title || ' ' || {FIO}"
        ).bindparams(title=TITLE, doc_type=DOC_TYPE_PERSON_RIGHTS)
    )
