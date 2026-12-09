"""Документ наследодателя: наименование, номер, кем и когда выдан.

Карточка наследственного дела получает блок «Документ»:
``document_name`` — наименование документа, ``document_number`` — его номер,
``document_issued_by`` — кем выдан, ``document_issue_date`` — дата выдачи.
Все четыре поля необязательные: у дел, перенесённых из базы Access, этих
сведений нет, а заполняются они постепенно. Миграция — PostgreSQL.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_case_documents"
down_revision: str | None = "0003_case_end_transfer"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Схема раздела «Нотариальная контора»
SCHEMA = "notary_probate"


def upgrade() -> None:
    """Добавляет четыре необязательных поля документа наследодателя."""
    op.add_column(
        "cases",
        sa.Column("document_name", sa.String(length=200), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "cases",
        sa.Column("document_number", sa.String(length=50), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "cases",
        sa.Column("document_issued_by", sa.Text(), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "cases",
        sa.Column("document_issue_date", sa.Date(), nullable=True),
        schema=SCHEMA,
    )


def downgrade() -> None:
    """Убирает поля документа наследодателя."""
    op.drop_column("cases", "document_issue_date", schema=SCHEMA)
    op.drop_column("cases", "document_issued_by", schema=SCHEMA)
    op.drop_column("cases", "document_number", schema=SCHEMA)
    op.drop_column("cases", "document_name", schema=SCHEMA)
