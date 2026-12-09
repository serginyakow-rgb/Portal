"""Дата окончания производства и признак передачи дела.

Реестр наследственных дел получает два поля под фильтры страницы списка:
``case_end_date`` — по нему ищут дела, оконченные в заданном году,
``is_transferred`` — по нему работает чекбокс «Скрыть переданные».
Оба поля необязательные по смыслу: у старых записей даты нет, а передача
не отмечена, поэтому DEFAULT false и NULL допустим. Миграция — PostgreSQL.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_case_end_transfer"
down_revision: str | None = "0002_probate_cases"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Схема раздела «Нотариальная контора»
SCHEMA = "notary_probate"


def upgrade() -> None:
    """Добавляет дату окончания, признак передачи и индексы под фильтры."""
    op.add_column(
        "cases",
        sa.Column("case_end_date", sa.Date(), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "cases",
        sa.Column(
            "is_transferred",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        schema=SCHEMA,
    )
    op.create_index("ix_cases_case_end_date", "cases", ["case_end_date"], schema=SCHEMA)
    op.create_index(
        "ix_cases_is_transferred", "cases", ["is_transferred"], schema=SCHEMA
    )


def downgrade() -> None:
    """Убирает индексы и оба поля."""
    op.drop_index("ix_cases_is_transferred", table_name="cases", schema=SCHEMA)
    op.drop_index("ix_cases_case_end_date", table_name="cases", schema=SCHEMA)
    op.drop_column("cases", "is_transferred", schema=SCHEMA)
    op.drop_column("cases", "case_end_date", schema=SCHEMA)
