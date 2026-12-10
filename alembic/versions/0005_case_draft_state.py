"""Состояние заявки на регистрацию дела в ЕИС: колонка draft_state.

На вкладке «Запросы» карточки появилось поле «Папка наследственного дела»:
в нём показывается значение колонки ``DraftState`` базы нотариуса — текст
состояния заявки на регистрацию дела в ЕИС («Заявка на регистрацию дела
создана», «Заявка передана в ЕИС», «Ошибка при регистрации дела»).
Поле необязательное: заполнено оно лишь у части дел, поэтому NULL допустим
и DEFAULT не задаётся. Миграция — PostgreSQL.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_case_draft_state"
down_revision: str | None = "0004_case_documents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Схема раздела «Нотариальная контора»
SCHEMA = "notary_probate"


def upgrade() -> None:
    """Добавляет папку наследственного дела — текст из базы нотариуса."""
    op.add_column(
        "cases",
        sa.Column("draft_state", sa.String(length=200), nullable=True),
        schema=SCHEMA,
    )


def downgrade() -> None:
    """Убирает поле папки наследственного дела."""
    op.drop_column("cases", "draft_state", schema=SCHEMA)
