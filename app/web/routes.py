"""HTML-раздел «Нотариальная контора» → «Наследственные дела».

Страницы наследуют портальный base.html и работают на тех же сервисах, что и
JSON-API: бизнес-логика не дублируется. Браузерные формы умеют только GET и
POST, поэтому правка и удаление — POST-маршруты (PATCH и DELETE остались
у API для JSON-клиентов).

Раздел открыт только сотрудникам: каждый маршрут объявляет CurrentUser, поэтому
анонимный запрос обработчик 401 портала (app/main.py) уводит на страницу входа.
Контекст шаблона собирает общий render() из app/core/templating.py: он же
добавляет профиль, роль и метку «Задачи» из request.state — без них base.html
прячет пункты «Мой профиль», «Настройки» и «Выйти».
"""
import asyncio
import math
from datetime import datetime
from typing import Annotated, Any
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Depends, Form, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.case_folder import (
    FolderError,
    build_folder_name,
    create_folder,
    open_folder,
)
from app.core.database import get_db
from app.core.errors import (
    AppError,
    CaseNotFound,
    CaseNumberDuplicate,
    CaseValidationError,
    RosreestrLinkError,
    RosreestrNotFound,
)
from app.core.rosreestr_xml import (
    XmlError,
    build_file_name,
    build_xml,
    create_xml_file,
)
from app.core.templating import render
from app.models.case import Case
from app.modules.auth.dependencies import CurrentUser
from app.modules.auth.models import User
from app.modules.inheritance_export import reader as inheritance_reader
from app.modules.inheritance_export import service as inheritance_export
from app.schemas.case import (
    CASE_SORT_FIELDS,
    CASE_STATUSES,
    CaseCreate,
    CaseListParams,
    CaseUpdate,
)
from app.services import case_service
from app.services import rosreestr_response_service
from app.services import rosreestr_tab_service

router = APIRouter(tags=["probate-cases-web"])

# Метка активного пункта левого меню (base.html)
MENU_PROBATE_CASES = "probate_cases"

# Столько дел показывается на странице списка
PAGE_SIZE = 20

# Границы года в панели фильтров — те же, что у CaseListParams (ge=1900, le=2100)
FILTER_MIN_YEAR = 1900
FILTER_MAX_YEAR = 2100

# Адрес экспорта дел из файла базы Access, выбранного в настройках
EXPORT_URL = "/cases/export"
# Раздел настроек, где выбирается файл данных для экспорта
SETTINGS_EXPORT_URL = "/settings/inheritance-cases"

# Поля формы дела: одинаковый набор у создания и правки. Порядок совпадает
# с порядком полей в шаблоне cases/form.html
FORM_FIELDS: tuple[str, ...] = (
    "case_number",
    "case_start_date",
    "case_end_date",
    "deceased_last_name",
    "deceased_first_name",
    "deceased_middle_name",
    "deceased_birth_date",
    "deceased_birth_place",
    "deceased_death_date",
    "death_act_number",
    "death_act_date",
    "death_act_authority",
    "deceased_last_address",
    "document_name",
    "document_number",
    "document_issued_by",
    "document_issue_date",
    "note",
)

# Подписи полей: сообщение проверки начинается с подписи поля
FIELD_LABELS: dict[str, str] = {
    "case_number": "Номер дела",
    "case_start_date": "Дата открытия",
    "case_end_date": "Дата окончания",
    "deceased_last_name": "Фамилия",
    "deceased_first_name": "Имя",
    "deceased_middle_name": "Отчество",
    "deceased_birth_date": "Дата рождения",
    "deceased_birth_place": "Место рождения",
    "deceased_death_date": "Дата смерти",
    "death_act_number": "Запись акта о смерти №",
    "death_act_date": "Дата записи акта",
    "death_act_authority": "Наименование ЗАГС",
    "deceased_last_address": "Адрес наследодателя",
    "document_name": "Тип документа",
    "document_number": "Серия и номер",
    "document_issued_by": "Кем выдан",
    "document_issue_date": "Дата выдачи",
    "note": "Примечание",
    "opened_flag": "Состояние дела",
    "is_transferred": "Передача дела",
}

# Сессия БД на время запроса
DbSession = Annotated[AsyncSession, Depends(get_db)]


def _validation_errors(exc: ValidationError) -> list[str]:
    """Сообщения проверки схемы — списком строк для формы."""
    messages: list[str] = []
    for error in exc.errors():
        message = str(error.get("msg", "Некорректные данные"))
        # Pydantic добавляет к ValueError префикс «Value error, »
        message = message.removeprefix("Value error, ")
        location = [str(part) for part in error.get("loc", ()) if isinstance(part, str)]
        label = FIELD_LABELS.get(location[0]) if location else None
        if label and not message.startswith(label):
            message = f"{label}: {message}"
        messages.append(message)
    return messages or ["Некорректные данные"]


def _date_value(value: Any) -> str:
    """Дата в виде YYYY-MM-DD для <input type="date">; нет даты — пусто."""
    return value.isoformat() if value else ""


