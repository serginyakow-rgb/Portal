"""Бизнес-логика реестра наследственных дел.

Сервис — единственное место, где живут правила: номер дела обязателен и
уникален, отсутствующее дело превращается в CaseNotFound, частичное
обновление применяет только переданные поля, транзакцией владеет сервис.
Про Jinja2 и HTTP сервис не знает: он возвращает ORM-объекты, а маршруты
(JSON- и HTML-) сами решают, как их показать.
"""
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import CaseNotFound, CaseNumberDuplicate, CaseValidationError
from app.models.case import Case
from app.repositories import case_repository as repository
from app.schemas.case import CaseCreate, CaseListParams, CaseUpdate


def _clean_case_number(value: object) -> str:
    """Номер дела без пробелов по краям; пустая строка — ошибка валидации.

    Схемы Pydantic проверяют это же правило раньше. Повтор здесь нужен для
    вызовов сервиса в обход схем (HTML-роут передаёт уже готовый CaseCreate,
    но правило не должно держаться на том, кто вызвал сервис).
    """
    cleaned = str(value).strip() if value is not None else ""
    if not cleaned:
        raise CaseValidationError(
            "Номер дела обязателен", errors=["Номер дела обязателен"]
        )
    return cleaned


async def _ensure_number_is_free(
    db: AsyncSession, case_number: str, *, exclude_id: int | None = None
) -> None:
    """Проверяет, что номер не занят другим делом (свой же номер — не дубликат)."""
    existing = await repository.get_case_by_number(db, case_number)
    if existing is not None and existing.id != exclude_id:
        raise CaseNumberDuplicate()


async def list_cases(
    db: AsyncSession, params: CaseListParams
) -> tuple[list[Case], int]:
    """Порция дел и общее число под теми же условиями (для «Стр. X из Y»)."""
    total = await repository.count_cases(
        db, opened_flag=params.opened_flag, search=params.search
    )
    items = await repository.list_cases(
        db,
        limit=params.limit,
        offset=params.offset,
        opened_flag=params.opened_flag,
        search=params.search,
    )
    return items, total


async def get_case(db: AsyncSession, case_id: int) -> Case:
    """Дело или CaseNotFound (404 CASE_NOT_FOUND)."""
    case = await repository.get_case(db, case_id)
    if case is None:
        raise CaseNotFound()
    return case


async def create_case(db: AsyncSession, data: CaseCreate) -> Case:
    """Создаёт дело: проверяет номер и перехватывает гонку по уникальности."""
    values = data.model_dump()
    values["case_number"] = _clean_case_number(values["case_number"])
    await _ensure_number_is_free(db, values["case_number"])
    try:
        case = await repository.add_case(db, values)
        await db.commit()
    except IntegrityError as exc:
        # Между проверкой и вставкой номер мог занять другой сотрудник:
        # ограничение БД — последняя инстанция, ответ тот же 409
        await db.rollback()
        raise CaseNumberDuplicate() from exc
    return case


async def update_case(db: AsyncSession, case_id: int, data: CaseUpdate) -> Case:
    """Применяет только переданные поля; null очищает необязательное поле."""
    case = await get_case(db, case_id)
    changes = data.model_dump(exclude_unset=True)
    if "case_number" in changes:
        changes["case_number"] = _clean_case_number(changes["case_number"])
        await _ensure_number_is_free(db, changes["case_number"], exclude_id=case.id)
    for field, value in changes.items():
        setattr(case, field, value)
    if not changes:
        # Передан пустой объект: менять нечего, отвечаем текущим делом
        return case
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise CaseNumberDuplicate() from exc
    return case


async def delete_case(db: AsyncSession, case_id: int) -> None:
    """Физически удаляет дело; отсутствующее — CaseNotFound (404)."""
    case = await get_case(db, case_id)
    await repository.delete_case(db, case)
    await db.commit()
