"""Папка наследственного дела на диске: полный путь в реестре дел.

Карточка дела («Запросы») умеет создать папку дела кнопкой «Создать» и
запомнить её полный путь (``notary_probate.cases.case_folder``). Прежнее поле
``draft_state`` остаётся состоянием заявки на регистрацию дела в ЕИС из базы
нотариуса: это разные сведения, и экспорт из Access не должен затирать путь
к папке. Путь необязателен: у дел без папки NULL, DEFAULT не задаётся.
Миграция — PostgreSQL.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_case_folder"
down_revision: str | None = "0005_case_draft_state"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Схема раздела «Нотариальная контора»
SCHEMA = "notary_probate"


def upgrade() -> None:
    """Добавляет полный путь к папке наследственного дела."""
    op.add_column(
        "cases",
        sa.Column("case_folder", sa.String(length=500), nullable=True),
        schema=SCHEMA,
    )


def downgrade() -> None:
    """Убирает путь к папке наследственного дела."""
    op.drop_column("cases", "case_folder", schema=SCHEMA)