def _filter_year(value: str) -> int | None:
    """Год из поля панели фильтров: пустое значение и мусор — «условие не задано».

    Поле года браузер отправляет всегда — в том числе пустым, когда сотрудник
    вводит текст в соседнее поле. Поэтому маршрут страницы принимает его
    строкой: иначе FastAPI ответил бы 422 JSON на ``opened_year=``.
    """
    cleaned = value.strip()
    if not cleaned.isdigit():
        return None
    year = int(cleaned)
    return year if FILTER_MIN_YEAR <= year <= FILTER_MAX_YEAR else None


def _export_year(value: str) -> int | None:
    """Год экспорта из поля формы: пустое значение и мусор — None.

    Границы те же, что у панели фильтров: год открытия дела в базе Access.
    """
    return _filter_year(value)


def _page_number(value: str) -> int:
    """Номер страницы из адреса: пустое и некорректное значение — первая."""
    cleaned = value.strip()
    if not cleaned.isdigit():
        return 1
    return max(1, int(cleaned))


def _empty_form() -> dict[str, Any]:
    """Пустая форма создания: все поля пусты, дело открыто и не передано."""
    form_data: dict[str, Any] = {field: "" for field in FORM_FIELDS}
    form_data["opened_flag"] = True
    form_data["is_transferred"] = False
    return form_data


def _form_from_case(case: Case) -> dict[str, Any]:
    """Значения формы правки из дела: даты — строкой, поля — как в БД."""
    return {
        "case_number": case.case_number,
        "case_start_date": _date_value(case.case_start_date),
        "case_end_date": _date_value(case.case_end_date),
        "deceased_last_name": case.deceased_last_name,
        "deceased_first_name": case.deceased_first_name,
        "deceased_middle_name": case.deceased_middle_name or "",
        "deceased_birth_date": _date_value(case.deceased_birth_date),
        "deceased_birth_place": case.deceased_birth_place or "",
        "deceased_death_date": _date_value(case.deceased_death_date),
        "death_act_number": case.death_act_number or "",
        "death_act_date": _date_value(case.death_act_date),
        "death_act_authority": case.death_act_authority or "",
        "deceased_last_address": case.deceased_last_address or "",
        "document_name": case.document_name or "",
        "document_number": case.document_number or "",
        "document_issued_by": case.document_issued_by or "",
        "document_issue_date": _date_value(case.document_issue_date),
        "note": case.note or "",
        "opened_flag": case.opened_flag,
        "is_transferred": case.is_transferred,
    }


