"""JSON-API реестра наследственных дел.

Префикс задаётся при подключении в app/main.py: ``/api/v1`` + ``/cases``.
В роутере нет бизнес-логики: он разбирает параметры запроса, зовёт сервис и
отдаёт схемы Pydantic. Ошибки (404, 409) поднимает сервис, а единый формат
``{"detail", "code"}`` собирает обработчик из app/core/errors.py.

Доступ — только авторизованным сотрудникам: каждый эндпоинт объявляет
CurrentUser, как и JSON-маршруты остальных разделов (``/tasks/state``,
``/tasks/move``). Без cookie портала зависимость поднимает 401, и обработчик
app/main.py уводит браузер на страницу входа.
"""
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.auth.dependencies import CurrentUser
from app.schemas.case import (
    CASE_SORT_FIELDS,
    CASE_STATUSES,
    DEFAULT_LIMIT,
    MAX_LIMIT,
    CaseCreate,
    CaseListParams,
    CaseListResponse,
    CaseRead,
    CaseShort,
    CaseUpdate,
)
from app.services import case_service

router = APIRouter(prefix="/cases", tags=["probate-cases"])

# Сессия БД на время запроса: открывается зависимостью, закрывается после ответа
DbSession = Annotated[AsyncSession, Depends(get_db)]


@router.get("", response_model=CaseListResponse, summary="Список наследственных дел")
async def list_cases(
    db: DbSession,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
    opened_flag: Annotated[bool | None, Query()] = None,
    search: Annotated[str | None, Query()] = None,
    deceased: Annotated[str | None, Query()] = None,
    number: Annotated[str | None, Query()] = None,
    opened_year: Annotated[int | None, Query(ge=1900, le=2100)] = None,
    closed_year: Annotated[int | None, Query(ge=1900, le=2100)] = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    hide_transferred: Annotated[bool, Query()] = False,
    sort: Annotated[str, Query()] = "number",
    order: Annotated[str, Query()] = "asc",
) -> CaseListResponse:
    """Порция дел с общим числом: фильтры панели, поиск и сортировка.

    Умолчания API прежние — по номеру по возрастанию: страница списка
    передаёт свои значения явно (номер по убыванию). Неизвестные значения
    ``status``/``sort``/``order`` заменяются умолчаниями, а не дают 422:
    так правленый адрес страницы не ломает список.
    """
    params = CaseListParams(
        limit=limit,
        offset=offset,
        opened_flag=opened_flag,
        search=search,
        deceased=deceased,
        case_number=number,
        opened_year=opened_year,
        closed_year=closed_year,
        status=status_filter if status_filter in CASE_STATUSES else None,
        hide_transferred=hide_transferred,
        sort_by=sort if sort in CASE_SORT_FIELDS else "number",
        sort_dir=order if order in ("asc", "desc") else "asc",
    )
    items, total = await case_service.list_cases(db, params)
    return CaseListResponse(
        items=[CaseShort.model_validate(item) for item in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.post(
    "",
    response_model=CaseRead,
    status_code=status.HTTP_201_CREATED,
    summary="Зарегистрировать дело",
)
async def create_case(payload: CaseCreate, db: DbSession, user: CurrentUser) -> CaseRead:
    """Создаёт дело; дубликат номера — 409 CASE_NUMBER_DUPLICATE."""
    case = await case_service.create_case(db, payload)
    return CaseRead.model_validate(case)


@router.get("/{case_id}", response_model=CaseRead, summary="Карточка дела")
async def get_case(case_id: int, db: DbSession, user: CurrentUser) -> CaseRead:
    """Карточка дела целиком; нет дела — 404 CASE_NOT_FOUND."""
    case = await case_service.get_case(db, case_id)
    return CaseRead.model_validate(case)


@router.patch("/{case_id}", response_model=CaseRead, summary="Изменить дело")
async def update_case(
    case_id: int, payload: CaseUpdate, db: DbSession, user: CurrentUser
) -> CaseRead:
    """Частичное обновление: null в переданном поле очищает его."""
    case = await case_service.update_case(db, case_id, payload)
    return CaseRead.model_validate(case)


@router.delete(
    "/{case_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Удалить дело",
)
async def delete_case(case_id: int, db: DbSession, user: CurrentUser) -> Response:
    """Физическое удаление: 204 без тела; нет дела — 404 CASE_NOT_FOUND."""
    await case_service.delete_case(db, case_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
