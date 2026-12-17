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


def _conditions(
    *,
    doc_type: str | None = None,
    status: str | None = None,
) -> list[ColumnElement[bool]]:
    """Условия фильтра и поиска — общие для выборки строк и подсчёта total.

    ``status = linked`` — у ответа есть дело, ``unlinked`` — дела нет.
    Поиска по тексту здесь нет: регистр кириллицы в PostgreSQL с локалью C
    не сворачивается, поэтому совпадения по полям ищет сервис
    (rosreestr_response_service.list_responses).
    """
    conditions: list[ColumnElement[bool]] = []
    if doc_type:
        conditions.append(RosreestrResponse.doc_type == doc_type)
    if status == "linked":
        conditions.append(RosreestrResponse.case_id.is_not(None))
    elif status == "unlinked":
        conditions.append(RosreestrResponse.case_id.is_(None))
    return conditions


# Колонки сортировки списка: ключ — имя из ROSREESTR_SORT_FIELDS.
# «received» — «Получено» (момент создания записи, дата и время),
# «document» — «Дата и документ» (дата документа, по ней же индекс)
_SORT_COLUMNS = {
    "received": RosreestrResponse.created_at,
    "document": RosreestrResponse.received_at,
}


async def list_responses(
    db: AsyncSession,
    *,
    limit: int | None = None,
    offset: int = 0,
    sort_by: str = "received",
    sort_dir: str = "desc",
    **filters: Any,
) -> list[RosreestrResponse]:
    """Порция ответов: свежие сверху, затем по id для устойчивости.

    Столбец задаёт ``sort_by``: «received» — «Получено» (``created_at``
    с датой и временем, тот же момент, что показан в списке), «document» —
    «Дата и документ» (дата документа ``received_at``); неизвестный ключ
    даёт «Получено». ``sort_dir`` — направление: ``desc`` — новые сверху
    (по умолчанию), ``asc`` — старые сверху. ``id`` вторым ключом делает
    порядок устойчивым при одинаковом значении.

    ``limit`` не задан — возвращаются все строки под условиями: так сервис
    ищет совпадения по тексту в Python.
    """
    stmt = select(RosreestrResponse)
    conditions = _conditions(**filters)
    if conditions:
        stmt = stmt.where(*conditions)
    column = _SORT_COLUMNS.get(sort_by, RosreestrResponse.created_at)
    if sort_dir == "asc":
        stmt = stmt.order_by(column.asc(), RosreestrResponse.id.asc())
    else:
        stmt = stmt.order_by(column.desc(), RosreestrResponse.id.desc())
    if limit is not None:
        stmt = stmt.limit(limit)
    if offset:
        stmt = stmt.offset(offset)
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


# Порядок документов на вкладке «Росреестр» карточки дела: свежие сверху
def _newest_first(stmt: Any) -> Any:
    """Свежие ответы сверху, затем по id для устойчивого порядка."""
    return stmt.order_by(
        RosreestrResponse.received_at.desc(), RosreestrResponse.id.desc()
    )


async def get_for_case_by_doc_type(
    db: AsyncSession, case_id: int, doc_type: str
) -> RosreestrResponse | None:
    """Самый свежий ответ указанного типа, привязанный к делу (или None)."""
    stmt = _newest_first(
        select(RosreestrResponse).where(
            RosreestrResponse.case_id == case_id,
            RosreestrResponse.doc_type == doc_type,
        )
    ).limit(1)
    return (await db.scalars(stmt)).first()


async def list_by_property(
    db: AsyncSession, property_id: int
) -> list[RosreestrResponse]:
    """Документы, прикреплённые к объекту недвижимости: свежие сверху."""
    stmt = _newest_first(
        select(RosreestrResponse).where(
            RosreestrResponse.property_id == property_id
        )
    )
    return list((await db.scalars(stmt)).all())


async def list_other_for_case(
    db: AsyncSession, case_id: int, doc_type: str
) -> list[RosreestrResponse]:
    """Документы дела без объекта и не указанного типа (прочие документы).

    Ответы без распознанного типа (``doc_type`` NULL) тоже считаются
    прочими: их можно прикрепить к объекту вручную.
    """
    stmt = _newest_first(
        select(RosreestrResponse).where(
            RosreestrResponse.case_id == case_id,
            RosreestrResponse.property_id.is_(None),
            or_(
                RosreestrResponse.doc_type.is_(None),
                RosreestrResponse.doc_type != doc_type,
            ),
        )
    )
    return list((await db.scalars(stmt)).all())


async def list_unlinked_by_doc_type(
    db: AsyncSession, doc_type: str, limit: int = 500
) -> list[RosreestrResponse]:
    """Непривязанные к делу ответы указанного типа: свежие сверху."""
    stmt = _newest_first(
        select(RosreestrResponse).where(
            RosreestrResponse.case_id.is_(None),
            RosreestrResponse.doc_type == doc_type,
        )
    ).limit(limit)
    return list((await db.scalars(stmt)).all())


async def list_attachable(
    db: AsyncSession,
    case_id: int,
    doc_type: str,
    limit: int = 500,
) -> list[RosreestrResponse]:
    """Ответы без объекта, которые можно прикрепить к объекту дела.

    Берутся документы без объекта этого же дела и свободные ответы раздела
    (``case_id`` NULL) — все, кроме справки о правах отдельного лица
    (``doc_type``).
    """
    stmt = _newest_first(
        select(RosreestrResponse).where(
            RosreestrResponse.property_id.is_(None),
            or_(
                RosreestrResponse.case_id == case_id,
                RosreestrResponse.case_id.is_(None),
            ),
            or_(
                RosreestrResponse.doc_type.is_(None),
                RosreestrResponse.doc_type != doc_type,
            ),
        )
    ).limit(limit)
    return list((await db.scalars(stmt)).all())


async def list_attached_to_response_properties(
    db: AsyncSession, response_id: int
) -> list[RosreestrResponse]:
    """Документы, прикреплённые к объектам, которые создал ответ.

    Нужны перед откреплением справки: объекты удаляются, а прикреплённые
    к ним документы уходят каскадом — их архивы сервис стирает после коммита.
    """
    stmt = select(RosreestrResponse).join(
        Property, RosreestrResponse.property_id == Property.id
    ).where(Property.source_response_id == response_id)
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


async def get_property(
    db: AsyncSession, case_id: int, property_id: int
) -> Property | None:
    """Объект дела по id или None (чужой объект не возвращается)."""
    stmt = select(Property).where(
        Property.id == property_id, Property.case_id == case_id
    )
    return (await db.scalars(stmt)).first()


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