def _render_form(
    request: Request,
    user: User,
    *,
    mode: str,
    form_data: dict[str, Any],
    errors: list[str] | None = None,
    case_id: int | None = None,
    status_code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    """Форма создания или правки; errors показываются над полями.

    ``mode`` — "create" или "edit": по нему шаблон выбирает заголовок и адрес
    отправки. Контекст собирает общий render(): профиль сотрудника и метка
    «Задачи» нужны левому меню на каждой странице раздела.
    """
    return render(
        request,
        "cases/form.html",
        user=user,
        active_menu=MENU_PROBATE_CASES,
        status_code=status_code,
        mode=mode,
        form_data=form_data,
        errors=errors or [],
        case_id=case_id,
    )


def _render_not_found(request: Request, user: User) -> HTMLResponse:
    """Страница «Дело не найдено» — 404 в каркасе портала."""
    return render(
        request,
        "cases/not_found.html",
        user=user,
        active_menu=MENU_PROBATE_CASES,
        status_code=status.HTTP_404_NOT_FOUND,
    )


@router.get("/cases/", response_class=HTMLResponse)
async def cases_list(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    page: str = "",
    deceased: str = "",
    number: str = "",
    opened_year: str = "",
    closed_year: str = "",
    status_value: Annotated[str, Query(alias="status")] = "",
    hide_transferred: bool = False,
    sort: str = "number",
    order: str = "desc",
) -> HTMLResponse:
    """Реестр дел: панель фильтров, сортировка по клику на заголовок, пагинация.

    Годы и номер страницы принимаются строкой: форма с ``data-autosubmit``
    отправляет все поля сразу, и пустые ``opened_year``/``closed_year``/``page``
    означают «условие не задано», а не ошибку проверки (см. _filter_year).
    Неизвестные значения ``status``/``sort``/``order`` (правленый адрес)
    заменяются умолчаниями: страница остаётся рабочей. Параметр назван
    ``status_value``, потому что имя ``status`` занято модулем FastAPI.
    """
    page_number = _page_number(page)
    sort_by = sort if sort in CASE_SORT_FIELDS else "number"
    sort_dir = order if order in ("asc", "desc") else "desc"
    params = CaseListParams(
        limit=PAGE_SIZE,
        offset=(page_number - 1) * PAGE_SIZE,
        deceased=deceased,
        case_number=number,
        opened_year=_filter_year(opened_year),
        closed_year=_filter_year(closed_year),
        status=status_value if status_value in CASE_STATUSES else None,
        hide_transferred=hide_transferred,
        sort_by=sort_by,
        sort_dir=sort_dir,
    )
    items, total = await case_service.list_cases(db, params)
    pages = max(1, math.ceil(total / PAGE_SIZE))

    # Общие параметры списка: их несут и пагинация, и заголовки сортировки.
    # Пустые значения в адрес не попадают — ссылки остаются короткими
    def list_query(**overrides: Any) -> str:
        """Строка запроса списка (без page) с заменой перечисленных параметров."""
        values: dict[str, Any] = {
            "deceased": params.deceased or "",
            "number": params.case_number or "",
            "opened_year": params.opened_year or "",
            "closed_year": params.closed_year or "",
            "status": params.status or "",
            "hide_transferred": "1" if params.hide_transferred else "",
            "sort": params.sort_by,
            "order": params.sort_dir,
        }
        values.update(overrides)
        return urlencode(
            {key: value for key, value in values.items() if value not in ("", None)}
        )

    def sort_link(field: str) -> str:
        """Адрес сортировки по столбцу: повторный клик меняет направление."""
        if params.sort_by == field:
            next_order = "asc" if params.sort_dir == "desc" else "desc"
        else:
            # Номер по умолчанию — по убыванию (свежие дела сверху), ФИО — по возрастанию
            next_order = "asc" if field == "fio" else "desc"
        return f"/cases/?{list_query(sort=field, order=next_order)}"

    return render(
        request,
        "cases/list.html",
        user=user,
        active_menu=MENU_PROBATE_CASES,
        items=items,
        total=total,
        page=page_number,
        pages=pages,
        list_query=list_query(),
        sort_links={"fio": sort_link("fio"), "number": sort_link("number")},
        filters={
            "deceased": params.deceased or "",
            "number": params.case_number or "",
            "opened_year": params.opened_year,
            "closed_year": params.closed_year,
            "status": params.status,
            "hide_transferred": params.hide_transferred,
            "sort": params.sort_by,
            "order": params.sort_dir,
        },
    )


@router.get("/cases/new", response_class=HTMLResponse)
async def cases_new(request: Request, user: CurrentUser) -> HTMLResponse:
    """Форма создания дела."""
    return _render_form(request, user, mode="create", form_data=_empty_form())


@router.post("/cases/", response_class=HTMLResponse)
async def cases_create(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    case_number: Annotated[str, Form()] = "",
    case_start_date: Annotated[str, Form()] = "",
    case_end_date: Annotated[str, Form()] = "",
    deceased_last_name: Annotated[str, Form()] = "",
    deceased_first_name: Annotated[str, Form()] = "",
    deceased_middle_name: Annotated[str, Form()] = "",
    deceased_birth_date: Annotated[str, Form()] = "",
    deceased_birth_place: Annotated[str, Form()] = "",
    deceased_death_date: Annotated[str, Form()] = "",
    death_act_number: Annotated[str, Form()] = "",
    death_act_date: Annotated[str, Form()] = "",
    death_act_authority: Annotated[str, Form()] = "",
    deceased_last_address: Annotated[str, Form()] = "",
    document_name: Annotated[str, Form()] = "",
    document_number: Annotated[str, Form()] = "",
    document_issued_by: Annotated[str, Form()] = "",
    document_issue_date: Annotated[str, Form()] = "",
    note: Annotated[str, Form()] = "",
    opened_flag: Annotated[str, Form()] = "",
    opened_present: Annotated[str, Form()] = "",
    is_transferred: Annotated[str, Form()] = "",
) -> Response:
    """Создаёт дело из формы; ошибки проверки показываются на той же странице.

    Возврат аннотирован базовым Response: успех — редирект 303, ошибка —
    страница формы 200, поэтому конкретный тип ответа заранее неизвестен.

    Чекбокс «Дело открыто» браузер не отправляет, когда он снят, поэтому
    рядом лежит скрытое поле opened_present: по нему видно, что статус
    пришёл из формы, а не остался по умолчанию. У «Дело передано» скрытого
    поля нет: снятый чекбокс и есть значение False.
    """
    form_data: dict[str, Any] = {
        "case_number": case_number,
        "case_start_date": case_start_date,
        "case_end_date": case_end_date,
        "deceased_last_name": deceased_last_name,
        "deceased_first_name": deceased_first_name,
        "deceased_middle_name": deceased_middle_name,
        "deceased_birth_date": deceased_birth_date,
        "deceased_birth_place": deceased_birth_place,
        "deceased_death_date": deceased_death_date,
        "death_act_number": death_act_number,
        "death_act_date": death_act_date,
        "death_act_authority": death_act_authority,
        "deceased_last_address": deceased_last_address,
        "document_name": document_name,
        "document_number": document_number,
        "document_issued_by": document_issued_by,
        "document_issue_date": document_issue_date,
        "note": note,
        "opened_flag": True if not opened_present else bool(opened_flag),
        "is_transferred": bool(is_transferred),
    }
    try:
        case = await case_service.create_case(db, CaseCreate(**form_data))
    except CaseNumberDuplicate as exc:
        return _render_form(
            request, user, mode="create", form_data=form_data, errors=[exc.detail]
        )
    except ValidationError as exc:
        return _render_form(
            request,
            user,
            mode="create",
            form_data=form_data,
            errors=_validation_errors(exc),
        )
    except AppError as exc:
        errors = exc.errors or [exc.detail]
        return _render_form(
            request, user, mode="create", form_data=form_data, errors=errors
        )
    return RedirectResponse(f"/cases/{case.id}", status_code=status.HTTP_303_SEE_OTHER)


def _render_export(
    request: Request,
    user: User,
    *,
    year: str,
    file_status: inheritance_export.InheritanceExportStatus,
    read_result: inheritance_reader.ReadResult | None = None,
    result: case_service.ImportResult | None = None,
    source: inheritance_export.SourceFile | None = None,
    error: str | None = None,
) -> HTMLResponse:
    """Страница «Импорт»: год, состояние источников и итог переноса.

    ``year`` — значение поля года (строка: после ошибки в нём остаётся
    введённое нотариусом), ``read_result`` и ``result`` — итоги разбора
    файла и записи в реестр, ``source`` — из какого файла читали дела,
    ``error`` — причина отказа.
    """
    return render(
        request,
        "cases/export.html",
        user=user,
        active_menu=MENU_PROBATE_CASES,
        export_url=EXPORT_URL,
        settings_url=SETTINGS_EXPORT_URL,
        year=year,
        file_status=file_status,
        read_result=read_result,
        result=result,
        source=source,
        error=error,
    )


@router.get(EXPORT_URL, response_class=HTMLResponse)
async def cases_export_page(
    request: Request, user: CurrentUser, year: str = ""
) -> HTMLResponse:
    """Импорт наследственных дел: выбор года переноса из базы Access.

    Дела берутся из файла по пути, сохранённому в разделе «Настройки» →
    «Наследственные дела»; если файл недоступен — из резервной копии.
    Сама страница только спрашивает год.
    """
    file_status = await run_in_threadpool(inheritance_export.get_status)
    return _render_export(
        request,
        user,
        year=year.strip() or str(datetime.now().year),
        file_status=file_status,
    )


@router.post(EXPORT_URL, response_class=HTMLResponse)
async def cases_export_run(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    year: Annotated[str, Form()] = "",
) -> HTMLResponse:
    """Копирует в реестр дела выбранного года из базы Access.

    Источник — файл по сохранённому в настройках пути; если он недоступен,
    берётся резервная копия. Уже скопированные дела (совпали номер и ФИО
    наследодателя) пропускаются: повторный импорт того же года новых строк
    не добавляет. Разбор файла блокирующий, поэтому идёт в пуле потоков —
    портал продолжает отвечать.
    """
    file_status = await run_in_threadpool(inheritance_export.get_status)
    year_value = _export_year(year)
    if year_value is None:
        return _render_export(
            request,
            user,
            year=year,
            file_status=file_status,
            error="Укажите год экспорта: от 1900 до 2100",
        )

    source = await run_in_threadpool(inheritance_export.resolve_source)
    if source is None:
        return _render_export(
            request,
            user,
            year=str(year_value),
            file_status=file_status,
            error=(
                "Файл данных для экспорта не загружен: укажите путь к базе Access "
                "(.mdb) в разделе «Настройки» → «Наследственные дела» "
                "или загрузите резервную копию"
            ),
        )

    try:
        read_result = await run_in_threadpool(
            inheritance_reader.read_cases, source.path, year_value
        )
    except inheritance_reader.MdbReadError as exc:
        return _render_export(
            request,
            user,
            year=str(year_value),
            file_status=file_status,
            source=source,
            error=str(exc),
        )

    try:
        result = await case_service.import_cases(db, read_result.cases)
    except CaseNumberDuplicate as exc:
        return _render_export(
            request,
            user,
            year=str(year_value),
            file_status=file_status,
            read_result=read_result,
            source=source,
            error=f"{exc.detail}: повторите экспорт — уже добавленные дела пропустятся",
        )
    return _render_export(
        request,
        user,
        year=str(year_value),
        file_status=file_status,
        read_result=read_result,
        result=result,
        source=source,
    )


@router.get("/cases/{case_id:int}", response_class=HTMLResponse)
async def cases_detail(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    case_id: int,
    tab: Annotated[str, Query()] = "details",
    folder_created: Annotated[int, Query()] = 0,
    folder_opened: Annotated[int, Query()] = 0,
    folder_error: Annotated[str | None, Query()] = None,
    xml_created: Annotated[str | None, Query()] = None,
    xml_error: Annotated[str | None, Query()] = None,
    person_rights_unlinked: Annotated[int, Query()] = 0,
    person_rights_attached: Annotated[int, Query()] = 0,
    property_deleted: Annotated[int, Query()] = 0,
    property_added: Annotated[int, Query()] = 0,
    document_attached: Annotated[int, Query()] = 0,
    rosreestr_error: Annotated[str | None, Query()] = None,
) -> HTMLResponse:
    """Карточка дела; неизвестный id — страница 404.

    ``:int`` в пути — не украшение: без конвертера любой сегмент (скажем,
    ``/cases/abc``) доходил бы до валидации и давал 422 «case_id», а не 404.
    Числовой конвертер отбрасывает такие адреса до проверки параметров.

    Вкладка приходит в адресе (``?tab=requests``), а не хранится в сессии:
    ссылку на «Запросы» можно переслать и открыть без скриптов. Неизвестное
    значение (опечатка в ссылке) показывает «Подробно» — карточка не должна
    выглядеть пустой из-за лишнего параметра.

    ``folder_*`` — итог кнопки «Создать»/«Открыть» папки дела: маршруты папки
    отвечают редиректом (PRG), а сообщение приходит в адресе — как статусы
    раздела настроек. Имя будущей папки и каталог из настроек нужны подсказке
    под полем, поэтому считаются здесь, а не в шаблоне.

    ``xml_created``/``xml_error`` — итог кнопки «Создать» в строке «Данные
    наследодателя в XML формате для запросов в Росреестр»: полный путь
    созданного файла или причина, по которой файл не записан.
    """
    try:
        case = await case_service.get_case(db, case_id)
    except CaseNotFound:
        return _render_not_found(request, user)
    tab_name = (
        "requests"
        if tab == "requests"
        else "rosreestr"
        if tab == "rosreestr"
        else "details"
    )
    folder_name = folder_name_error = None
    if tab_name == "requests":
        try:
            folder_name = build_folder_name(
                case.case_number,
                case.deceased_last_name,
                case.deceased_first_name,
                case.deceased_middle_name,
            )
        except FolderError as exc:
            folder_name_error = str(exc)
    # Вкладка «Росреестр»: три секции — справка о правах отдельного лица,
    # объекты с документами по каждому объекту и прочие документы дела.
    # Выборки — в rosreestr_tab_service; шаблон cases/rosreestr_tab.html.
    person_rights = None
    properties = []
    property_documents: dict[int, list] = {}
    other_documents = []
    attachable_documents = []
    unlinked_person_rights = []
    preview_urls = {}
    if tab_name == "rosreestr":
        person_rights = await rosreestr_tab_service.get_person_rights_for_case(
            db, case.id
        )
        properties = await rosreestr_response_service.list_properties(
            db, case.id
        )
        property_documents = await rosreestr_tab_service.list_property_documents(
            db, properties
        )
        other_documents = (
            await rosreestr_tab_service.get_other_documents_for_case(db, case.id)
        )
        attachable_documents = (
            await rosreestr_tab_service.list_attachable_documents(db, case.id)
        )
        if person_rights is None:
            unlinked_person_rights = (
                await rosreestr_tab_service.list_unlinked_person_rights(db)
            )
        # Ссылки просмотра PDF для всех показанных документов — те же кнопки,
        # что в списке «Ответы из Росреестра»; оглавление архивов читается
        # в рабочем потоке, один расчёт на страницу
        shown: dict[int, Any] = {}
        if person_rights is not None:
            shown[person_rights.id] = person_rights
        for items in (
            *property_documents.values(),
            other_documents,
            attachable_documents,
            unlinked_person_rights,
        ):
            for item in items:
                shown[item.id] = item
        preview_urls = await asyncio.to_thread(
            rosreestr_response_service.preview_links, list(shown.values())
        )
    return render(
        request,
        "cases/detail.html",
        user=user,
        active_menu=MENU_PROBATE_CASES,
        case=case,
        tab=tab_name,
        person_rights=person_rights,
        properties=properties,
        property_documents=property_documents,
        other_documents=other_documents,
        attachable_documents=attachable_documents,
        unlinked_person_rights=unlinked_person_rights,
        preview_urls=preview_urls,
        person_rights_unlinked=bool(person_rights_unlinked),
        person_rights_attached=bool(person_rights_attached),
        property_deleted=bool(property_deleted),
        property_added=bool(property_added),
        document_attached=bool(document_attached),
        rosreestr_error=rosreestr_error,
        folder_name=folder_name,
        folder_name_error=folder_name_error,
        folder_base=inheritance_export.get_default_directory(),
        folder_created=bool(folder_created),
        folder_opened=bool(folder_opened),
        folder_error=folder_error,
        xml_created=xml_created,
        xml_error=xml_error,
    )


@router.post("/cases/{case_id:int}/folder", response_class=HTMLResponse)
async def cases_create_folder(
    db: DbSession, user: CurrentUser, case_id: int
) -> RedirectResponse:
    """Создаёт папку дела на компьютере портала и запоминает полный путь.

    Папка строится в каталоге из настроек («Наследственные дела» →
    «Выбор папки») по правилу «НД год-номер Фамилия И.О.»; путь записывается
    в ``case_folder``. Диск — серверный: браузер папку создать не может.
    Итог — редирект на вкладку «Запросы» с сообщением или причиной ошибки.
    """
    try:
        case = await case_service.get_case(db, case_id)
    except CaseNotFound:
        return RedirectResponse("/cases/", status_code=status.HTTP_303_SEE_OTHER)

    try:
        name = build_folder_name(
            case.case_number,
            case.deceased_last_name,
            case.deceased_first_name,
            case.deceased_middle_name,
        )
        # mkdir блокирует поток: файловая операция уходит в threadpool
        created = await run_in_threadpool(
            create_folder, inheritance_export.get_default_directory(), name
        )
        await case_service.set_case_folder(db, case.id, str(created))
    except (FolderError, CaseValidationError) as exc:
        return _case_folder_redirect(case.id, f"folder_error={quote(str(exc))}")
    return _case_folder_redirect(case.id, "folder_created=1")


@router.post("/cases/{case_id:int}/folder/open", response_class=HTMLResponse)
async def cases_open_folder(
    db: DbSession, user: CurrentUser, case_id: int
) -> RedirectResponse:
    """Открывает папку дела в проводнике компьютера портала.

    Проводник открывает серверная часть (``os.startfile``), затем окно
    проводника поднимается поверх остальных окон: сервер — фоновый процесс,
    иначе Windows открывает папку под окном браузера. Браузер чужой проводник
    открыть не может. Папку, которую убрали или переместили, карточка покажет
    предупреждением, а не ошибкой 500.
    """
    try:
        case = await case_service.get_case(db, case_id)
    except CaseNotFound:
        return RedirectResponse("/cases/", status_code=status.HTTP_303_SEE_OTHER)
    try:
        await run_in_threadpool(open_folder, case.case_folder)
    except FolderError as exc:
        return _case_folder_redirect(case.id, f"folder_error={quote(str(exc))}")
    return _case_folder_redirect(case.id, "folder_opened=1")


@router.post("/cases/{case_id:int}/rosreestr-xml", response_class=HTMLResponse)
async def cases_create_rosreestr_xml(
    db: DbSession, user: CurrentUser, case_id: int
) -> RedirectResponse:
    """Пишет XML наследодателя для запросов в Росреестр в папку дела.

    Файл называется «Фамилия Имя Отчество.xml» и повторяет образец
    «образец.xml»: значения тегов берутся из карточки дела,
    пол выводится из ФИО, страна и тип документа — постоянные. Пишет файл
    серверная часть: браузер не может положить файл на диск компьютера
    портала. Итог — редирект на вкладку «Запросы» с путём созданного файла
    или причиной, по которой файл не записан.
    """
    try:
        case = await case_service.get_case(db, case_id)
    except CaseNotFound:
        return RedirectResponse("/cases/", status_code=status.HTTP_303_SEE_OTHER)
    try:
        file_name = build_file_name(case)
        xml_text = build_xml(case)
        # Запись файла блокирует поток: файловая операция уходит в threadpool
        created = await run_in_threadpool(
            create_xml_file, case.case_folder, file_name, xml_text
        )
    except XmlError as exc:
        return _case_folder_redirect(case.id, f"xml_error={quote(str(exc))}")
    return _case_folder_redirect(case.id, f"xml_created={quote(str(created))}")


def _case_folder_redirect(case_id: int, query: str) -> RedirectResponse:
    """Возвращает на вкладку «Запросы» с итогом действия с папкой или XML."""
    return RedirectResponse(
        f"/cases/{case_id}?tab=requests&{query}",
        status_code=status.HTTP_303_SEE_OTHER,
    )



@router.get("/cases/{case_id:int}/edit", response_class=HTMLResponse)
async def cases_edit(
    request: Request, db: DbSession, user: CurrentUser, case_id: int
) -> HTMLResponse:
    """Форма правки, заполненная текущими значениями дела."""
    try:
        case = await case_service.get_case(db, case_id)
    except CaseNotFound:
        return _render_not_found(request, user)
    return _render_form(
        request, user, mode="edit", form_data=_form_from_case(case), case_id=case.id
    )


@router.post("/cases/{case_id:int}/edit", response_class=HTMLResponse)
async def cases_update(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    case_id: int,
    case_number: Annotated[str, Form()] = "",
    case_start_date: Annotated[str, Form()] = "",
    case_end_date: Annotated[str, Form()] = "",
    deceased_last_name: Annotated[str, Form()] = "",
    deceased_first_name: Annotated[str, Form()] = "",
    deceased_middle_name: Annotated[str, Form()] = "",
    deceased_birth_date: Annotated[str, Form()] = "",
    deceased_birth_place: Annotated[str, Form()] = "",
    deceased_death_date: Annotated[str, Form()] = "",
    death_act_number: Annotated[str, Form()] = "",
    death_act_date: Annotated[str, Form()] = "",
    death_act_authority: Annotated[str, Form()] = "",
    deceased_last_address: Annotated[str, Form()] = "",
    document_name: Annotated[str, Form()] = "",
    document_number: Annotated[str, Form()] = "",
    document_issued_by: Annotated[str, Form()] = "",
    document_issue_date: Annotated[str, Form()] = "",
    note: Annotated[str, Form()] = "",
    opened_flag: Annotated[str, Form()] = "",
    opened_present: Annotated[str, Form()] = "",
    is_transferred: Annotated[str, Form()] = "",
) -> Response:
    """Сохраняет правку формы; успех — 303 на карточку дела."""
    form_data: dict[str, Any] = {
        "case_number": case_number,
        "case_start_date": case_start_date,
        "case_end_date": case_end_date,
        "deceased_last_name": deceased_last_name,
        "deceased_first_name": deceased_first_name,
        "deceased_middle_name": deceased_middle_name,
        "deceased_birth_date": deceased_birth_date,
        "deceased_birth_place": deceased_birth_place,
        "deceased_death_date": deceased_death_date,
        "death_act_number": death_act_number,
        "death_act_date": death_act_date,
        "death_act_authority": death_act_authority,
        "deceased_last_address": deceased_last_address,
        "document_name": document_name,
        "document_number": document_number,
        "document_issued_by": document_issued_by,
        "document_issue_date": document_issue_date,
        "note": note,
        "opened_flag": True if not opened_present else bool(opened_flag),
        "is_transferred": bool(is_transferred),
    }
    try:
        case = await case_service.update_case(db, case_id, CaseUpdate(**form_data))
    except CaseNotFound:
        return _render_not_found(request, user)
    except CaseNumberDuplicate as exc:
        return _render_form(
            request,
            user,
            mode="edit",
            form_data=form_data,
            errors=[exc.detail],
            case_id=case_id,
        )
    except ValidationError as exc:
        return _render_form(
            request,
            user,
            mode="edit",
            form_data=form_data,
            errors=_validation_errors(exc),
            case_id=case_id,
        )
    except AppError as exc:
        errors = exc.errors or [exc.detail]
        return _render_form(
            request,
            user,
            mode="edit",
            form_data=form_data,
            errors=errors,
            case_id=case_id,
        )
    return RedirectResponse(f"/cases/{case.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/cases/{case_id:int}/delete", response_class=HTMLResponse)
async def cases_delete(
    db: DbSession, user: CurrentUser, case_id: int
) -> RedirectResponse:
    """Удаляет дело и возвращает список; уже удалённое — тоже без ошибки.

    ``user`` в теле не нужен: доступ проверяет зависимость CurrentUser —
    без входа в портал до удаления дело не доходит.
    """
    try:
        await case_service.delete_case(db, case_id)
    except CaseNotFound:
        # Дело уже удалено (повторная отправка формы) — результат тот же
        pass
    return RedirectResponse("/cases/", status_code=status.HTTP_303_SEE_OTHER)


@router.post(
    "/cases/{case_id:int}/properties/{property_id:int}/delete",
    response_class=HTMLResponse,
)
async def cases_delete_property(
    db: DbSession, user: CurrentUser, case_id: int, property_id: int
) -> RedirectResponse:
    """Удаляет объект недвижимости из карточки дела безвозвратно.

    Строка ищется одновременно по id объекта и id дела: подменив адрес,
    нельзя удалить объект другого дела. Повторная отправка формы — тот же
    результат без ошибки. Прикреплённые к объекту документы удаляются
    каскадом (вместе с архивами) — это делает rosreestr_tab_service.
    """
    await rosreestr_tab_service.delete_property_with_documents(
        db, case_id, property_id
    )
    return RedirectResponse(
        f"/cases/{case_id}?tab=rosreestr",
        status_code=status.HTTP_303_SEE_OTHER,
    )


def _case_rosreestr_redirect(
    case_id: int, query: str = ""
) -> RedirectResponse:
    """Возвращает на вкладку «Росреестр» карточки дела (PRG)."""
    url = f"/cases/{case_id}?tab=rosreestr"
    return RedirectResponse(
        f"{url}&{query}" if query else url,
        status_code=status.HTTP_303_SEE_OTHER,
    )


def _form_int(value: str) -> int:
    """Число из поля формы; пустое или мусорное значение считается нулём."""
    try:
        return int((value or "").strip())
    except ValueError:
        return 0


@router.get("/cases/{case_id:int}/rosreestr", response_class=HTMLResponse)
async def cases_rosreestr_tab(
    request: Request, db: DbSession, user: CurrentUser, case_id: int
) -> Response:
    """Вкладка «Росреестр» карточки дела по отдельному адресу.

    Рендерит ту же карточку, что ``?tab=rosreestr``: заголовок дела и вкладки
    не дублируются в шаблоне.
    """
    return await cases_detail(request, db, user, case_id, tab="rosreestr")


@router.post(
    "/cases/{case_id:int}/rosreestr/unlink-person-rights",
    response_class=HTMLResponse,
)
async def cases_unlink_person_rights(
    db: DbSession, user: CurrentUser, case_id: int
) -> RedirectResponse:
    """Открепляет справку о правах отдельного лица от дела.

    Объекты, созданные справкой, и прикреплённые к ним документы удаляются:
    работу делает существующий ``unlink_response`` через сервис вкладки.
    """
    try:
        await case_service.get_case(db, case_id)
    except CaseNotFound:
        return RedirectResponse("/cases/", status_code=status.HTTP_303_SEE_OTHER)
    try:
        await rosreestr_tab_service.unlink_person_rights(db, case_id)
    except RosreestrNotFound as exc:
        return _case_rosreestr_redirect(
            case_id, urlencode({"rosreestr_error": exc.detail})
        )
    return _case_rosreestr_redirect(case_id, "person_rights_unlinked=1")


@router.post(
    "/cases/{case_id:int}/rosreestr/attach-person-rights",
    response_class=HTMLResponse,
)
async def cases_attach_person_rights(
    db: DbSession,
    user: CurrentUser,
    case_id: int,
    response_id: Annotated[str, Form()] = "",
) -> RedirectResponse:
    """Прикрепляет выбранную справку о правах отдельного лица к делу.

    Использует существующий ручной механизм прикрепления (``link_manual``):
    объекты из справки переносятся в дело.
    """
    target = _form_int(response_id)
    if not target:
        return _case_rosreestr_redirect(
            case_id,
            urlencode({"rosreestr_error": "Выберите справку для прикрепления"}),
        )
    try:
        response = await rosreestr_response_service.get_response(db, target)
        await rosreestr_tab_service.attach_person_rights(
            db, response, case_id
        )
    except (RosreestrNotFound, RosreestrLinkError) as exc:
        return _case_rosreestr_redirect(
            case_id, urlencode({"rosreestr_error": exc.detail})
        )
    return _case_rosreestr_redirect(case_id, "person_rights_attached=1")


@router.post(
    "/cases/{case_id:int}/rosreestr/properties/new",
    response_class=HTMLResponse,
)
async def cases_add_rosreestr_property(
    db: DbSession,
    user: CurrentUser,
    case_id: int,
    cadastral_number: Annotated[str, Form()] = "",
    object_type: Annotated[str, Form()] = "",
    address: Annotated[str, Form()] = "",
    share: Annotated[str, Form()] = "",
) -> RedirectResponse:
    """Добавляет объект недвижимости в дело вручную (``source='manual'``)."""
    try:
        await rosreestr_tab_service.add_property_manual(
            db,
            case_id,
            cadastral_number=cadastral_number,
            object_type=object_type,
            address=address,
            share=share,
        )
    except CaseNotFound:
        return RedirectResponse("/cases/", status_code=status.HTTP_303_SEE_OTHER)
    except CaseValidationError as exc:
        return _case_rosreestr_redirect(
            case_id, urlencode({"rosreestr_error": exc.detail})
        )
    return _case_rosreestr_redirect(case_id, "property_added=1")


@router.post(
    "/cases/{case_id:int}/rosreestr/properties/{property_id:int}/delete",
    response_class=HTMLResponse,
)
async def cases_rosreestr_delete_property(
    db: DbSession, user: CurrentUser, case_id: int, property_id: int
) -> RedirectResponse:
    """Удаляет объект вкладки «Росреестр»; его документы уходят каскадом."""
    await rosreestr_tab_service.delete_property_with_documents(
        db, case_id, property_id
    )
    return _case_rosreestr_redirect(case_id, "property_deleted=1")


@router.post(
    "/cases/{case_id:int}/rosreestr/properties/{property_id:int}/attach-document",
    response_class=HTMLResponse,
)
async def cases_attach_document_to_property(
    db: DbSession,
    user: CurrentUser,
    case_id: int,
    property_id: int,
    response_id: Annotated[str, Form()] = "",
) -> RedirectResponse:
    """Прикрепляет выбранный ответ Росреестра к объекту дела."""
    target = _form_int(response_id)
    if not target:
        return _case_rosreestr_redirect(
            case_id,
            urlencode({"rosreestr_error": "Выберите документ для прикрепления"}),
        )
    try:
        response = await rosreestr_response_service.get_response(db, target)
        await rosreestr_tab_service.attach_document_to_property(
            db, response, case_id, property_id
        )
    except (RosreestrNotFound, RosreestrLinkError) as exc:
        return _case_rosreestr_redirect(
            case_id, urlencode({"rosreestr_error": exc.detail})
        )
    return _case_rosreestr_redirect(case_id, "document_attached=1")


@router.post(
    "/cases/{case_id:int}/rosreestr/attach-document",
    response_class=HTMLResponse,
)
async def cases_attach_document(
    db: DbSession,
    user: CurrentUser,
    case_id: int,
    response_id: Annotated[str, Form()] = "",
    property_id: Annotated[str, Form()] = "",
) -> RedirectResponse:
    """Прикрепляет прочий документ дела к выбранному объекту."""
    target_response = _form_int(response_id)
    target_property = _form_int(property_id)
    if not target_response or not target_property:
        return _case_rosreestr_redirect(
            case_id,
            urlencode(
                {"rosreestr_error": "Выберите объект для прикрепления документа"}
            ),
        )
    try:
        response = await rosreestr_response_service.get_response(
            db, target_response
        )
        await rosreestr_tab_service.attach_document_to_property(
            db, response, case_id, target_property
        )
    except (RosreestrNotFound, RosreestrLinkError) as exc:
        return _case_rosreestr_redirect(
            case_id, urlencode({"rosreestr_error": exc.detail})
        )
    return _case_rosreestr_redirect(case_id, "document_attached=1")

