"""Ответы из Росреестра: таблицы выгрузок и объектов недвижимости.

Раздел принимает ZIP-архивы из почты (``rosreestr_responses``) и связывает
их с наследственными делами. Объекты, попавшие в дело из ответа, живут
в ``properties``: ``source_response_id`` помнит ответ, создавший строку,
поэтому отвязка удаляет только созданное ею.

Внешние ключи:

* ``rosreestr_responses.case_id`` → ``cases.id`` с ON DELETE SET NULL:
  удаление дела оставляет историю ответов, снимая только ссылку;
* ``properties.case_id`` → ``cases.id`` с ON DELETE CASCADE: объекты без
  дела не нужны;
* ``properties.source_response_id`` → ``rosreestr_responses.id``
  с ON DELETE SET NULL: история объектов остаётся при удалении ответа.

Миграция — PostgreSQL.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_rosreestr_responses"
down_revision: str | None = "0006_case_folder"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Схема раздела «Нотариальная контора»
SCHEMA = "notary_probate"


def upgrade() -> None:
    """Создаёт таблицы ответов и объектов, индексы и внешние ключи."""
    op.create_table(
        "rosreestr_responses",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("message_id", sa.String(length=500), nullable=False),
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("sender", sa.String(length=300), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("file_name", sa.String(length=500), nullable=False),
        sa.Column("stored_path", sa.String(length=500), nullable=True),
        sa.Column("doc_type", sa.String(length=100), nullable=True),
        sa.Column("root_tag", sa.String(length=100), nullable=True),
        sa.Column("display_name", sa.String(length=500), nullable=True),
        sa.Column("person_fio", sa.String(length=300), nullable=True),
        sa.Column("person_birth_date", sa.Date(), nullable=True),
        sa.Column("cadastral_number", sa.String(length=50), nullable=True),
        sa.Column("object_type", sa.String(length=100), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("case_id", sa.Integer(), nullable=True),
        sa.Column("link_source", sa.String(length=20), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            [f"{SCHEMA}.cases.id"],
            name="fk_rosreestr_responses_case_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("message_id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_rosreestr_responses_received_at",
        "rosreestr_responses",
        ["received_at"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_rosreestr_responses_case_id",
        "rosreestr_responses",
        ["case_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_rosreestr_responses_doc_type",
        "rosreestr_responses",
        ["doc_type"],
        schema=SCHEMA,
    )

    op.create_table(
        "properties",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("case_id", sa.Integer(), nullable=False),
        sa.Column("cadastral_number", sa.String(length=50), nullable=True),
        sa.Column("object_type", sa.String(length=100), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("share", sa.String(length=50), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=True),
        sa.Column("source_response_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            [f"{SCHEMA}.cases.id"],
            name="fk_properties_case_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_response_id"],
            [f"{SCHEMA}.rosreestr_responses.id"],
            name="fk_properties_source_response_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_properties_case_id", "properties", ["case_id"], schema=SCHEMA
    )
    op.create_index(
        "ix_properties_cadastral_number",
        "properties",
        ["cadastral_number"],
        schema=SCHEMA,
    )


def downgrade() -> None:
    """Удаляет объекты и ответы в порядке зависимостей внешних ключей."""
    op.drop_index(
        "ix_properties_cadastral_number", table_name="properties", schema=SCHEMA
    )
    op.drop_index("ix_properties_case_id", table_name="properties", schema=SCHEMA)
    op.drop_table("properties", schema=SCHEMA)

    op.drop_index(
        "ix_rosreestr_responses_doc_type",
        table_name="rosreestr_responses",
        schema=SCHEMA,
    )
    op.drop_index(
        "ix_rosreestr_responses_case_id",
        table_name="rosreestr_responses",
        schema=SCHEMA,
    )
    op.drop_index(
        "ix_rosreestr_responses_received_at",
        table_name="rosreestr_responses",
        schema=SCHEMA,
    )
    op.drop_table("rosreestr_responses", schema=SCHEMA)
