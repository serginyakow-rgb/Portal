"""HTML-раздел «Ответы из Росреестра»: список, карточка и действия.

Страницы наследуют портальный base.html и работают на тех же сервисах, что
JSON-API. Браузерные формы умеют только GET и POST, поэтому проверка почты,
загрузка ZIP/XML, связывание и отвязка — POST-маршруты с редиректом (PRG):
итог приходит в адресе страницы, как статусы раздела настроек.

Раздел открыт только сотрудникам: каждый маршрут объявляет CurrentUser,
поэтому анонимный запрос обработчик 401 уводит на страницу входа.
"""
import asyncio
import math
from typing import Annotated, Any
from urllib.parse import quote, urlencode

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.mail_receiver import MAX_ATTACHMENT_BYTES
from app.adapters.rosreestr_rules import (
    DISPLAY_TITLES,
    FILTER_DOCUMENT_TYPES,
    filter_doc_type,
)
from app.core.database import get_db
from app.core.errors import RosreestrLinkError, RosreestrNotFound
from app.core.templating import render
from app.models.rosreestr import RosreestrResponse
from app.modules.auth.dependencies import CurrentUser
from app.modules.auth.models import User
from app.repositories import case_repository
from app.schemas.rosreestr import (
    LINK_SOURCE_LABELS,
    RESPONSE_STATUSES,
    ROSREESTR_SORT_FIELDS,
    RosreestrListParams,
)
from app.services import (
    file_preview,
    rosreestr_link_service,
    rosreestr_response_service,
)

router = APIRouter(tags=["rosreestr-web"])

# Значение active_menu для подсветки пункта «Ответы из Росреестра»
MENU_ROSREESTR = "rosreestr"

# Столько ответов показывается на странице списка
PAGE_SIZE = 15

DbSession = Annotated[AsyncSession, Depends(get_db)]


def _page_number(value: str) -> int:
    """Номер страницы из адреса: пустое и некорректное значение — первая."""
    cleaned = (value or "").strip()
    if not cleaned.isdigit():
        return 1
    return max(1, int(cleaned))


def _int_param(value: str | None) -> int:
    """Число из адреса; пустое или мусорное значение считается нулём."""
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _render_list(
    request: Request,
    user: User,
    *,
    items: list[RosreestrResponse],
    total: int,
    page: int,
    pages: int,
    params: RosreestrListParams,
    numbers: dict[int, str],
    preview_files: dict[int, list[tuple[str, str]]],
    sync_result: dict[str, Any] | None = None,
    upload_result: dict[str, Any] | None = None,
    deleted: bool = False,
    error: str | None = None,
) -> HTMLResponse:
    """Страница списка: фильтры, таблица и итоги действий."""
    return render(
        request,
        "rosreestr/list.html",
        user=user,
        active_menu=MENU_ROSREESTR,
        items=items,
        total=total,
        page=page,
        pages=pages,
        filters={
            "doc_type": params.doc_type or "",
            "status": params.status or "",
            "search": params.search or "",
            "limit": params.limit,
            "sort": params.sort_by,
            "order": params.sort_dir,
        },
        numbers=numbers,
        preview_files=preview_files,
        list_query=_list_query(params),
        sort_links={
            "received": _sort_link(params, "received"),
            "document": _sort_link(params, "document"),
        },
        doc_types=FILTER_DOCUMENT_TYPES,
        display_titles=DISPLAY_TITLES,
        link_sources=LINK_SOURCE_LABELS,
        sync_result=sync_result,
        upload_result=upload_result,
        deleted=deleted,
        error=error,
    )


