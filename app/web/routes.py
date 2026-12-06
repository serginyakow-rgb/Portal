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
import math
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import (
    AppError,
    CaseNotFound,
    CaseNumberDuplicate,
    CaseValidationError,
)
from app.core.database import get_db
from app.core.templating import render
from app.models.case import Case
from app.modules.auth.dependencies import CurrentUser
from app.modules.auth.models import User
from app.schemas.case import CaseCreate, CaseListParams, CaseUpdate
from app.services import case_service

router = APIRouter(tags=["probate-cases-web"])

# Метка активного пункта левого меню (base.html)
MENU_PROBATE_CASES = "probate_cases"

# Столько дел показывается на странице списка
PAGE_SIZE = 20

# Поля формы дела: одинаковый набор у создания и правки. Порядок совпадает
# с порядком полей в шаблоне cases/form.html
FORM_FIELDS: tuple[str, ...] = (
    "case_number",
    "case_start_date",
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
    "note",
)

# Подписи полей: сообщение проверки начинается с подписи поля
FIELD_LABELS: dict[str, str] = {
    "case_number": "Номер дела",
    "case_start_date": "Дата начала",
    "deceased_last_name": "Фамилия",
    "deceased_first_name": "Имя",
    "deceased_middle_name": "Отчество",
    "deceased_birth_date": "Дата рождения",
    "deceased_birth_place": "Место рождения",
    "deceased_death_date": "Дата смерти",
    "death_act_number": "Номер акта о смерти",
    "death_act_date": "Дата акта о смерти",
    "death_act_authority": "Орган, выдавший акт",
    "deceased_last_address": "Последний адрес",
    "note": "Примечание",
    "opened_flag": "Статус дела",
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


def _empty_form() -> dict[str, Any]:
    """Пустая форма создания: все поля пусты, дело по умолчанию открыто."""
    form_data: dict[str, Any] = {field: "" for field in FORM_FIELDS}
    form_data["opened_flag"] = True
    return form_data


def _form_from_case(case: Case) -> dict[str, Any]:
    """Значения формы правки из дела: даты — строкой, поля — как в БД."""
    return {
        "case_number": case.case_number,
        "case_start_date": _date_value(case.case_start_date),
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
        "note": case.note or "",
        "opened_flag": case.opened_flag,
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
    page: Annotated[int, Query(ge=1)] = 1,
    search: str = "",
    opened: bool = False,
) -> HTMLResponse:
    """Список дел: поиск, фильтр «Только открытые» и пагинация."""
    params = CaseListParams(
        limit=PAGE_SIZE,
        offset=(page - 1) * PAGE_SIZE,
        opened_flag=True if opened else None,
        search=search,
    )
    items, total = await case_service.list_cases(db, params)
    pages = max(1, math.ceil(total / PAGE_SIZE))
    return render(
        request,
        "cases/list.html",
        user=user,
        active_menu=MENU_PROBATE_CASES,
        items=items,
        total=total,
        page=page,
        pages=pages,
        search=params.search or "",
        opened_only=opened,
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
    note: Annotated[str, Form()] = "",
    opened_flag: Annotated[str, Form()] = "",
    opened_present: Annotated[str, Form()] = "",
) -> Response:
    """Создаёт дело из формы; ошибки проверки показываются на той же странице.

    Возврат аннотирован базовым Response: успех — редирект 303, ошибка —
    страница формы 200, поэтому конкретный тип ответа заранее неизвестен.

    Чекбокс «Дело открыто» браузер не отправляет, когда он снят, поэтому
    рядом лежит скрытое поле opened_present: по нему видно, что статус
    пришёл из формы, а не остался по умолчанию.
    """
    form_data: dict[str, Any] = {
        "case_number": case_number,
        "case_start_date": case_start_date,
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
        "note": note,
        "opened_flag": True if not opened_present else bool(opened_flag),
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


@router.get("/cases/{case_id}", response_class=HTMLResponse)
async def cases_detail(
    request: Request, db: DbSession, user: CurrentUser, case_id: int
) -> HTMLResponse:
    """Карточка дела; неизвестный id — страница 404."""
    try:
        case = await case_service.get_case(db, case_id)
    except CaseNotFound:
        return _render_not_found(request, user)
    return render(
        request,
        "cases/detail.html",
        user=user,
        active_menu=MENU_PROBATE_CASES,
        case=case,
    )


@router.get("/cases/{case_id}/edit", response_class=HTMLResponse)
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


@router.post("/cases/{case_id}/edit", response_class=HTMLResponse)
async def cases_update(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    case_id: int,
    case_number: Annotated[str, Form()] = "",
    case_start_date: Annotated[str, Form()] = "",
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
    note: Annotated[str, Form()] = "",
    opened_flag: Annotated[str, Form()] = "",
    opened_present: Annotated[str, Form()] = "",
) -> Response:
    """Сохраняет правку формы; успех — 303 на карточку дела."""
    form_data: dict[str, Any] = {
        "case_number": case_number,
        "case_start_date": case_start_date,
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
        "note": note,
        "opened_flag": True if not opened_present else bool(opened_flag),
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


@router.post("/cases/{case_id}/delete", response_class=HTMLResponse)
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

