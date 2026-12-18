"""Отпечатки содержимого ответов: таблица rosreestr_response_hashes.

Росреестр присылает один и тот же документ двумя письмами с разными ссылками
(у каждой свой одноразовый ``token`` и хост). Повтор узнаётся по содержимому:
``rosreestr_fingerprint.identity_hashes`` файла. До этой миграции отпечатки
жили только в истории последних десяти файлов (``config/rosreestr/
recent_files.json``), поэтому письмо-дубль, пришедшее позже, снова
импортировалось. Теперь отпечаток каждого импортированного ответа хранится
в базе:

* ``sha256`` — первичный ключ: отпечаток документа (PDF, а без него XML или
  сам файл) помнится один раз за первым ответом;
* ``response_id`` → ``rosreestr_responses.id`` с ON DELETE CASCADE: после
  удаления ответа отпечатки освобождаются, и документ снова можно импортировать.

Миграция заполняет таблицу по уже сохранённым архивам (``stored_path``):
файл читается, отпечаток считается тем же ``describe_archive``, что и при
импорте; повтор отпечатка (двойник, загруженный вручную, или пара из гонки
двух проверок почты) остаётся за первым ответом — ``ON CONFLICT DO NOTHING``.
Отсутствующий на диске архив пропускается. На рабочей базе (116 файлов,
45 МБ) бэкфилл занимает меньше секунды, поэтому ручных действий после
обновления не нужно — миграцию применяет запуск портала.

``downgrade`` удаляет таблицу и индекс.
"""
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision: str = "0012_rosreestr_response_hashes"
down_revision: str | None = "0011_rosreestr_file_name_prefix"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Схема раздела «Нотариальная контора»
SCHEMA = "notary_probate"


def _backfill() -> None:
    """Заполняет отпечатки по сохранённым архивам существующих ответов."""
    # Импорт внутри функции: при ``alembic upgrade --sql`` (офлайн-режим)
    # файлы не читаются, а сам модуль отпечатков нужен только здесь
    from app.adapters.rosreestr_fingerprint import describe_archive

    connection = op.get_bind()
    rows = connection.execute(
        sa.text(
            f"SELECT id, stored_path FROM {SCHEMA}.rosreestr_responses "
            "WHERE stored_path IS NOT NULL ORDER BY id"
        )
    ).all()
    insert = sa.text(
        f"INSERT INTO {SCHEMA}.rosreestr_response_hashes (sha256, response_id) "
        "VALUES (:sha256, :response_id) "
        "ON CONFLICT (sha256) DO NOTHING"
    )
    for response_id, stored_path in rows:
        path = Path(stored_path)
        try:
            if not path.is_file():
                continue
            data = path.read_bytes()
        except OSError:
            continue
        fingerprint = describe_archive(data, path.name)
        for sha256 in fingerprint.identity_hashes:
            connection.execute(
                insert, {"sha256": sha256, "response_id": response_id}
            )


def upgrade() -> None:
    """Создаёт таблицу отпечатков и заполняет её по сохранённым архивам."""
    op.create_table(
        "rosreestr_response_hashes",
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("response_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["response_id"],
            [f"{SCHEMA}.rosreestr_responses.id"],
            name="fk_rosreestr_response_hashes_response_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("sha256"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_rosreestr_response_hashes_response_id",
        "rosreestr_response_hashes",
        ["response_id"],
        schema=SCHEMA,
    )
    _backfill()


def downgrade() -> None:
    """Удаляет индекс и таблицу отпечатков."""
    op.drop_index(
        "ix_rosreestr_response_hashes_response_id",
        table_name="rosreestr_response_hashes",
        schema=SCHEMA,
    )
    op.drop_table("rosreestr_response_hashes", schema=SCHEMA)