@router.get("/rosreestr/", response_class=HTMLResponse)
async def rosreestr_list(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    page: str = "",
    doc_type: str = "",
    status_value: Annotated[str, Query(alias="status")] = "",
    search: str = "",
    sort: str = "received",
    order: str = "desc",
    synced: str = "",
    deleted: str = "",
    scanned: str = "",
    added: str = "",
    skipped: str = "",
    linked: str = "",
    errors: str = "",
    uploaded: str = "",
    error: str | None = None,
) -> HTMLResponse:
    """Список ответов: фильтры типа и статуса, поиск, сортировка и пагинация.

    Параметры ``synced``/``uploaded`` приходят после POST-действий и
    показывают строку итога; значения читаются строкой, потому что пустые
    поля адреса не должны давать 422. ``sort``/``order`` — сортируемые
    столбцы («received» — «Получено», «document» — «Дата и документ»)
    и направление; неизвестные значения (правленый адрес) заменяются
    умолчаниями: «Получено» по убыванию — свежие ответы сверху, как
    в реестре наследственных дел. Оба внутренних ключа «Выписки после
    регистрации» (в том числе старые ссылки с «:») сводятся к одному пункту
    фильтра и показывают документы обоих форматов.
    """
    page_number = _page_number(page)
    sort_by = sort if sort in ROSREESTR_SORT_FIELDS else "received"
    sort_dir = order if order in ("asc", "desc") else "desc"
    visible_doc_type = filter_doc_type(doc_type)
    params = RosreestrListParams(
        limit=PAGE_SIZE,
        offset=(page_number - 1) * PAGE_SIZE,
        doc_type=visible_doc_type
        if visible_doc_type in FILTER_DOCUMENT_TYPES
        else None,
        status=status_value if status_value in RESPONSE_STATUSES else None,
        search=search,
        sort_by=sort_by,
        sort_dir=sort_dir,
    )
    items, total, numbers = await rosreestr_response_service.list_responses(
        db, params
    )
    preview_files = await asyncio.to_thread(
        rosreestr_response_service.preview_files, items
    )
    pages = max(1, math.ceil(total / PAGE_SIZE))
    sync_result = (
        {
            "scanned": _int_param(scanned),
            "added": _int_param(added),
            "skipped": _int_param(skipped),
            "linked": _int_param(linked),
            "errors": _int_param(errors),
        }
        if synced
        else None
    )
    upload_result = (
        {
            "added": _int_param(added),
            "skipped": _int_param(skipped),
            "linked": _int_param(linked),
            "errors": _int_param(errors),
        }
        if uploaded
        else None
    )
    return _render_list(
        request,
        user,
        items=items,
        total=total,
        page=page_number,
        pages=pages,
        params=params,
        numbers=numbers,
        preview_files=preview_files,
        sync_result=sync_result,
        upload_result=upload_result,
        deleted=bool(deleted),
        error=error,
    )


