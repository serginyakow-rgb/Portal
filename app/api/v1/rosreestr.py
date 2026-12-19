"""JSON-API раздела «Ответы из Росреестра».

Префикс задаётся при подключении в app/main.py: ``/api/v1`` + ``/rosreestr``.
Роутер разбирает параметры, зовёт сервисы и отдаёт схемы Pydantic; ошибки
404/400 поднимает сервис, единый формат ``{"detail", "code"}`` собирает
обработчик из app/core/errors.py. Доступ — только авторизованным
сотрудникам: каждый эндпоинт объявляет CurrentUser.
"""
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.rosreestr_rules import FILTER_DOCUMENT_TYPES, filter_doc_type
from app.core.database import get_db
from app.core.errors import RosreestrNotFound
from app.models.rosreestr import RosreestrResponse
from app.modules.auth.dependencies import CurrentUser
from app.repositories import rosreestr_repository as repository
from app.schemas.rosreestr import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    RESPONSE_STATUSES,
    RosreestrAutolinkResult,
    RosreestrLinkRequest,
    RosreestrListParams,
    RosreestrListResponse,
    RosreestrResponseRead,
    RosreestrResponseShort,
    RosreestrSyncResult,
)
from app.services import rosreestr_link_service, rosreestr_response_service

router = APIRouter(prefix="/rosreestr", tags=["rosreestr"])

# Сессия БД на время запроса
DbSession = Annotated[AsyncSession, Depends(get_db)]


def _short(
    response: RosreestrResponse, case_numbers: dict[int, str]
) -> RosreestrResponseShort:
    """Строка списка с номером связанного дела."""
    item = RosreestrResponseShort.model_validate(response)
    return item.model_copy(
        update={
            "case_number": case_numbers.get(response.case_id)
            if response.case_id is not None
            else None
        }
    )


async def _read(db: AsyncSession, response_id: int) -> RosreestrResponseRead:
    """Карточка ответа с объектами недвижимости."""
    response, properties = await rosreestr_response_service.get_details(
        db, response_id
    )
    numbers = await repository.case_numbers(
        db, [response.case_id] if response.case_id is not None else []
    )
    base = RosreestrResponseShort.model_validate(response)
    data = base.model_dump(exclude={"case_number"})
    return RosreestrResponseRead(
        **data,
        subject=response.subject,
        sender=response.sender,
        root_tag=response.root_tag,
        created_at=response.created_at,
        properties=properties,
        case_number=numbers.get(response.case_id)
        if response.case_id is not None
        else None,
    )


@router.get("", response_model=RosreestrListResponse, summary="Список ответов")
async def list_responses(
    db: DbSession,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
    doc_type: Annotated[str | None, Query()] = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    search: Annotated[str | None, Query()] = None,
) -> RosreestrListResponse:
    """Порция ответов с фильтрами типа, статуса и поиском.

    Неизвестные ``doc_type``/``status`` (правленый адрес) заменяются
    умолчаниями, как в реестре наследственных дел. Оба внутренних ключа
    «Выписки после регистрации» («Выписка после регистрации» и
    «Выписка после регистрации:») дают один пункт фильтра и возвращают
    документы обоих форматов; в строках ответа ``doc_type`` остаётся
    внутренним ключом.
    """
    visible_doc_type = filter_doc_type(doc_type)
    params = RosreestrListParams(
        limit=limit,
        offset=offset,
        doc_type=visible_doc_type
        if visible_doc_type in FILTER_DOCUMENT_TYPES
        else None,
        status=status_filter if status_filter in RESPONSE_STATUSES else None,
        search=search,
    )
    items, total, numbers = await rosreestr_response_service.list_responses(
        db, params
    )
    return RosreestrListResponse(
        items=[_short(item, numbers) for item in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.post("/sync", response_model=RosreestrSyncResult, summary="Проверить почту")
async def sync_mailbox(db: DbSession, user: CurrentUser) -> RosreestrSyncResult:
    """Читает непрочитанные письма и импортирует вложения Росреестра."""
    return await rosreestr_response_service.sync_mailbox(db)


@router.post(
    "/autolink",
    response_model=RosreestrAutolinkResult,
    summary="Автопривязка ответов",
)
async def autolink(db: DbSession, user: CurrentUser) -> RosreestrAutolinkResult:
    """Пробует связать все несвязанные ответы с делами по ФИО и кадастру."""
    return await rosreestr_link_service.autolink_all(db)


@router.get(
    "/{response_id}", response_model=RosreestrResponseRead, summary="Карточка ответа"
)
async def get_response(
    response_id: int, db: DbSession, user: CurrentUser
) -> RosreestrResponseRead:
    """Карточка ответа; неизвестный id — 404 ROSREESTR_NOT_FOUND."""
    return await _read(db, response_id)


@router.post(
    "/{response_id}/link",
    response_model=RosreestrResponseRead,
    summary="Связать ответ с делом",
)
async def link_response(
    response_id: int,
    payload: RosreestrLinkRequest,
    db: DbSession,
    user: CurrentUser,
) -> RosreestrResponseRead:
    """Ручная привязка к делу; объекты ответа переносятся в properties."""
    response = await rosreestr_response_service.get_response(db, response_id)
    await rosreestr_link_service.link_manual(db, response, payload.case_id)
    return await _read(db, response_id)


@router.post(
    "/{response_id}/unlink",
    response_model=RosreestrResponseRead,
    summary="Отвязать ответ от дела",
)
async def unlink_response(
    response_id: int, db: DbSession, user: CurrentUser
) -> RosreestrResponseRead:
    """Удаляет объекты, созданные ответом; сохранённый архив остаётся."""
    response = await rosreestr_response_service.get_response(db, response_id)
    await rosreestr_link_service.unlink_response(db, response)
    return await _read(db, response_id)


@router.delete(
    "/{response_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    summary="Удалить ответ",
)
async def delete_response(
    response_id: int, db: DbSession, user: CurrentUser
) -> Response:
    """Удаляет запись ответа и сохранённый архив.

    Объекты недвижимости, созданные ответом, остаются в деле: у них
    очищается ссылка на источник. Неизвестный id — 404 ROSREESTR_NOT_FOUND.
    """
    await rosreestr_response_service.delete_response(db, response_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{response_id}/download", summary="Скачать архив ответа")
async def download_response(
    response_id: int, db: DbSession, user: CurrentUser
) -> FileResponse:
    """Отдаёт сохранённый ZIP/XML под коротким именем; если файла нет — 404.

    Имя — то же, что в карточке (поле «Имя файла») и в папке наследственного
    дела: ``<тип>_<дата>_<объект>_<улица>, <дом>-<квартира>.zip``. Заголовок
    карточки и список остаются на ``display_name``, ``file_name`` в базе —
    имя, сохранённое при импорте.
    """
    response = await rosreestr_response_service.get_response(db, response_id)
    path = rosreestr_response_service.file_path(response)
    if path is None:
        raise RosreestrNotFound("Файл ответа не найден: возможно, он удалён")
    media_type = (
        "application/zip"
        if path.suffix.lower() == ".zip"
        else "application/xml"
    )
    filename = await rosreestr_response_service.shown_file_name(response)
    return FileResponse(path, media_type=media_type, filename=filename)
