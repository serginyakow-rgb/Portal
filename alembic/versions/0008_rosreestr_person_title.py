"""Название типа «Справка о правах отдельного лица» в сохранённых ответах.

Подписи типов на экране берутся из ``DISPLAY_TITLES``, а имя документа
(``rosreestr_responses.display_name``) записывается при импорте и живёт
в базе. Поэтому у уже принятых справок о правах остался прежний заголовок
«Справка о правах отд. лица …». Миграция меняет только этот префикс,
сохраняя хвост (ФИО): «Справка о правах отдельного лица Буракаева Т.Г.».

Внутренний ключ ``doc_type`` и ``file_name`` не меняются — имена архивов
при скачивании и в папке дела остаются прежними. Порядок замен важен:
сначала длинные варианты префикса, затем короткий; записи, уже получившие
новое название, пропускаются (``NOT LIKE``), поэтому повторный запуск
ничего не меняет. Миграция — PostgreSQL.

Идентификатор ревизии короче 32 символов: ``alembic_version.version_num``
имеет тип ``varchar(32)``, более длинный id роняет запись версии.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_rosreestr_person_title"
down_revision: str | None = "0007_rosreestr_responses"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Схема раздела «Нотариальная контора»
SCHEMA = "notary_probate"

# Внутренний ключ типа: в БД и именах файлов он остаётся сокращённым
DOC_TYPE_PERSON_RIGHTS = "Справка о правах отд. л."

# Заголовок, который видит сотрудник с 14.12.2026
NEW_TITLE = "Справка о правах отдельного лица"

# Префиксы, с которыми портал записывал display_name в разное время
OLD_TITLES: tuple[str, ...] = (
    "Справка о правах отд. лица",
    "Справка о правах отд. л.",
    "Справка о правах",
)


def _replace_prefix(old: str, new: str) -> None:
    """Заменяет префикс display_name, не трогая хвост (ФИО).

    Длина префикса подставляется числом: это константа кода, а не значение
    из запроса. ``NOT LIKE`` делает повторный запуск безопасным: строки,
    уже получившие новое название, не обрабатываются второй раз.
    """
    op.execute(
        sa.text(
            f"UPDATE {SCHEMA}.rosreestr_responses "
            f"SET display_name = :new || substr(display_name, {len(old) + 1}) "
            "WHERE doc_type = :doc_type "
            "AND display_name LIKE :pattern "
            "AND display_name NOT LIKE :new_pattern"
        ).bindparams(
            new=new,
            doc_type=DOC_TYPE_PERSON_RIGHTS,
            pattern=f"{old}%",
            new_pattern=f"{new}%",
        )
    )


def upgrade() -> None:
    """Показывает у сохранённых справок полное название типа."""
    for old in OLD_TITLES:
        _replace_prefix(old, NEW_TITLE)


def downgrade() -> None:
    """Возвращает прежнее сокращённое название (для откатов)."""
    _replace_prefix(NEW_TITLE, OLD_TITLES[0])