@router.post("/rosreestr/sync", response_class=HTMLResponse)
async def rosreestr_sync(db: DbSession, user: CurrentUser) -> RedirectResponse:
    """Проверяет почту и возвращает список с итогом импорта.

    Если импорт ответов уже идёт (почту проверяет планировщик или кнопка
    в соседней вкладке, либо файлы загружает «Загрузить ZIP»), второй проход
    не начинается: раздел показывает сообщение «Проверка почты уже идёт»
    вместо итога.
    """
    result = await rosreestr_response_service.sync_mailbox(db)
    if result.busy:
        return RedirectResponse(
            "/rosreestr/?"
            + urlencode({"error": rosreestr_response_service.MAIL_SYNC_BUSY_MESSAGE}),
            status_code=status.HTTP_303_SEE_OTHER,
        )
    query = {
        "synced": "1",
        "scanned": result.scanned,
        "added": result.added,
        "skipped": result.skipped,
        "linked": result.linked,
        "errors": len(result.errors),
    }
    if result.errors:
        query["error"] = result.errors[0][:300]
    return RedirectResponse(
        f"/rosreestr/?{urlencode(query)}", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post("/rosreestr/upload", response_class=HTMLResponse)
async def rosreestr_upload(
    db: DbSession,
    user: CurrentUser,
    files: Annotated[list[UploadFile] | None, File()] = None,
) -> RedirectResponse:
    """Принимает выбранные ZIP/XML и обрабатывает их как вложения писем.

    Кнопка «Загрузить ZIP» в списке открывает окно выбора файлов (кнопка —
    это ``label`` скрытого поля), а выбор файлов отправляет форму сам
    (``data-autosubmit`` в ``app.js``). Дальше файлы идут тем же путём,
    что документы из почты: разбор XML, сохранение архива, запись ответа
    и автопривязка к делу — это делает
    ``rosreestr_response_service.import_files``. Размер и расширения
    проверяет сервис, здесь — только чтение байтов с пределом, чтобы
    перевес было видно до памяти.

    Импорт ответов идёт одним проходом на всю базу: если в этот момент уже
    проверяется почта или загружаются другие файлы (замок занят), выбранные
    файлы не обрабатываются — редирект с баннером «Загрузка файлов уже идёт».
    """
    chosen: list[tuple[str, bytes]] = []
    for item in files or []:
        if not item.filename:
            continue
        # Читаем на байт больше предела: так сервис увидит перевес размера
        data = await item.read(MAX_ATTACHMENT_BYTES + 1)
        chosen.append((item.filename, data))
    if not chosen:
        return RedirectResponse(
            f"/rosreestr/?error={quote('Файлы не выбраны')}",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    result = await rosreestr_response_service.import_files(db, chosen)
    if result.busy:
        return RedirectResponse(
            "/rosreestr/?"
            + urlencode({"error": rosreestr_response_service.UPLOAD_BUSY_MESSAGE}),
            status_code=status.HTTP_303_SEE_OTHER,
        )
    query: dict[str, Any] = {
        "uploaded": "1",
        "added": result.added,
        "skipped": result.skipped,
        "linked": result.linked,
        "errors": len(result.errors),
    }
    if result.errors:
        query["error"] = result.errors[0][:300]
    return RedirectResponse(
        f"/rosreestr/?{urlencode(query)}", status_code=status.HTTP_303_SEE_OTHER
    )


def _render_not_found(request: Request, user: User) -> HTMLResponse:
    """Страница «Ответ не найден» — 404 в каркасе портала."""
    return render(
        request,
        "rosreestr/not_found.html",
        user=user,
        active_menu=MENU_ROSREESTR,
        status_code=status.HTTP_404_NOT_FOUND,
    )


def _redirect_detail(response_id: int, query: str) -> RedirectResponse:
    """Возвращает на карточку ответа с итогом действия."""
    return RedirectResponse(
        f"/rosreestr/{response_id}?{query}", status_code=status.HTTP_303_SEE_OTHER
    )


@router.get("/rosreestr/{response_id:int}", response_class=HTMLResponse)
async def rosreestr_detail(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    response_id: int,
    linked: str = "",
    unlinked: str = "",
    removed: str = "",
    file_copied: str = "",
    file_error: str | None = None,
    error: str | None = None,
) -> HTMLResponse:
    """Карточка ответа: реквизиты, объекты, привязка и кандидаты по ФИО."""
    try:
        response, properties = await rosreestr_response_service.get_details(
            db, response_id
        )
    except RosreestrNotFound:
        return _render_not_found(request, user)
    case = (
        await case_repository.get_case(db, response.case_id)
        if response.case_id is not None
        else None
    )
    candidates = (
        await rosreestr_link_service.candidate_cases(db, response)
        if response.case_id is None
        else []
    )
    # Поле «Имя файла» показывает то же имя, под которым архив скачивается
    # и ложится в папку дела; в базе остаётся имя, сохранённое при импорте
    file_name_shown = await rosreestr_response_service.shown_file_name(response)
    # PDF архива для кнопки «Просмотр документа»: пусто — файла нет или в нём
    # нет PDF (кнопка не показывается), один пункт — кнопка открывает файл
    # сразу, несколько — окно со списком PDF; оглавление читается в потоке
    archive_path = rosreestr_response_service.file_path(response)
    preview_files = (
        await asyncio.to_thread(file_preview.pdf_links, archive_path)
        if archive_path is not None
        else []
    )
    return render(
        request,
        "rosreestr/detail.html",
        user=user,
        active_menu=MENU_ROSREESTR,
        response=response,
        properties=properties,
        case=case,
        candidates=candidates,
        file_name_shown=file_name_shown,
        preview_files=preview_files,
        display_titles=DISPLAY_TITLES,
        link_sources=LINK_SOURCE_LABELS,
        linked=bool(linked),
        unlinked=bool(unlinked),
        removed=_int_param(removed),
        file_copied=file_copied,
        file_error=file_error,
        error=error,
    )


@router.post("/rosreestr/{response_id:int}/link", response_class=HTMLResponse)
async def rosreestr_link(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    response_id: int,
    case_id: Annotated[str, Form()] = "",
    case_number: Annotated[str, Form()] = "",
) -> Response:
    """Ручная привязка: кнопка кандидата (case_id) или номер дела.

    Номер ищется в реестре целиком: так сотрудник может связать ответ с
    делом, которое не попало в подсказку по ФИО.
    """
    try:
        response = await rosreestr_response_service.get_response(db, response_id)
    except RosreestrNotFound:
        return _render_not_found(request, user)
    target_id = _int_param(case_id)
    if not target_id:
        number = case_number.strip()
        if not number:
            return _redirect_detail(
                response_id, f"error={quote('Укажите номер дела или выберите из списка')}"
            )
        case = await case_repository.get_case_by_number(db, number)
        if case is None:
            return _redirect_detail(
                response_id, f"error={quote(f'Дело № {number} не найдено')}"
            )
        target_id = case.id
    try:
        outcome = await rosreestr_link_service.link_manual(db, response, target_id)
    except RosreestrLinkError as exc:
        return _redirect_detail(response_id, f"error={quote(exc.detail)}")
    query: dict[str, str] = {"linked": "1"}
    if outcome.file_path is not None:
        query["file_copied"] = str(outcome.file_path)
    elif outcome.file_error:
        query["file_error"] = outcome.file_error
    return _redirect_detail(response_id, urlencode(query))


@router.post("/rosreestr/{response_id:int}/unlink", response_class=HTMLResponse)
async def rosreestr_unlink(
    db: DbSession, user: CurrentUser, response_id: int
) -> RedirectResponse:
    """Отвязка: удаляет созданные ответом объекты; архив остаётся у ответа."""
    try:
        response = await rosreestr_response_service.get_response(db, response_id)
    except RosreestrNotFound:
        return RedirectResponse("/rosreestr/", status_code=status.HTTP_303_SEE_OTHER)
    removed = await rosreestr_link_service.unlink_response(db, response)
    return _redirect_detail(response_id, f"unlinked=1&removed={removed}")


@router.post("/rosreestr/{response_id:int}/delete", response_class=HTMLResponse)
async def rosreestr_delete(
    db: DbSession, user: CurrentUser, response_id: int
) -> RedirectResponse:
    """Удаляет ответ и его архив и возвращает список с итогом.

    Повторная отправка формы (ответ уже удалён) ошибкой не считается:
    результат для сотрудника тот же — записи больше нет.
    """
    try:
        await rosreestr_response_service.delete_response(db, response_id)
    except RosreestrNotFound:
        pass
    return RedirectResponse(
        "/rosreestr/?deleted=1", status_code=status.HTTP_303_SEE_OTHER
    )


@router.get("/rosreestr/{response_id:int}/download")
async def rosreestr_download(
    db: DbSession, user: CurrentUser, response_id: int
) -> Response:
    """Отдаёт сохранённый ZIP/XML под коротким именем файла.

    Имя — то же, что в карточке (поле «Имя файла») и в папке наследственного
    дела: ``<тип>_<дата>_<объект>_<улица>, <дом>-<квартира>.zip``, а заголовок
    карточки и список остаются на ``display_name``. Удалённый файл — сообщение
    в карточке.
    """
    try:
        response = await rosreestr_response_service.get_response(db, response_id)
    except RosreestrNotFound:
        return RedirectResponse("/rosreestr/", status_code=status.HTTP_303_SEE_OTHER)
    path = rosreestr_response_service.file_path(response)
    if path is None:
        return _redirect_detail(
            response_id,
            f"error={quote('Файл ответа не найден: возможно, он удалён')}",
        )
    media_type = (
        "application/zip"
        if path.suffix.lower() == ".zip"
        else "application/xml"
    )
    filename = await rosreestr_response_service.shown_file_name(response)
    return FileResponse(path, media_type=media_type, filename=filename)


def _list_query(params: RosreestrListParams, **overrides: Any) -> str:
    """Строка фильтров и сортировки списка без номера страницы.

    ``overrides`` заменяет отдельные значения: ссылка заголовка сортируемого
    столбца меняет столбец и направление, не теряя фильтров.
    """
    values: dict[str, Any] = {
        "doc_type": params.doc_type or "",
        "status": params.status or "",
        "search": params.search or "",
        "sort": params.sort_by,
        "order": params.sort_dir,
    }
    values.update(overrides)
    return urlencode({key: value for key, value in values.items() if value})


def _sort_link(params: RosreestrListParams, field: str) -> str:
    """Адрес сортировки по столбцу: повторный клик меняет направление.

    Активный столбец переворачивает порядок (``desc`` ↔ ``asc``); клик
    по неактивному включает его по убыванию — «свежие сверху», как
    у номера дела в реестре наследственных дел (оба столбца — даты).
    """
    if params.sort_by == field:
        next_order = "asc" if params.sort_dir == "desc" else "desc"
    else:
        next_order = "desc"
    return f"/rosreestr/?{_list_query(params, sort=field, order=next_order)}"
