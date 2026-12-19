"""Единое название «Выписка после регистрации» у сохранённых ответов.

Выписки после регистрации приходят в двух форматах XML, и внутренний ключ
нового формата оканчивается на «:» (``Выписка после регистрации:``) — он
остаётся в ``doc_type``, JSON-API и именах файлов, где двоеточие заменяет
дефис даты. На экране сотрудник теперь видит один тип «Выписка после
регистрации» (``rosreestr_rules.DISPLAY_TITLES``), но имя документа
(``rosreestr_responses.display_name``) записывается при импорте и живёт
в базе: у уже принятых выписок нового формата в заголовке осталось «:».

Миграция меняет только префикс ``display_name`` у строк с ``doc_type``
нового формата: «Выписка после регистрации: <адрес>» → «Выписка после
регистрации <адрес>». ``doc_type``, ``file_name``, сохранённые архивы
и имена при скачивании не меняются — правила обработки файлов прежние.
Условие ``LIKE 'Выписка после регистрации:%'`` пропускает строки, уже
получившие новое название, поэтому повторный запуск ничего не меняет.
``downgrade`` возвращает двоеточие в заголовок нового формата.
Миграция — PostgreSQL.

Идентификатор ревизии короче 32 символов: ``alembic_version.version_num``
имеет тип ``varchar(32)``, более длинный id роняет запись версии.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_rosreestr_after_reg_title"
down_revision: str | None = "0012_rosreestr_response_hashes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Схема раздела «Нотариальная контора»
SCHEMA = "notary_probate"

# Внутренний ключ нового формата: в БД, API и именах файлов он не меняется
DOC_TYPE_RIGHTS_AFTER_REG_NEW = "Выписка после регистрации:"

# Видимый заголовок: один для старого и нового форматов
NEW_TITLE = "Выписка после регистрации"


def _replace_prefix(
    *,
    old: str,
    new: str,
    pattern: str,
    skip_pattern: str | None = None,
) -> None:
    """Заменяет префикс display_name, не трогая хвост (адрес объекта).

    Длина префикса подставляется числом: это константа кода, а не значение
    из запроса. ``pattern``/``skip_pattern`` делают повторный запуск
    безопасным: заголовок нового названия — начало старого с «:», поэтому
    отбор идёт по двоеточию, которого в новом названии нет.
    """
    sql = (
        f"UPDATE {SCHEMA}.rosreestr_responses "
        f"SET display_name = :new || substr(display_name, {len(old) + 1}) "
        "WHERE doc_type = :doc_type "
        "AND display_name LIKE :pattern"
    )
    params: dict[str, str] = {
        "new": new,
        "doc_type": DOC_TYPE_RIGHTS_AFTER_REG_NEW,
        "pattern": pattern,
    }
    if skip_pattern:
        sql += " AND display_name NOT LIKE :skip_pattern"
        params["skip_pattern"] = skip_pattern
    op.execute(sa.text(sql).bindparams(**params))


def upgrade() -> None:
    """Убирает «:» из заголовка сохранённых выписок нового формата."""
    _replace_prefix(
        old=DOC_TYPE_RIGHTS_AFTER_REG_NEW,
        new=NEW_TITLE,
        pattern=f"{DOC_TYPE_RIGHTS_AFTER_REG_NEW}%",
    )


def downgrade() -> None:
    """Возвращает двоеточие в заголовок выписок нового формата."""
    _replace_prefix(
        old=NEW_TITLE,
        new=DOC_TYPE_RIGHTS_AFTER_REG_NEW,
        pattern=f"{NEW_TITLE}%",
        skip_pattern=f"{DOC_TYPE_RIGHTS_AFTER_REG_NEW}%",
    )
