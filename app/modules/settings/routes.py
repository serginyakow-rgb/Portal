"""Маршруты раздела «Настройки»: разделы портала и управление пользователями.

Доступ к разделу открыт только нотариусу (роль ``admin``): сотрудникам
пункт меню не показывается, а прямой запрос адреса завершается отказом.
"""
import logging
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.adapters import mail_receiver
from app.core import folder_dialog
from app.core.database import get_db
from app.core.templating import render
from app.modules.auth.dependencies import require_role
from app.modules.auth.models import DEFAULT_MARKER_COLOR, User
from app.modules.auth.schemas import AdminUserUpdate, UserCreate, name_key
from app.modules.auth.service import (
    create_user,
    delete_user,
    get_user_by_id,
    get_user_by_name,
    list_users,
    set_marker_color,
    update_user,
)
from app.modules.google_calendar import service as google_calendar
from app.modules.inheritance_export import reader as inheritance_reader
from app.modules.inheritance_export import service as inheritance_export
from app.modules.settings.models import CardTemplate, InheritanceTariff
from app.modules.settings.schemas import (
    MAX_TEMPLATE_CHECKS,
    CardTemplateInput,
    InheritanceTariffInput,
    MailAccountInput,
    MailProcessingInput,
)
from app.modules.settings.service import (
    create_card_template,
    create_inheritance_tariff,
    delete_card_template,
    delete_inheritance_tariff,
    get_card_template,
    get_inheritance_tariff,
    list_card_templates,
    list_inheritance_tariffs,
    update_card_template,
    update_inheritance_tariff,
)
from app.services import mail_settings, rosreestr_scheduler

router = APIRouter(tags=["settings"])

logger = logging.getLogger(__name__)

# Текущий пользователь с ролью нотариуса (администратора портала)
AdminUser = Annotated[User, Depends(require_role("admin"))]

# Значение active_menu для подсветки пункта «Настройки» в левом меню
MENU_SETTINGS = "settings"

# Выбранный раздел в меню самой страницы настроек
SETTINGS_USERS = "users"
SETTINGS_INHERITANCE_TARIFF = "inheritance_tariff"
SETTINGS_INHERITANCE_CASES = "inheritance_cases"
SETTINGS_GOOGLE_CALENDAR = "google_calendar"
SETTINGS_CARD_TEMPLATES = "card_templates"
SETTINGS_ROSREESTR_MAIL = "rosreestr_mail"

# Адрес раздела «Ответы из Росреестра» (ящик, папка и обработка ответов)
ROSREESTR_MAIL_URL = "/settings/rosreestr-mail"

# Адреса действий раздела «Связь с Google Календарём»
GOOGLE_CALENDAR_URL = "/settings/google-calendar"
GOOGLE_CALENDAR_CREDENTIALS_URL = f"{GOOGLE_CALENDAR_URL}/credentials"
# Окно выбора ключа открывает серверная часть: браузер не отдаёт полный путь
GOOGLE_CALENDAR_CREDENTIALS_PICK_URL = f"{GOOGLE_CALENDAR_CREDENTIALS_URL}/pick"
# Адреса действий раздела «Наследственные дела» (путь к базе и резервная копия)
INHERITANCE_CASES_URL = "/settings/inheritance-cases"
INHERITANCE_CASES_SOURCE_URL = f"{INHERITANCE_CASES_URL}/source"
INHERITANCE_CASES_SOURCE_PICK_URL = f"{INHERITANCE_CASES_SOURCE_URL}/pick"
INHERITANCE_CASES_COPY_URL = f"{INHERITANCE_CASES_SOURCE_URL}/copy"
INHERITANCE_CASES_FORGET_URL = f"{INHERITANCE_CASES_SOURCE_URL}/delete"
# Адреса действий раздела «Директорий по умолчанию» (выбор папки в окне Windows)
INHERITANCE_CASES_DIRECTORY_URL = f"{INHERITANCE_CASES_URL}/directory"
INHERITANCE_CASES_PICK_URL = f"{INHERITANCE_CASES_DIRECTORY_URL}/pick"
INHERITANCE_CASES_CLEAR_URL = f"{INHERITANCE_CASES_DIRECTORY_URL}/delete"


