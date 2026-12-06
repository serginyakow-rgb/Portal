"""Таблица реестра наследственных дел в схеме notary_probate.

Первый модуль раздела «Нотариальная контора»: одна таблица ``cases``.
Дочерних таблиц (наследники, объекты имущества, чек-листы) и внешних ключей
с ON DELETE CASCADE здесь нет — они появятся отдельными модулями.
Схема создаётся в этой же миграции, иначе на пустой базе таблицу некуда
положить. Миграция рассчитана на PostgreSQL — других баз в проекте нет.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_probate_cases"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Схема раздела «Нотариальная контора»
SCHEMA = "notary_probate"


def upgrade() -> None:
    """Создаёт схему, таблицу дел и два индекса поиска."""
    op.execute(sa.text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))

    op.create_table(
        "cases",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("case_number", sa.String(length=50), nullable=False),
        sa.Column("case_start_date", sa.Date(), nullable=True),
        sa.Column("deceased_last_name", sa.String(length=100), nullable=False),
        sa.Column("deceased_first_name", sa.String(length=100), nullable=False),
        sa.Column("deceased_middle_name", sa.String(length=100), nullable=True),
        sa.Column("deceased_birth_date", sa.Date(), nullable=True),
        sa.Column("deceased_birth_place", sa.Text(), nullable=True),
        sa.Column("deceased_death_date", sa.Date(), nullable=True),
        sa.Column("death_act_number", sa.String(length=50), nullable=True),
        sa.Column("death_act_date", sa.Date(), nullable=True),
        sa.Column("death_act_authority", sa.Text(), nullable=True),
        sa.Column("deceased_last_address", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "opened_flag",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("case_number"),
        schema=SCHEMA,
    )

    # Поиск и сортировка списка по номеру дела
    op.create_index(
        "ix_cases_case_number", "cases", ["case_number"], schema=SCHEMA
    )
    # Поиск по ФИО наследодателя: порядок колонок совпадает с конкатенацией
    # в запросе (last_name || ' ' || first_name || ' ' || middle_name)
    op.create_index(
        "ix_cases_deceased_fio",
        "cases",
        ["deceased_last_name", "deceased_first_name", "deceased_middle_name"],
        schema=SCHEMA,
    )


def downgrade() -> None:
    """Удаляет таблицу дел, индексы и схему раздела."""
    op.drop_index("ix_cases_deceased_fio", table_name="cases", schema=SCHEMA)
    op.drop_index("ix_cases_case_number", table_name="cases", schema=SCHEMA)
    op.drop_table("cases", schema=SCHEMA)
    # Без CASCADE: если в схеме появились чужие объекты, удаление остановится
    op.execute(sa.text(f"DROP SCHEMA IF EXISTS {SCHEMA}"))
