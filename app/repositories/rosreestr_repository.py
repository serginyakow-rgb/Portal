"""Запросы к таблицам ответов Росреестра и объектов недвижимости.

Слой без бизнес-логики: выборки, подсчёт, вставка и удаление строк. Решение
о связи с делом, проверку ФИО и удаление файлов принимает сервис
(app/services/rosreestr_*).
"""
from typing import Any

from sqlalchemy import ColumnElement, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.case import Case
from app.models.rosreestr import Property, RosreestrResponse


def _like_pattern(search: str) -> str:
    """Шаблон ILIKE: символы % и _ в запросе ищутся буквально."""
    escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _conditions(
    *,
    doc_type: str | None = None,
    status: str | None = None,
    search: str | None = None,
) -> list[ColumnElement[bool]]:
    """Условия фильтра и поиска — общие для выборки строк и подсчёта total.

    ``status = linked`` — у ответа есть дело, ``unlinked`` — дела нет.
    Поиск идёт по человеческому имени документа, ФИО наследодателя,
    кадастровому номеру, адресу, имени файла и теме письма.
    """
    conditions: list[ColumnElement[bool]] = []
    if doc_type:
        conditions.append(RosreestrResponse.doc_type == doc_type)
    if status == "linked":
        conditions.append(RosreestrResponse.case_id.is_not(None))
    elif status == "unlinked":
        conditions.append(RosreestrResponse.case_id.is_(None))
    if search:
        pattern = _like_pattern(search)
        conditions.append(
            or_(
                RosreestrResponse.display_name.ilike(pattern, escape="\\"),
                RosreestrResponse.person_fio.ilike(pattern, escape="\\"),
                RosreestrResponse.cadastral_number.ilike(pattern, escape="\\"),
                RosreestrResponse.address.ilike(pattern, escape="\\"),
                RosreestrResponse.file_name.ilike(pattern, escape="\\"),
                RosreestrResponse.subject.ilike(pattern, escape="\\"),
            )
        )
    return conditions


async def list_responses(
    db: AsyncSession,
    *,
    limit: int,
    offset: int,
    **filters: Any,
) -> list[RosreestrResponse]:
    """Порция ответов: свежие сверху, затем по id для устойчивости."""
    stmt = select(RosreestrResponse)
    conditions = _conditions(**filters)
    if conditions:
        stmt = stmt.where(*conditions)
    stmt = (
        stmt.order_by(
            RosreestrResponse.received_at.desc(), RosreestrResponse.id.desc()
        )
        .limit(limit)
        .offset(offset)
    )
    return list((await db.scalars(stmt)).all())


async def count_responses(db: AsyncSession, **filters: Any) -> int:
    """Общее число ответов под теми же условиями, что и у list_responses."""
    stmt = select(func.count()).select_from(RosreestrResponse)
    conditions = _conditions(**filters)
    if conditions:
        stmt = stmt.where(*conditions)
    return int((await db.scalar(stmt)) or 0)


async def get_response(db: AsyncSession, response_id: int) -> RosreestrResponse | None:
    """Ответ по идентификатору или None."""
    return await db.get(RosreestrResponse, response_id)


async def get_by_message_id(
    db: AsyncSession, message_id: str
) -> RosreestrResponse | None:
    """Ответ по идентификатору письма — защита от повторного импорта."""
    stmt = select(RosreestrResponse).where(
        RosreestrResponse.message_id == message_id
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def list_for_case(
    db: AsyncSession, case_id: int
) -> list[RosreestrResponse]:
    """Ответы, связанные с делом: свежие сверху."""
    stmt = (
        select(RosreestrResponse)
        .where(RosreestrResponse.case_id == case_id)
        .order_by(
            RosreestrResponse.received_at.desc(), RosreestrResponse.id.desc()
        )
    )
    return list((await db.scalars(stmt)).all())



async def list_unlinked(
    db: AsyncSession, limit: int = 500
) -> list[RosreestrResponse]:
    """Несвязанные ответы для автопривязки: старые первыми."""
    stmt = (
        select(RosreestrResponse)
        .where(RosreestrResponse.case_id.is_(None))
        .order_by(RosreestrResponse.id.asc())
        .limit(limit)
    )
    return list((await db.scalars(stmt)).all())


async def list_properties(
    db: AsyncSession, case_id: int
) -> list[Property]:
    """Объекты дела в порядке добавления."""
    stmt = (
        select(Property)
        .where(Property.case_id == case_id)
        .order_by(Property.id.asc())
    )
    return list((await db.scalars(stmt)).all())


async def list_properties_by_response(
    db: AsyncSession, response_id: int
) -> list[Property]:
    """Объекты, созданные конкретным ответом (для идемпотентности и отвязки)."""
    stmt = (
        select(Property)
        .where(Property.source_response_id == response_id)
        .order_by(Property.id.asc())
    )
    return list((await db.scalars(stmt)).all())


async def find_case_by_cadastral(
    db: AsyncSession, cadastral_number: str
) -> int | None:
    """Дело, у которого уже есть объект с таким кадастровым номером."""
    stmt = (
        select(Property.case_id)
        .where(Property.cadastral_number == cadastral_number)
        .order_by(Property.id.asc())
        .limit(1)
    )
    return (await db.scalar(stmt))


async def case_numbers(
    db: AsyncSession, case_ids: list[int]
) -> dict[int, str]:
    """Номера дел по их идентификаторам — для строки списка ответов."""
    if not case_ids:
        return {}
    stmt = select(Case.id, Case.case_number).where(Case.id.in_(case_ids))
    return {row.id: row.case_number for row in (await db.execute(stmt)).all()}


async def add_response(
    db: AsyncSession, values: dict[str, Any]
) -> RosreestrResponse:
    """Добавляет ответ в сессию; flush даёт id, коммит — делу сервиса."""
    response = RosreestrResponse(**values)
    db.add(response)
    await db.flush()
    return response


async def add_property(db: AsyncSession, values: dict[str, Any]) -> Property:
    """Добавляет объект в сессию; flush даёт id, коммит — делу сервиса."""
    item = Property(**values)
    db.add(item)
    await db.flush()
    return item


async def delete_properties_by_response(
    db: AsyncSession, response_id: int
) -> int:
    """Удаляет объекты, созданные ответом; возвращает число строк."""
    result = await db.execute(
        delete(Property).where(Property.source_response_id == response_id)
    )
    return int(result.rowcount or 0)


async def delete_property(
    db: AsyncSession, case_id: int, property_id: int
) -> int:
    """Удаляет объект дела по id; чужой объект не затрагивается."""
    result = await db.execute(
        delete(Property).where(
            Property.id == property_id,
            Property.case_id == case_id,
        )
    )
    return int(result.rowcount or 0)


async def delete_response(db: AsyncSession, response: RosreestrResponse) -> None:
    """Ставит ответ на физическое удаление; коммит — делу сервиса.

    Объекты недвижимости ответа остаются в деле: внешний ключ
    ``properties.source_response_id`` объявлен с ON DELETE SET NULL, поэтому
    после удаления ответа у них просто очищается источник. Файл архива
    удаляет сервис — репозиторий не работает с диском.
    """
    await db.delete(response)
