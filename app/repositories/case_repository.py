"""Запросы к таблице ``notary_probate.cases``.

Слой без бизнес-логики: здесь только выборки, вставка и удаление. Уникальность
номера, проверка существования дела и сообщения об ошибках — в
app/services/case_service.py.
"""
from typing import Any

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.case import Case


def fio_expression() -> ColumnElement[str]:
    """ФИО наследодателя одной строкой: «Фамилия Имя Отчество».

    Отчество может быть не задано, поэтому вместо конкатенации с NULL
    (она дала бы NULL на всё выражение) берётся COALESCE. Оператор ``+``
    у текстовых колонок SQLAlchemy переводит в ``||``.
    """
    return (
        Case.deceased_last_name
        + " "
        + Case.deceased_first_name
        + " "
        + func.coalesce(Case.deceased_middle_name, "")
    )


def _like_pattern(search: str) -> str:
    """Шаблон ILIKE: символы % и _ в запросе ищутся буквально."""
    escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _conditions(
    *, opened_flag: bool | None, search: str | None
) -> list[ColumnElement[bool]]:
    """Условия фильтра и поиска — общие для выборки строк и подсчёта total."""
    conditions: list[ColumnElement[bool]] = []
    if opened_flag is not None:
        conditions.append(Case.opened_flag.is_(opened_flag))
    if search:
        pattern = _like_pattern(search)
        conditions.append(
            or_(
                Case.case_number.ilike(pattern, escape="\\"),
                fio_expression().ilike(pattern, escape="\\"),
            )
        )
    return conditions


async def get_case(db: AsyncSession, case_id: int) -> Case | None:
    """Дело по идентификатору или None, если его нет."""
    return await db.get(Case, case_id)


async def get_case_by_number(db: AsyncSession, case_number: str) -> Case | None:
    """Дело по номеру: единственная строка или None (номер уникален)."""
    stmt = select(Case).where(Case.case_number == case_number)
    return (await db.execute(stmt)).scalar_one_or_none()


async def list_cases(
    db: AsyncSession,
    *,
    limit: int,
    offset: int,
    opened_flag: bool | None = None,
    search: str | None = None,
) -> list[Case]:
    """Порция дел по порядку номеров: сортировка по case_number ASC."""
    stmt = select(Case)
    conditions = _conditions(opened_flag=opened_flag, search=search)
    if conditions:
        stmt = stmt.where(*conditions)
    # id вторым ключом: порядок остаётся устойчивым при повторных запросах
    stmt = (
        stmt.order_by(Case.case_number.asc(), Case.id.asc())
        .limit(limit)
        .offset(offset)
    )
    return list((await db.scalars(stmt)).all())


async def count_cases(
    db: AsyncSession,
    *,
    opened_flag: bool | None = None,
    search: str | None = None,
) -> int:
    """Общее число дел под теми же условиями, что и у list_cases."""
    stmt = select(func.count()).select_from(Case)
    conditions = _conditions(opened_flag=opened_flag, search=search)
    if conditions:
        stmt = stmt.where(*conditions)
    return int((await db.scalar(stmt)) or 0)


async def add_case(db: AsyncSession, values: dict[str, Any]) -> Case:
    """Добавляет дело в сессию; flush даёт id, коммит — делу сервиса."""
    case = Case(**values)
    db.add(case)
    await db.flush()
    return case


async def delete_case(db: AsyncSession, case: Case) -> None:
    """Ставит дело на физическое удаление; коммит — делу сервиса."""
    await db.delete(case)
    await db.flush()