def _render_settings(
    request: Request,
    user: User,
    *,
    settings_section: str | None = None,
    users: list[User] | None = None,
    edit_user: User | None = None,
    tariffs: list[InheritanceTariff] | None = None,
    edit_tariff: InheritanceTariff | None = None,
    card_templates: list[CardTemplate] | None = None,
    card_template_edit: CardTemplate | None = None,
    card_template_draft: dict[str, Any] | None = None,
    card_template_edit_draft: dict[str, Any] | None = None,
    error: str | None = None,
    created: bool = False,
    updated: bool = False,
    deleted: bool = False,
    inheritance_status: inheritance_export.InheritanceExportStatus | None = None,
    inheritance_uploaded: bool = False,
    inheritance_deleted: bool = False,
    inheritance_source_saved: bool = False,
    inheritance_source_deleted: bool = False,
    inheritance_source_cancelled: bool = False,
    inheritance_source_failed: bool = False,
    inheritance_directory_saved: bool = False,
    inheritance_directory_deleted: bool = False,
    inheritance_directory_cancelled: bool = False,
    inheritance_directory_failed: bool = False,
    google_status: google_calendar.GoogleCalendarStatus | None = None,
    google_connect: dict[str, Any] | None = None,
    google_event: dict[str, str] | None = None,
    google_local: bool = True,
    google_local_url: str = GOOGLE_CALENDAR_URL,
    google_uploaded: bool = False,
    google_deleted: bool = False,
    google_disconnected: bool = False,
    google_cancelled: bool = False,
    google_failed: bool = False,
    mail_accounts: list[mail_settings.MailAccountView] | None = None,
    mail_edit_account: mail_settings.MailAccountView | None = None,
    mail_form: dict[str, Any] | None = None,
    mail_active: mail_settings.MailAccount | None = None,
    mail_processing: mail_settings.MailProcessingSettings | None = None,
    mail_processing_form: dict[str, Any] | None = None,
    mail_env_available: bool = False,
    mail_url: str = ROSREESTR_MAIL_URL,
    mail_created: bool = False,
    mail_updated: bool = False,
    mail_deleted: bool = False,
    mail_activated: bool = False,
    mail_seeded: bool = False,
    mail_checked: bool = False,
    mail_processing_updated: bool = False,
    status_code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    """Рендерит страницу настроек с выбранным разделом справа от меню."""
    return render(
        request,
        "settings/index.html",
        user=user,
        active_menu=MENU_SETTINGS,
        settings_section=settings_section,
        users=users or [],
        edit_user=edit_user,
        tariffs=tariffs or [],
        edit_tariff=edit_tariff,
        card_templates=card_templates or [],
        card_template_edit=card_template_edit,
        card_template_draft=card_template_draft or {},
        card_template_edit_draft=card_template_edit_draft or {},
        max_template_checks=MAX_TEMPLATE_CHECKS,
        error=error,
        created=created,
        updated=updated,
        deleted=deleted,
        users_url="/settings/users",
        create_url="/settings/users",
        default_marker_color=DEFAULT_MARKER_COLOR,
        inheritance_status=inheritance_status,
        inheritance_url=INHERITANCE_CASES_URL,
        inheritance_uploaded=inheritance_uploaded,
        inheritance_deleted=inheritance_deleted,
        inheritance_source_saved=inheritance_source_saved,
        inheritance_source_deleted=inheritance_source_deleted,
        inheritance_source_cancelled=inheritance_source_cancelled,
        inheritance_source_failed=inheritance_source_failed,
        inheritance_directory_saved=inheritance_directory_saved,
        inheritance_directory_deleted=inheritance_directory_deleted,
        inheritance_directory_cancelled=inheritance_directory_cancelled,
        inheritance_directory_failed=inheritance_directory_failed,
        google_status=google_status,
        google_url=GOOGLE_CALENDAR_URL,
        google_connect=google_connect,
        google_event=google_event,
        google_local=google_local,
        google_local_url=google_local_url,
        google_uploaded=google_uploaded,
        google_deleted=google_deleted,
        google_disconnected=google_disconnected,
        google_cancelled=google_cancelled,
        google_failed=google_failed,
        mail_accounts=mail_accounts or [],
        mail_edit_account=mail_edit_account,
        mail_form=mail_form or {},
        mail_active=mail_active,
        mail_processing=mail_processing,
        mail_processing_form=mail_processing_form or {},
        mail_env_available=mail_env_available,
        mail_url=mail_url,
        mail_created=mail_created,
        mail_updated=mail_updated,
        mail_deleted=mail_deleted,
        mail_activated=mail_activated,
        mail_seeded=mail_seeded,
        mail_checked=mail_checked,
        mail_processing_updated=mail_processing_updated,
        status_code=status_code,
    )


def _validation_message(exc: ValidationError) -> str:
    """Возвращает первое сообщение об ошибке валидации в читаемом виде."""
    message = str(exc.errors()[0].get("msg", "Некорректные данные"))
    return message.removeprefix("Value error, ")


async def _render_users_section(
    request: Request,
    db: AsyncSession,
    user: User,
    *,
    error: str | None = None,
    edit_user: User | None = None,
    created: bool = False,
    updated: bool = False,
    deleted: bool = False,
    status_code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    """Рендерит раздел «Пользователи» в настройках с актуальным списком сотрудников."""
    return _render_settings(
        request,
        user,
        settings_section=SETTINGS_USERS,
        users=await list_users(db),
        edit_user=edit_user,
        error=error,
        created=created,
        updated=updated,
        deleted=deleted,
        status_code=status_code,
    )


async def _render_tariffs_section(
    request: Request,
    db: AsyncSession,
    user: User,
    *,
    error: str | None = None,
    edit_tariff: InheritanceTariff | None = None,
    created: bool = False,
    updated: bool = False,
    deleted: bool = False,
    status_code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    """Рендерит раздел «Региональный тариф для наследства» с актуальным списком строк."""
    return _render_settings(
        request,
        user,
        settings_section=SETTINGS_INHERITANCE_TARIFF,
        tariffs=await list_inheritance_tariffs(db),
        edit_tariff=edit_tariff,
        error=error,
        created=created,
        updated=updated,
        deleted=deleted,
        status_code=status_code,
    )


async def _render_card_templates_section(
    request: Request,
    db: AsyncSession,
    user: User,
    *,
    card_template_edit: CardTemplate | None = None,
    card_template_draft: dict[str, Any] | None = None,
    card_template_edit_draft: dict[str, Any] | None = None,
    error: str | None = None,
    created: bool = False,
    updated: bool = False,
    deleted: bool = False,
    status_code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    """Рендерит раздел «Шаблоны карточек» с актуальным списком шаблонов.

    ``card_template_edit`` — шаблон, окно «Редактирование шаблона» которого
    открыто (его пункты показаны справа).
    ``card_template_draft`` — введённые значения окна «Добавить шаблон»,
    ``card_template_edit_draft`` — окна «Редактирование шаблона»: ими
    заполняются окна, когда запись не прошла проверку схемы.
    """
    return _render_settings(
        request,
        user,
        settings_section=SETTINGS_CARD_TEMPLATES,
        card_templates=await list_card_templates(db),
        card_template_edit=card_template_edit,
        card_template_draft=card_template_draft,
        card_template_edit_draft=card_template_edit_draft,
        error=error,
        created=created,
        updated=updated,
        deleted=deleted,
        status_code=status_code,
    )


def _template_form_items(
    checks_on: list[str] | None,
    checks_text: list[str] | None,
) -> tuple[list[str], list[str], list[str]]:
    """Разбирает строки окна шаблона: пункты проверки, их номера и описания.

    Строки окна идут парами: поле описания ``checks_text`` (всегда все десять,
    в порядке строк) и чек-бокс ``checks_on`` со значением номера строки
    («1»…«10»). Поэтому описание берётся по номеру отмеченного чек-бокса:
    текст в строке без отметки не сохраняется, а сохранённые пункты идут
    подряд — без «дыр» в нумерации. Шаблон без отмеченных пунктов разрешён.

    Возвращает три списка: пункты по порядку строк, отмеченные номера строк
    (чтобы вернуть окно с теми же отметками) и все описания (чтобы вернуть
    введённые значения после ошибки проверки).
    """
    texts = list(checks_text or [])
    checked = sorted(
        {
            str(int(item.strip()))
            for item in (checks_on or [])
            if item.strip().isdigit() and 1 <= int(item) <= MAX_TEMPLATE_CHECKS
        },
        key=int,
    )
    items = [
        texts[int(number) - 1]
        for number in checked
        if int(number) - 1 < len(texts)
    ]
    return items, checked, texts


@router.get("/settings", response_class=HTMLResponse, response_model=None)
async def settings_page(request: Request, user: AdminUser) -> HTMLResponse:
    """Страница «Настройки»: меню разделов настроек портала."""
    return _render_settings(request, user)


@router.get("/settings/users", response_class=HTMLResponse, response_model=None)
async def settings_users_page(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: AdminUser,
    created: bool = False,
    updated: bool = False,
    deleted: bool = False,
    edit: int | None = None,
) -> HTMLResponse:
    """Список сотрудников внутри настроек: добавление, правка и удаление."""
    edit_user = await get_user_by_id(db, edit) if edit is not None else None
    if edit is not None and edit_user is None:
        # Ссылка устарела: сотрудник уже удалён
        return await _render_users_section(
            request,
            db,
            user,
            error="Пользователь для изменения не найден",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return await _render_users_section(
        request,
        db,
        user,
        edit_user=edit_user,
        created=created,
        updated=updated,
        deleted=deleted,
    )


@router.post("/settings/users", response_class=HTMLResponse, response_model=None)
async def settings_users_create(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: AdminUser,
    full_name: Annotated[str, Form()],
    password: Annotated[str, Form()],
    role: Annotated[str, Form()] = "user",
    marker_color: Annotated[str, Form()] = DEFAULT_MARKER_COLOR,
) -> HTMLResponse | RedirectResponse:
    """Добавляет сотрудника, оставаясь в разделе настроек после успеха."""
    try:
        data = UserCreate(
            full_name=full_name, password=password, role=role, marker_color=marker_color
        )
    except ValidationError as exc:
        return await _render_users_section(
            request,
            db,
            user,
            error=_validation_message(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if await get_user_by_name(db, data.full_name) is not None:
        return await _render_users_section(
            request,
            db,
            user,
            error=f"Пользователь с именем «{data.full_name}» уже существует",
            status_code=status.HTTP_409_CONFLICT,
        )

    try:
        await create_user(db, data)
    except IntegrityError:
        # Страховка от гонки, если одинаковое имя добавляют одновременно
        await db.rollback()
        return await _render_users_section(
            request,
            db,
            user,
            error=f"Пользователь с именем «{data.full_name}» уже существует",
            status_code=status.HTTP_409_CONFLICT,
        )

    return RedirectResponse("/settings/users?created=1", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/settings/users/{user_id}/update", response_class=HTMLResponse, response_model=None)
async def settings_users_update(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: AdminUser,
    user_id: int,
    full_name: Annotated[str, Form()],
    password: Annotated[str, Form()] = "",
    marker_color: Annotated[str, Form()] = DEFAULT_MARKER_COLOR,
) -> HTMLResponse | RedirectResponse:
    """Сохраняет правку сотрудника и возвращает в список внутри настроек."""
    target = await get_user_by_id(db, user_id)
    if target is None:
        return await _render_users_section(
            request,
            db,
            user,
            error="Пользователь не найден",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    try:
        data = AdminUserUpdate(
            full_name=full_name, password=password, marker_color=marker_color
        )
    except ValidationError as exc:
        return await _render_users_section(
            request,
            db,
            user,
            edit_user=target,
            error=_validation_message(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if name_key(data.full_name) != target.name_key:
        existing = await get_user_by_name(db, data.full_name)
        if existing is not None and existing.id != target.id:
            return await _render_users_section(
                request,
                db,
                user,
                edit_user=target,
                error=f"Имя «{data.full_name}» уже занято другим пользователем",
                status_code=status.HTTP_409_CONFLICT,
            )

    try:
        await update_user(db, target, full_name=data.full_name, password=data.password)
        if target.marker_color != data.marker_color:
            await set_marker_color(db, target, data.marker_color)
    except IntegrityError:
        # Страховка от гонки, если то же имя занял другой сотрудник
        await db.rollback()
        return await _render_users_section(
            request,
            db,
            user,
            edit_user=await get_user_by_id(db, user_id),
            error=f"Имя «{data.full_name}» уже занято другим пользователем",
            status_code=status.HTTP_409_CONFLICT,
        )

    return RedirectResponse("/settings/users?updated=1", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/settings/users/{user_id}/delete", response_class=HTMLResponse, response_model=None)
async def settings_users_delete(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: AdminUser,
    user_id: int,
) -> HTMLResponse | RedirectResponse:
    """Удаляет сотрудника и возвращает в список внутри настроек."""
    if user_id == user.id:
        return await _render_users_section(
            request,
            db,
            user,
            error="Нельзя удалить собственную учётную запись",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    target = await get_user_by_id(db, user_id)
    if target is None:
        return await _render_users_section(
            request,
            db,
            user,
            error="Пользователь не найден",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    await delete_user(db, target)
    return RedirectResponse("/settings/users?deleted=1", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/settings/inheritance-tariff", response_class=HTMLResponse, response_model=None)
async def settings_inheritance_tariff_page(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: AdminUser,
    created: bool = False,
    updated: bool = False,
    deleted: bool = False,
    edit: int | None = None,
) -> HTMLResponse:
    """Список региональных тарифов внутри настроек: добавление, правка и удаление."""
    edit_tariff = await get_inheritance_tariff(db, edit) if edit is not None else None
    if edit is not None and edit_tariff is None:
        # Ссылка устарела: строку уже удалили
        return await _render_tariffs_section(
            request,
            db,
            user,
            error="Строка для изменения не найдена",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return await _render_tariffs_section(
        request,
        db,
        user,
        edit_tariff=edit_tariff,
        created=created,
        updated=updated,
        deleted=deleted,
    )


@router.post("/settings/inheritance-tariff", response_class=HTMLResponse, response_model=None)
async def settings_inheritance_tariff_create(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: AdminUser,
    asset_type: Annotated[str, Form()],
    rate: Annotated[str, Form()],
) -> HTMLResponse | RedirectResponse:
    """Добавляет строку регионального тарифа и возвращает в раздел настроек."""
    try:
        data = InheritanceTariffInput(asset_type=asset_type, rate=rate)
    except ValidationError as exc:
        return await _render_tariffs_section(
            request,
            db,
            user,
            error=_validation_message(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    await create_inheritance_tariff(db, data)
    return RedirectResponse(
        "/settings/inheritance-tariff?created=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(
    "/settings/inheritance-tariff/{tariff_id}/update",
    response_class=HTMLResponse,
    response_model=None,
)
async def settings_inheritance_tariff_update(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: AdminUser,
    tariff_id: int,
    asset_type: Annotated[str, Form()],
    rate: Annotated[str, Form()],
) -> HTMLResponse | RedirectResponse:
    """Сохраняет правку строки регионального тарифа."""
    target = await get_inheritance_tariff(db, tariff_id)
    if target is None:
        return await _render_tariffs_section(
            request,
            db,
            user,
            error="Строка тарифа не найдена",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    try:
        data = InheritanceTariffInput(asset_type=asset_type, rate=rate)
    except ValidationError as exc:
        return await _render_tariffs_section(
            request,
            db,
            user,
            edit_tariff=target,
            error=_validation_message(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    await update_inheritance_tariff(db, target, data)
    return RedirectResponse(
        "/settings/inheritance-tariff?updated=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(
    "/settings/inheritance-tariff/{tariff_id}/delete",
    response_class=HTMLResponse,
    response_model=None,
)
async def settings_inheritance_tariff_delete(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: AdminUser,
    tariff_id: int,
) -> HTMLResponse | RedirectResponse:
    """Удаляет строку регионального тарифа и возвращает в раздел настроек."""
    target = await get_inheritance_tariff(db, tariff_id)
    if target is None:
        return await _render_tariffs_section(
            request,
            db,
            user,
            error="Строка тарифа не найдена",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    await delete_inheritance_tariff(db, target)
    return RedirectResponse(
        "/settings/inheritance-tariff?deleted=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


async def _render_inheritance_cases_section(
    request: Request,
    user: User,
    *,
    error: str | None = None,
    uploaded: bool = False,
    deleted: bool = False,
    source_saved: bool = False,
    source_deleted: bool = False,
    source_cancelled: bool = False,
    source_failed: bool = False,
    directory_saved: bool = False,
    directory_deleted: bool = False,
    directory_cancelled: bool = False,
    directory_failed: bool = False,
    status_code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    """Рендерит раздел «Наследственные дела»: путь к базе и резервная копия.

    Сведения о файлах читаются с диска, поэтому запрос идёт в пуле потоков:
    страница настроек не должна ждать диск.
    """
    status_info = await run_in_threadpool(inheritance_export.get_status)
    return _render_settings(
        request,
        user,
        settings_section=SETTINGS_INHERITANCE_CASES,
        error=error,
        inheritance_status=status_info,
        inheritance_uploaded=uploaded,
        inheritance_deleted=deleted,
        inheritance_source_saved=source_saved,
        inheritance_source_deleted=source_deleted,
        inheritance_source_cancelled=source_cancelled,
        inheritance_source_failed=source_failed,
        inheritance_directory_saved=directory_saved,
        inheritance_directory_deleted=directory_deleted,
        inheritance_directory_cancelled=directory_cancelled,
        inheritance_directory_failed=directory_failed,
        status_code=status_code,
    )


@router.get("/settings/inheritance-cases", response_class=HTMLResponse, response_model=None)
async def settings_inheritance_cases_page(
    request: Request,
    user: AdminUser,
    uploaded: bool = False,
    deleted: bool = False,
    source_saved: bool = False,
    source_deleted: bool = False,
    source_cancelled: bool = False,
    source_failed: bool = False,
    directory_saved: bool = False,
    directory_deleted: bool = False,
    directory_cancelled: bool = False,
    directory_failed: bool = False,
) -> HTMLResponse:
    """Раздел «Наследственные дела»: путь к базе Access и резервная копия."""
    return await _render_inheritance_cases_section(
        request,
        user,
        uploaded=uploaded,
        deleted=deleted,
        source_saved=source_saved,
        source_deleted=source_deleted,
        source_cancelled=source_cancelled,
        source_failed=source_failed,
        directory_saved=directory_saved,
        directory_deleted=directory_deleted,
        directory_cancelled=directory_cancelled,
        directory_failed=directory_failed,
    )


async def _save_cases_source(
    request: Request,
    user: User,
    source_path: str,
) -> HTMLResponse | RedirectResponse:
    """Проверяет путь к файлу базы Access и сохраняет его в настройках.

    Кроме полноты пути и сигнатуры файла читается таблица Inheritance: иначе
    нотариус узнал бы о неверном пути только при импорте. Разбор блокирующий,
    поэтому идёт в пуле потоков — портал продолжает отвечать.
    """
    path, error = await run_in_threadpool(
        inheritance_export.validate_source_path, source_path
    )
    if error or path is None:
        return await _render_inheritance_cases_section(
            request,
            user,
            error=error,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    try:
        rows = await run_in_threadpool(inheritance_reader.probe_cases, path)
    except inheritance_reader.MdbReadError as exc:
        return await _render_inheritance_cases_section(
            request,
            user,
            error=str(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    save_error = await run_in_threadpool(
        inheritance_export.remember_source_path, path, rows=rows
    )
    if save_error:
        return await _render_inheritance_cases_section(
            request,
            user,
            error=save_error,
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(
        f"{INHERITANCE_CASES_URL}?source_saved=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(
    "/settings/inheritance-cases/source",
    response_class=HTMLResponse,
    response_model=None,
)
async def settings_inheritance_cases_source(
    request: Request,
    user: AdminUser,
    source_path: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    """Проверяет путь к файлу базы Access и сохраняет его в настройках."""
    return await _save_cases_source(request, user, source_path)


@router.post(
    INHERITANCE_CASES_SOURCE_PICK_URL,
    response_class=HTMLResponse,
    response_model=None,
)
async def settings_inheritance_cases_pick_source(
    request: Request,
    user: AdminUser,
) -> HTMLResponse | RedirectResponse:
    """Берёт путь к файлу базы Access из стандартного окна Windows.

    Окно показывает серверная часть — компьютер портала: браузер не отдаёт
    полный путь выбранного файла. Дальше путь проходит ту же проверку, что и
    поле «Полный путь к файлу базы»: сигнатура .mdb и таблица Inheritance.
    """
    source = inheritance_export.get_source_path()
    start_dir = str(Path(source).parent) if source else None
    try:
        picked = await run_in_threadpool(
            folder_dialog.pick_file,
            description="Файл базы АРМ Экспресс (Inheritance2024.mdb)",
            start_dir=start_dir,
            file_filter="База Access (*.mdb)|*.mdb",
        )
    except folder_dialog.FolderDialogError as exc:
        logger.warning("Не удалось открыть окно выбора файла: %s", exc)
        return RedirectResponse(
            f"{INHERITANCE_CASES_URL}?source_failed=1",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    if picked is None:
        return RedirectResponse(
            f"{INHERITANCE_CASES_URL}?source_cancelled=1",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    return await _save_cases_source(request, user, picked)


@router.post(INHERITANCE_CASES_COPY_URL, response_class=HTMLResponse, response_model=None)
async def settings_inheritance_cases_copy_source(
    request: Request,
    user: AdminUser,
) -> HTMLResponse | RedirectResponse:
    """Обновляет резервную копию из файла по сохранённому пути.

    Кнопка нужна для страховки: импорт читает файл по пути, а копия выручает,
    когда файл недоступен. Копирование идёт в пуле потоков: файл крупный.
    """
    error = await run_in_threadpool(inheritance_export.copy_from_source)
    if error:
        return await _render_inheritance_cases_section(
            request,
            user,
            error=error,
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(
        f"{INHERITANCE_CASES_URL}?uploaded=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(INHERITANCE_CASES_FORGET_URL, response_model=None)
async def settings_inheritance_cases_forget_source(user: AdminUser) -> RedirectResponse:
    """Забывает путь к файлу базы: импорт снова берёт резервную копию."""
    await run_in_threadpool(inheritance_export.delete_source_path)
    return RedirectResponse(
        f"{INHERITANCE_CASES_URL}?source_deleted=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


def _start_directory() -> str | None:
    """Папка, с которой открывается окно выбора: сохранённая или папка базы.

    Пока папка по умолчанию не выбрана, окно открывается там, где лежит база
    Access: нотариусу не приходится искать её по диску заново.
    """
    directory = inheritance_export.get_default_directory()
    if directory:
        return directory
    source = inheritance_export.get_source_path()
    return str(Path(source).parent) if source else None


@router.post(INHERITANCE_CASES_PICK_URL, response_class=HTMLResponse, response_model=None)
async def settings_inheritance_cases_pick_directory(
    request: Request,
    user: AdminUser,
) -> HTMLResponse | RedirectResponse:
    """Сохраняет папку, выбранную в стандартном окне Windows.

    Окно показывает серверная часть — компьютер портала: браузер не отдаёт
    полный путь выбранной папки. Диалог открывается в пуле потоков, поэтому
    портал продолжает отвечать остальным сотрудникам. Ответ — редирект (303):
    обновление страницы не откроет окно повторно.
    """
    try:
        picked = await run_in_threadpool(
            folder_dialog.pick_folder,
            description="Папка по умолчанию для наследственных дел",
            start_dir=_start_directory(),
        )
    except folder_dialog.FolderDialogError as exc:
        logger.warning("Не удалось открыть окно выбора папки: %s", exc)
        return RedirectResponse(
            f"{INHERITANCE_CASES_URL}?directory_failed=1",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    if picked is None:
        return RedirectResponse(
            f"{INHERITANCE_CASES_URL}?directory_cancelled=1",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    error = await run_in_threadpool(
        inheritance_export.remember_default_directory, Path(picked)
    )
    if error:
        return await _render_inheritance_cases_section(
            request,
            user,
            error=error,
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(
        f"{INHERITANCE_CASES_URL}?directory_saved=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(INHERITANCE_CASES_CLEAR_URL, response_model=None)
async def settings_inheritance_cases_clear_directory(user: AdminUser) -> RedirectResponse:
    """Забывает папку по умолчанию: поле «Выбор папки» снова пустое."""
    await run_in_threadpool(inheritance_export.delete_default_directory)
    return RedirectResponse(
        f"{INHERITANCE_CASES_URL}?directory_deleted=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(
    "/settings/inheritance-cases/export",
    response_class=HTMLResponse,
    response_model=None,
)
async def settings_inheritance_cases_upload(
    request: Request,
    user: AdminUser,
    export: Annotated[UploadFile | None, File()] = None,
) -> HTMLResponse | RedirectResponse:
    """Сохраняет выбранный файл .mdb как данные для экспорта наследственных дел."""
    if export is None:
        return await _render_inheritance_cases_section(
            request,
            user,
            error="Файл не выбран",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    # Читаем на байт больше предела: так видно, что файл превышает допустимый размер
    raw = await export.read(inheritance_export.MAX_EXPORT_SIZE + 1)
    error = await run_in_threadpool(
        inheritance_export.save_export, raw, export.filename or ""
    )
    if error:
        return await _render_inheritance_cases_section(
            request,
            user,
            error=error,
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(
        f"{INHERITANCE_CASES_URL}?uploaded=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/settings/inheritance-cases/export/delete", response_model=None)
async def settings_inheritance_cases_delete(user: AdminUser) -> RedirectResponse:
    """Удаляет сохранённый файл данных для экспорта."""
    await run_in_threadpool(inheritance_export.delete_export)
    return RedirectResponse(
        f"{INHERITANCE_CASES_URL}?deleted=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/settings/card-templates", response_class=HTMLResponse, response_model=None)
async def settings_card_templates_page(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: AdminUser,
    created: bool = False,
    updated: bool = False,
    deleted: bool = False,
    edit: int | None = None,
) -> HTMLResponse:
    """Шаблоны карточек раздела «Задачи»: список шаблонов и окна раздела.

    Список приходит из таблицы ``card_templates``; ``edit`` — идентификатор
    шаблона, окно «Редактирование шаблона» которого открывается сразу после
    загрузки страницы. Так работает ссылка «Изменить» без скрипта (со
    скриптом окно заполняется и открывается без перезагрузки). Устаревшая
    ссылка даёт сообщение об ошибке, как в справочнике тарифов.
    Кнопка «Добавить» открывает окно «Добавить шаблон», запись сохраняет
    ``settings_card_templates_create``.
    """
    template = await get_card_template(db, edit) if edit is not None else None
    if edit is not None and template is None:
        # Ссылка устарела: шаблон уже удалён
        return await _render_card_templates_section(
            request,
            db,
            user,
            error="Шаблон для изменения не найден",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return await _render_card_templates_section(
        request,
        db,
        user,
        card_template_edit=template,
        created=created,
        updated=updated,
        deleted=deleted,
    )


@router.post("/settings/card-templates", response_class=HTMLResponse, response_model=None)
async def settings_card_templates_create(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: AdminUser,
    title: Annotated[str, Form()] = "",
    checks_on: Annotated[list[str] | None, Form()] = None,
    checks_text: Annotated[list[str] | None, Form()] = None,
) -> HTMLResponse | RedirectResponse:
    """Сохраняет шаблон карточки из окна «Добавить шаблон».

    Пункты собирает ``_template_form_items``: описание берётся только из
    строки с отмеченным чек-боксом, поэтому сохранённые пункты идут подряд.
    Шаблон без отмеченных пунктов разрешён.
    """
    items, checked, texts = _template_form_items(checks_on, checks_text)

    try:
        data = CardTemplateInput(title=title, checks=items)
    except ValidationError as exc:
        # Окно «Добавить шаблон» открывается заново с введёнными значениями
        return await _render_card_templates_section(
            request,
            db,
            user,
            card_template_draft={"title": title, "checked": checked, "texts": texts},
            error=_validation_message(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    await create_card_template(db, data)
    return RedirectResponse(
        "/settings/card-templates?created=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(
    "/settings/card-templates/{template_id}/update",
    response_class=HTMLResponse,
    response_model=None,
)
async def settings_card_templates_update(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: AdminUser,
    template_id: int,
    title: Annotated[str, Form()] = "",
    checks_on: Annotated[list[str] | None, Form()] = None,
    checks_text: Annotated[list[str] | None, Form()] = None,
) -> HTMLResponse | RedirectResponse:
    """Сохраняет правку шаблона из окна «Редактирование шаблона».

    Форма та же, что у окна «Добавить шаблон»: название и десять строк
    «чек-бокс + описание пункта». При ошибке проверки окно возвращается
    открытым (``data-open-on-load``) с введёнными значениями.
    """
    target = await get_card_template(db, template_id)
    if target is None:
        return await _render_card_templates_section(
            request,
            db,
            user,
            error="Шаблон для изменения не найден",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    items, checked, texts = _template_form_items(checks_on, checks_text)

    try:
        data = CardTemplateInput(title=title, checks=items)
    except ValidationError as exc:
        return await _render_card_templates_section(
            request,
            db,
            user,
            card_template_edit=target,
            card_template_edit_draft={"title": title, "checked": checked, "texts": texts},
            error=_validation_message(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    await update_card_template(db, target, data)
    return RedirectResponse(
        "/settings/card-templates?updated=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(
    "/settings/card-templates/{template_id}/delete",
    response_class=HTMLResponse,
    response_model=None,
)
async def settings_card_templates_delete(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: AdminUser,
    template_id: int,
) -> HTMLResponse | RedirectResponse:
    """Удаляет шаблон карточки. Подтверждение спрашивает окно ``#template-confirm``."""
    target = await get_card_template(db, template_id)
    if target is None:
        return await _render_card_templates_section(
            request,
            db,
            user,
            error="Шаблон для удаления не найден",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    await delete_card_template(db, target)
    return RedirectResponse(
        "/settings/card-templates?deleted=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


def _local_calendar_url(request: Request) -> str:
    """Адрес раздела настроек на самом сервере портала (loopback для Google)."""
    port = request.url.port
    host = f"localhost:{port}" if port else "localhost"
    return f"http://{host}{GOOGLE_CALENDAR_URL}"


async def _render_google_calendar_section(
    request: Request,
    user: User,
    *,
    error: str | None = None,
    uploaded: bool = False,
    deleted: bool = False,
    disconnected: bool = False,
    cancelled: bool = False,
    failed: bool = False,
    status_code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    """Рендерит раздел «Связь с Google Календарём» с текущим состоянием связи.

    Проверка токена и обращение к Google блокирующие, поэтому выполняются в
    пуле потоков: страница настроек не должна останавливать другие запросы.
    """
    status_info = await run_in_threadpool(google_calendar.get_status)
    connect = await run_in_threadpool(google_calendar.connect_state)
    last_event = await run_in_threadpool(google_calendar.last_test_event)
    return _render_settings(
        request,
        user,
        settings_section=SETTINGS_GOOGLE_CALENDAR,
        error=error,
        google_status=status_info,
        google_connect=connect,
        google_event=last_event,
        google_local=google_calendar.is_loopback_host(request.url.hostname),
        google_local_url=_local_calendar_url(request),
        google_uploaded=uploaded,
        google_deleted=deleted,
        google_disconnected=disconnected,
        google_cancelled=cancelled,
        google_failed=failed,
        status_code=status_code,
    )


@router.get("/settings/google-calendar", response_class=HTMLResponse, response_model=None)
async def settings_google_calendar_page(
    request: Request,
    user: AdminUser,
    uploaded: bool = False,
    deleted: bool = False,
    disconnected: bool = False,
    cancelled: bool = False,
    failed: bool = False,
) -> HTMLResponse:
    """Раздел «Связь с Google Календарём»: ключ, подключение и проверка событием."""
    return await _render_google_calendar_section(
        request,
        user,
        uploaded=uploaded,
        deleted=deleted,
        disconnected=disconnected,
        cancelled=cancelled,
        failed=failed,
    )


def _read_google_credentials_file(raw_path: str) -> tuple[bytes | None, str | None]:
    """Читает файл ключа OAuth-клиента по пути на компьютере портала.

    Возвращает пару «содержимое, ошибка»: содержимое заполнено, только если
    файл прочитан. Загрузки через браузер у ключа больше нет — путь приходит из
    окна Windows или из поля формы. Размер ограничен тем же пределом, что был у
    загрузки: файл читается на байт больше, чтобы отличить превышение от нормы.
    """
    # Кавычки появляются, если путь скопирован в проводнике («Копировать как путь»)
    text = (raw_path or "").strip().strip('"').strip()
    if not text:
        return None, (
            "Укажите полный путь к файлу ключа OAuth-клиента (client_secret_*.json) "
            "на компьютере портала"
        )

    path = Path(text)
    if path.is_dir():
        return None, f"По пути указана папка, а не файл: {text}"
    if not path.is_file():
        return None, (
            f"Файл не найден: {text}. Путь проверяется на компьютере, "
            "где запущен портал"
        )

    try:
        with path.open("rb") as handle:
            raw = handle.read(google_calendar.MAX_CREDENTIALS_SIZE + 1)
    except OSError:
        return None, (
            f"Не удалось прочитать файл: {text}. Проверьте права на файл и папку"
        )
    return raw, None


async def _save_google_credentials(
    request: Request,
    user: User,
    credentials_path: str,
) -> HTMLResponse | RedirectResponse:
    """Проверяет ключ OAuth-клиента по пути и сохраняет его в настройках.

    Путь общий для кнопки «Выбрать файл» (окно Windows) и кнопки «Загрузить
    ключ» (поле формы): содержимое проверяет
    ``google_calendar.save_credentials`` — блок installed/web, client_id,
    client_secret, прежний токен при этом сбрасывается.
    """
    raw, error = await run_in_threadpool(
        _read_google_credentials_file, credentials_path
    )
    if error or raw is None:
        return await _render_google_calendar_section(
            request,
            user,
            error=error,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    error = await run_in_threadpool(google_calendar.save_credentials, raw)
    if error:
        return await _render_google_calendar_section(
            request,
            user,
            error=error,
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(
        f"{GOOGLE_CALENDAR_URL}?uploaded=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(
    GOOGLE_CALENDAR_CREDENTIALS_URL,
    response_class=HTMLResponse,
    response_model=None,
)
async def settings_google_calendar_upload_credentials(
    request: Request,
    user: AdminUser,
    credentials_path: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    """Сохраняет ключ OAuth-клиента по пути из поля «Файл client_secret_*.json»."""
    return await _save_google_credentials(request, user, credentials_path)


def _google_credentials_start_dir(raw_path: str) -> str | None:
    """Папка, с которой открывается окно выбора ключа OAuth-клиента.

    Если в поле уже указан путь, окно открывается в его папке — как у выбора
    файла базы; иначе — в «Загрузках» пользователя, где браузер обычно
    оставляет скачанный client_secret_*.json.
    """
    text = (raw_path or "").strip().strip('"').strip()
    if text:
        folder = Path(text).parent
        if folder.is_dir():
            return str(folder)
    downloads = Path.home() / "Downloads"
    if downloads.is_dir():
        return str(downloads)
    return None


@router.post(
    GOOGLE_CALENDAR_CREDENTIALS_PICK_URL,
    response_class=HTMLResponse,
    response_model=None,
)
async def settings_google_calendar_pick_credentials(
    request: Request,
    user: AdminUser,
    credentials_path: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    """Берёт путь к ключу OAuth-клиента из стандартного окна Windows.

    Окно показывает серверная часть — компьютер портала: там же выполняется
    вход в Google. Дальше путь проходит ту же проверку, что и поле
    «Файл client_secret_*.json»: JSON с блоком installed/web и client_id.
    """
    try:
        picked = await run_in_threadpool(
            folder_dialog.pick_file,
            description="Файл ключа OAuth-клиента (client_secret_*.json)",
            start_dir=_google_credentials_start_dir(credentials_path),
            file_filter="Ключ OAuth-клиента (*.json)|*.json|Все файлы (*.*)|*.*",
        )
    except folder_dialog.FolderDialogError as exc:
        logger.warning("Не удалось открыть окно выбора файла ключа: %s", exc)
        return RedirectResponse(
            f"{GOOGLE_CALENDAR_URL}?failed=1",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    if picked is None:
        return RedirectResponse(
            f"{GOOGLE_CALENDAR_URL}?cancelled=1",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    return await _save_google_credentials(request, user, picked)


@router.post("/settings/google-calendar/credentials/delete", response_model=None)
async def settings_google_calendar_delete_credentials(
    request: Request,
    user: AdminUser,
) -> RedirectResponse:
    """Удаляет ключ OAuth-клиента вместе с токеном: связь разрывается полностью."""
    await run_in_threadpool(google_calendar.delete_credentials)
    return RedirectResponse(
        f"{GOOGLE_CALENDAR_URL}?deleted=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(
    "/settings/google-calendar/connect",
    response_class=HTMLResponse,
    response_model=None,
)
async def settings_google_calendar_connect(
    request: Request,
    user: AdminUser,
) -> HTMLResponse | RedirectResponse:
    """Запускает вход в Google на компьютере, где запущен портал.

    Google принимает код подтверждения только на loopback-адресе сервера,
    поэтому с других компьютеров сети вход недоступен — им доступны статус,
    проверка и создание событий по уже сохранённому токену.
    """
    if not google_calendar.is_loopback_host(request.url.hostname):
        return await _render_google_calendar_section(
            request,
            user,
            error=(
                "Вход в Google выполняется только на компьютере с порталом: "
                f"откройте {_local_calendar_url(request)} и нажмите «Подключить календарь». "
                "С остальных компьютеров сети доступны статус, проверка и создание событий."
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    error = await run_in_threadpool(google_calendar.start_connect)
    if error:
        return await _render_google_calendar_section(
            request,
            user,
            error=error,
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(GOOGLE_CALENDAR_URL, status_code=status.HTTP_303_SEE_OTHER)


@router.get("/settings/google-calendar/connect/status", response_model=None)
async def settings_google_calendar_connect_status(user: AdminUser) -> JSONResponse:
    """Состояние фонового входа в Google — его опрашивает страница настроек."""
    return JSONResponse(await run_in_threadpool(google_calendar.connect_state))


@router.post("/settings/google-calendar/disconnect", response_model=None)
async def settings_google_calendar_disconnect(
    request: Request,
    user: AdminUser,
) -> RedirectResponse:
    """Забывает токен доступа, оставляя загруженный ключ OAuth-клиента."""
    await run_in_threadpool(google_calendar.disconnect)
    return RedirectResponse(
        f"{GOOGLE_CALENDAR_URL}?disconnected=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(
    "/settings/google-calendar/test-event",
    response_class=HTMLResponse,
    response_model=None,
)
async def settings_google_calendar_test_event(
    request: Request,
    user: AdminUser,
) -> HTMLResponse | RedirectResponse:
    """Создаёт тестовое событие в календаре: проверка связи без макетов."""
    try:
        await run_in_threadpool(google_calendar.create_test_event)
    except google_calendar.GoogleCalendarError as exc:
        return await _render_google_calendar_section(
            request,
            user,
            error=str(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(GOOGLE_CALENDAR_URL, status_code=status.HTTP_303_SEE_OTHER)



def _mail_form_values(
    account: mail_settings.MailAccountView | None = None,
) -> dict[str, Any]:
    """Значения полей формы: сохранённый ящик или значения нового ящика.

    Поле «Проверять письма от адресата» нового ящика заполнено значением по
    умолчанию (``noreply-site@rosreestr.ru``); настройки обработки ответов
    в форме ящика не показываются — они общие для раздела.
    """
    if account is None:
        return {
            "host": "",
            "port": str(mail_settings.DEFAULT_PORT),
            "login": "",
            "folder_kind": mail_settings.FOLDER_INBOX,
            "folder": "",
            "sender_filter": mail_settings.DEFAULT_SENDER_FILTER,
        }
    return {
        "host": account.host,
        "port": str(account.port),
        "login": account.login,
        "folder_kind": account.folder_kind,
        "folder": (
            account.folder
            if account.folder_kind == mail_settings.FOLDER_CUSTOM
            else ""
        ),
        "sender_filter": account.sender_filter,
    }


def _mail_form_from_post(
    *,
    host: str,
    port: str,
    login: str,
    folder_kind: str,
    folder: str,
    sender_filter: str,
) -> dict[str, Any]:
    """Введённые значения формы — чтобы вернуть их после ошибки проверки.

    Пароль в черновик не попадает: страница настроек его не показывает,
    иначе он остался бы в исходном коде открытой страницы.
    """
    kind = folder_kind.strip().casefold()
    return {
        "host": host,
        "port": port,
        "login": login,
        "folder_kind": (
            kind if kind in mail_settings.FOLDER_KINDS else mail_settings.FOLDER_INBOX
        ),
        "folder": folder,
        "sender_filter": sender_filter,
    }


def _mail_account_input(
    *,
    host: str,
    port: str,
    login: str,
    password: str,
    folder_kind: str,
    folder: str,
    sender_filter: str,
) -> MailAccountInput:
    """Данные формы ящика: поля ящика, без общих настроек обработки ответов."""
    return MailAccountInput(
        host=host,
        port=port,
        login=login,
        password=password,
        folder_kind=folder_kind,
        folder=folder,
        sender_filter=sender_filter,
    )


def _mailbox_for_check(
    data: MailAccountInput, password: str
) -> mail_receiver.Mailbox:
    """Ящик для проверки доступа к папке при сохранении настроек.

    Пароль передаётся отдельно: при правке пустое поле пароля означает
    «не менять», и проверка должна идти с сохранённым паролем. Папка
    «Входящие» в форме пустая — в IMAP ей соответствует ``INBOX``.
    """
    return mail_receiver.Mailbox(
        host=data.host,
        port=data.port,
        user=data.login,
        password=password,
        folder=data.folder or mail_settings.INBOX_FOLDER,
    )


async def _mail_access_error(mailbox: mail_receiver.Mailbox) -> str | None:
    """Проверяет доступ к ящику и папке: None — доступ есть, иначе причина.

    Проверка блокирующая (IMAP), поэтому выполняется в пуле потоков:
    страница ждёт ответ, но остальные запросы портала не останавливаются.
    Текст причины показывается нотариусу; пароль в него не попадает.
    """
    try:
        status = await run_in_threadpool(mail_receiver.check_mailbox, mailbox)
    except mail_receiver.MailError as exc:
        return str(exc)
    logger.info(
        "Проверка почты: папка «%s» доступна, писем: %s",
        status.folder,
        status.messages,
    )
    return None


async def _render_rosreestr_mail_section(
    request: Request,
    user: User,
    *,
    edit_id: str = "",
    form: dict[str, Any] | None = None,
    processing_form: dict[str, Any] | None = None,
    error: str | None = None,
    created: bool = False,
    updated: bool = False,
    deleted: bool = False,
    activated: bool = False,
    seeded: bool = False,
    checked: bool = False,
    processing_updated: bool = False,
    status_code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    """Рендерит раздел «Ответы из Росреестра» с текущим списком ящиков.

    ``form`` — введённые значения формы ящика после ошибки проверки; без него
    поля заполняются сохранённым ящиком, открытым на правку (``edit_id``).
    ``processing_form`` — введённые значения блока «Обработка ответов» после
    ошибки проверки минут. ``checked`` — сохранение прошло проверку доступа
    к папке. Подписи checkbox читает шаблон, а действующий ящик (сохранённый
    или из mail.env) страница показывает строкой статуса.
    """
    accounts = await run_in_threadpool(mail_settings.list_accounts)
    edit_account = (
        next((item for item in accounts if item.id == edit_id), None)
        if edit_id
        else None
    )
    return _render_settings(
        request,
        user,
        settings_section=SETTINGS_ROSREESTR_MAIL,
        mail_accounts=accounts,
        mail_edit_account=edit_account,
        mail_form=form or _mail_form_values(edit_account),
        mail_active=await run_in_threadpool(mail_settings.effective_account),
        mail_processing=await run_in_threadpool(mail_settings.processing_settings),
        mail_processing_form=processing_form,
        mail_env_available=await run_in_threadpool(mail_settings.env_available),
        mail_url=ROSREESTR_MAIL_URL,
        mail_created=created,
        mail_updated=updated,
        mail_deleted=deleted,
        mail_activated=activated,
        mail_seeded=seeded,
        mail_checked=checked,
        mail_processing_updated=processing_updated,
        error=error,
        status_code=status_code,
    )


@router.get(ROSREESTR_MAIL_URL, response_class=HTMLResponse, response_model=None)
async def settings_rosreestr_mail_page(
    request: Request,
    user: AdminUser,
    created: bool = False,
    updated: bool = False,
    deleted: bool = False,
    activated: bool = False,
    seeded: bool = False,
    checked: bool = False,
    processing: bool = False,
    edit: str = "",
    error: str | None = None,
) -> HTMLResponse:
    """Раздел «Ответы из Росреестра»: ящик, папка с письмами и обработка.

    Ссылка «Изменить» несёт ``?edit=<id>``: форма заполняется сохранённым
    ящиком, пароль при этом остаётся пустым («не менять»). ``checked``
    приходит после сохранения, которое прошло проверку доступа к папке;
    ``processing`` — после сохранения блока «Обработка ответов»;
    ``error`` — после действий с ящиком, которые завершились отказом.
    """
    return await _render_rosreestr_mail_section(
        request,
        user,
        edit_id=edit,
        created=created,
        updated=updated,
        deleted=deleted,
        activated=activated,
        seeded=seeded,
        checked=checked,
        processing_updated=processing,
        error=error,
    )


@router.post(ROSREESTR_MAIL_URL, response_class=HTMLResponse, response_model=None)
async def settings_rosreestr_mail_create(
    request: Request,
    user: AdminUser,
    host: Annotated[str, Form()] = "",
    port: Annotated[str, Form()] = str(mail_settings.DEFAULT_PORT),
    login: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    folder_kind: Annotated[str, Form()] = mail_settings.FOLDER_INBOX,
    folder: Annotated[str, Form()] = "",
    # FastAPI подставляет значение по умолчанию и для пустого поля формы,
    # поэтому адрес по умолчанию задаёт сама форма (``_mail_form_values``),
    # а пустая строка здесь означает «читать все письма».
    sender_filter: Annotated[str, Form()] = "",
    skip_check: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    """Добавляет почтовый ящик Росреестра и возвращается в раздел.

    Перед сохранением портал проверяет доступ к папке: вход в ящик и
    открытие папки только на чтение. Без доступа ящик не сохраняется —
    иначе ошибка в пароле или имени папки всплыла бы позже, при проверке
    почты. ``skip_check`` — кнопка «Сохранить без проверки»: ею пользуются,
    когда почтовый сервер временно недоступен. Настройки обработки ответов
    в форме ящика не задаются: они общие и сохраняются своим блоком.
    """
    form = _mail_form_from_post(
        host=host,
        port=port,
        login=login,
        folder_kind=folder_kind,
        folder=folder,
        sender_filter=sender_filter,
    )
    try:
        data = _mail_account_input(
            host=host,
            port=port,
            login=login,
            password=password,
            folder_kind=folder_kind,
            folder=folder,
            sender_filter=sender_filter,
        )
    except ValidationError as exc:
        return await _render_rosreestr_mail_section(
            request,
            user,
            form=form,
            error=_validation_message(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if not data.password:
        return await _render_rosreestr_mail_section(
            request,
            user,
            form=form,
            error="Пароль обязателен: без него портал не подключится к ящику",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if not skip_check.strip():
        check_error = await _mail_access_error(
            _mailbox_for_check(data, data.password)
        )
        if check_error:
            return await _render_rosreestr_mail_section(
                request,
                user,
                form=form,
                error=(
                    f"Проверка не пройдена: {check_error}. "
                    "Ящик не сохранён — исправьте данные или нажмите "
                    "«Сохранить без проверки»."
                ),
                status_code=status.HTTP_400_BAD_REQUEST,
            )

    try:
        await run_in_threadpool(
            mail_settings.add_account,
            host=data.host,
            port=data.port,
            login=data.login,
            password=data.password,
            folder_kind=data.folder_kind,
            folder=data.folder,
            sender_filter=data.sender_filter,
        )
    except OSError:
        logger.exception("Не удалось сохранить настройки почты Росреестра")
        return await _render_rosreestr_mail_section(
            request,
            user,
            form=form,
            error=(
                "Не удалось сохранить настройку: проверьте права на папку "
                "портала"
            ),
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    query = "created=1" if skip_check.strip() else "created=1&checked=1"
    return RedirectResponse(
        f"{ROSREESTR_MAIL_URL}?{query}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(
    f"{ROSREESTR_MAIL_URL}/{{account_id}}/update",
    response_class=HTMLResponse,
    response_model=None,
)
async def settings_rosreestr_mail_update(
    request: Request,
    user: AdminUser,
    account_id: str,
    host: Annotated[str, Form()] = "",
    port: Annotated[str, Form()] = str(mail_settings.DEFAULT_PORT),
    login: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    folder_kind: Annotated[str, Form()] = mail_settings.FOLDER_INBOX,
    folder: Annotated[str, Form()] = "",
    # Пустая строка — «читать все письма»: FastAPI подставляет значение по
    # умолчанию и для пустого поля формы, поэтому адрес по умолчанию задаёт
    # сама форма при открытии ящика на правку.
    sender_filter: Annotated[str, Form()] = "",
    skip_check: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    """Сохраняет правку ящика; пустой пароль оставляет сохранённый.

    Перед сохранением проверяется доступ к папке — с сохранённым паролем,
    если поле пароля пустое. Без доступа настройки не меняются: иначе
    действующий ящик можно было бы сломать опечаткой в имени папки.
    ``skip_check`` — кнопка «Сохранить без проверки» на время недоступности
    почтового сервера.
    """
    target = await run_in_threadpool(mail_settings.get_account, account_id)
    if target is None:
        return await _render_rosreestr_mail_section(
            request,
            user,
            error="Ящик для изменения не найден",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    form = _mail_form_from_post(
        host=host,
        port=port,
        login=login,
        folder_kind=folder_kind,
        folder=folder,
        sender_filter=sender_filter,
    )
    try:
        data = _mail_account_input(
            host=host,
            port=port,
            login=login,
            password=password,
            folder_kind=folder_kind,
            folder=folder,
            sender_filter=sender_filter,
        )
    except ValidationError as exc:
        return await _render_rosreestr_mail_section(
            request,
            user,
            edit_id=account_id,
            form=form,
            error=_validation_message(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    # Пустое поле пароля означает «не менять»: проверка идёт с сохранённым
    password = data.password or target.password
    if not skip_check.strip():
        check_error = await _mail_access_error(_mailbox_for_check(data, password))
        if check_error:
            return await _render_rosreestr_mail_section(
                request,
                user,
                edit_id=account_id,
                form=form,
                error=(
                    f"Проверка не пройдена: {check_error}. "
                    "Изменения не сохранены — исправьте данные или нажмите "
                    "«Сохранить без проверки»."
                ),
                status_code=status.HTTP_400_BAD_REQUEST,
            )

    try:
        saved = await run_in_threadpool(
            mail_settings.update_account,
            account_id,
            host=data.host,
            port=data.port,
            login=data.login,
            password=data.password,
            folder_kind=data.folder_kind,
            folder=data.folder,
            sender_filter=data.sender_filter,
        )
    except OSError:
        logger.exception("Не удалось сохранить настройки почты Росреестра")
        return await _render_rosreestr_mail_section(
            request,
            user,
            edit_id=account_id,
            form=form,
            error=(
                "Не удалось сохранить настройку: проверьте права на папку "
                "портала"
            ),
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    if not saved:
        return await _render_rosreestr_mail_section(
            request,
            user,
            error="Ящик для изменения не найден",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    query = "updated=1" if skip_check.strip() else "updated=1&checked=1"
    return RedirectResponse(
        f"{ROSREESTR_MAIL_URL}?{query}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(
    f"{ROSREESTR_MAIL_URL}/processing",
    response_class=HTMLResponse,
    response_model=None,
)
async def settings_rosreestr_mail_processing(
    request: Request,
    user: AdminUser,
    auto_link: Annotated[str, Form()] = "",
    auto_copy_to_case: Annotated[str, Form()] = "",
    rename_archive_members: Annotated[str, Form()] = "",
    auto_check: Annotated[str, Form()] = "",
    auto_check_minutes: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    """Сохраняет блок «Обработка ответов»: общие настройки раздела.

    Чек-боксы приходят строкой «1» или не приходят вовсе (снятая галка).
    Поле «минут» при снятой галке «Проверять почту автоматически» заблокировано
    и не отправляется — пустое значение сохраняет прежний интервал. Доступ
    к почтовому серверу здесь не проверяется: ящик эти настройки не меняют.
    Галка автопроверки и интервал применяются сразу после сохранения:
    планировщик перезапускается здесь же (rosreestr_scheduler.reload_scheduler),
    перезапускать портал не нужно.
    """
    current = await run_in_threadpool(mail_settings.processing_settings)
    form = {
        "auto_link": bool(auto_link.strip()),
        "auto_copy_to_case": bool(auto_copy_to_case.strip()),
        "rename_archive_members": bool(rename_archive_members.strip()),
        "auto_check": bool(auto_check.strip()),
        "auto_check_minutes": auto_check_minutes.strip()
        or str(current.auto_check_minutes),
    }
    try:
        data = MailProcessingInput(**form)
    except ValidationError as exc:
        return await _render_rosreestr_mail_section(
            request,
            user,
            processing_form=form,
            error=_validation_message(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    try:
        await run_in_threadpool(
            mail_settings.save_processing_settings,
            auto_link=data.auto_link,
            auto_copy_to_case=data.auto_copy_to_case,
            rename_archive_members=data.rename_archive_members,
            auto_check=data.auto_check,
            auto_check_minutes=data.auto_check_minutes
            or current.auto_check_minutes,
        )
    except OSError:
        logger.exception(
            "Не удалось сохранить настройки обработки ответов Росреестра"
        )
        return await _render_rosreestr_mail_section(
            request,
            user,
            processing_form=form,
            error=(
                "Не удалось сохранить настройку: проверьте права на папку "
                "портала"
            ),
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    # Галка автопроверки и интервал вступают в силу сразу после нажатия
    # «Сохранить настройки обработки»: планировщик перезапускается здесь же,
    # перезапуск портала не нужен
    try:
        rosreestr_scheduler.reload_scheduler()
    except Exception:  # noqa: BLE001 — настройки уже сохранены
        logger.exception(
            "Не удалось перезапустить автопроверку почты Росреестра"
        )
    return RedirectResponse(
        f"{ROSREESTR_MAIL_URL}?processing=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(f"{ROSREESTR_MAIL_URL}/{{account_id}}/delete", response_model=None)
async def settings_rosreestr_mail_delete(
    user: AdminUser, account_id: str
) -> RedirectResponse:
    """Удаляет ящик из настроек: письма в нём портал больше не читает."""
    removed = await run_in_threadpool(mail_settings.delete_account, account_id)
    query = "deleted=1" if removed else urlencode({"error": "Ящик уже удалён"})
    return RedirectResponse(
        f"{ROSREESTR_MAIL_URL}?{query}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(f"{ROSREESTR_MAIL_URL}/{{account_id}}/active", response_model=None)
async def settings_rosreestr_mail_activate(
    user: AdminUser, account_id: str
) -> RedirectResponse:
    """Делает ящик основным: его читает кнопка «Проверить почту»."""
    activated = await run_in_threadpool(mail_settings.set_active, account_id)
    query = "activated=1" if activated else urlencode({"error": "Ящик не найден"})
    return RedirectResponse(
        f"{ROSREESTR_MAIL_URL}?{query}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(
    f"{ROSREESTR_MAIL_URL}/from-env",
    response_class=HTMLResponse,
    response_model=None,
)
async def settings_rosreestr_mail_from_env(
    request: Request,
    user: AdminUser,
) -> HTMLResponse | RedirectResponse:
    """Переносит ящик из mail.env в настройки портала — для правки в разделе."""
    account_id = await run_in_threadpool(mail_settings.seed_from_env)
    if account_id is None:
        return await _render_rosreestr_mail_section(
            request,
            user,
            error=(
                "mail.env не заполнен: переносить нечего — заполните поля "
                "формы вручную"
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return RedirectResponse(
        f"{ROSREESTR_MAIL_URL}?seeded=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


