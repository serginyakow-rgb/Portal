"""Маршруты модуля «Задачи»: доска, формы карточки, перемещение и корзина.

Префикс адресов (/tasks) задаётся при подключении роутера в app/main.py,
поэтому внутри модуля пути указаны без префикса.
"""
import logging
from datetime import date
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.database import get_db
from app.core.sync import mark_fragment
from app.core.templating import render, render_partial
from app.modules.auth.dependencies import CurrentUser
from app.modules.auth.models import User
from app.modules.auth.service import list_users
from app.modules.google_calendar import service as google_calendar
from app.modules.settings import service as settings_service
from app.modules.tasks.models import Contact
from app.modules.tasks.schemas import (
    BoardState,
    ContactInput,
    STATUS_CLASSES,
    STATUS_LABELS,
    STATUS_ORDER,
    TaskCreate,
    TaskMove,
    TaskMoveResult,
    TaskRead,
    TaskUpdate,
)
from app.modules.tasks.service import (
    archive_task,
    board_version,
    count_menu_badge,
    count_tasks_by_assignee,
    count_trash,
    create_contact,
    create_task,
    delete_contact,
    get_contact,
    get_task,
    group_by_status,
    list_board,
    list_contacts,
    list_trash,
    move_task,
    purge_task,
    read_task,
    restore_task,
    task_progress,
    update_contact,
    update_task,
)

router = APIRouter(tags=["tasks"])

logger = logging.getLogger(__name__)

# Значение active_menu для подсветки пункта «Задачи» в левом меню
MENU_TASKS = "tasks"


def _validation_message(exc: ValidationError) -> str:
    """Возвращает первое сообщение об ошибке валидации в читаемом виде."""
    message = str(exc.errors()[0].get("msg", "Некорректные данные"))
    return message.removeprefix("Value error, ")


def _to_int(value: str | None) -> int:
    """Число из поля формы; пустое или мусорное значение считается нулём."""
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _filter_assignee(value: str | None) -> int | None:
    """Исполнитель из фильтра доски; пустое значение — все сотрудники.

    Значение приходит из адреса строкой: пустой пункт списка («Все
    сотрудники») раньше попадал в int-параметр FastAPI, и доска отвечала
    ошибкой 422 int_parsing вместо всех карточек. Мусор в адресе тоже
    считаем отсутствием фильтра.
    """
    try:
        return int(value) if value and value.strip() else None
    except (TypeError, ValueError):
        return None


def _board_filters(assignee_id: int | None, query: str) -> str:
    """Строка фильтров доски для адреса: ``assignee=…&q=…``.

    Форма правки несёт её в своём адресе, поэтому после сохранения доска
    открывается с прежними «Исполнителем» и «Поиском». Пустой ``assignee=``
    — «Все сотрудники»; параметр остаётся в адресе всегда, иначе index_page
    подставит текущего сотрудника вместо выбранного фильтра.
    """
    return urlencode({"assignee": "" if assignee_id is None else assignee_id, "q": query})


def _checked_items(names: list[str] | None) -> dict[str, bool]:
    """Отмеченные пункты чек-листа: чужие для шаблона пункты отбросит форма."""
    return {name: True for name in names or []}


async def _card_type_options(
    db: AsyncSession,
) -> tuple[dict[str, str], dict[str, list[str]], str]:
    """Пункты списка «Тип задачи» и наборы чек-боксов — из шаблонов карточек.

    Шаблоны читает раздел «Настройки» → «Шаблоны карточек для раздела
    «Задачи»» (`settings.service.list_card_templates` — сортировка по названию),
    поэтому список «Тип задачи» идёт по алфавиту и совпадает с настройками.
    Ключ словарей — id шаблона строкой: он же уходит в `Task.card_type`
    (колонка `String(20)`, id любой длины помещается).

    Возвращает ``(подписи, наборы пунктов, значение по умолчанию)``. По
    умолчанию выбран первый шаблон по алфавиту — с него открываются окно
    «Новая карточка» и страница /tasks/create. Пустой словарь подписей
    означает, что шаблонов в настройках нет: карточку создать нельзя,
    форма показывает предупреждение «Добавьте хотя бы один шаблон».
    """
    templates = await settings_service.list_card_templates(db)
    labels = {str(template.id): template.title for template in templates}
    checklists = {str(template.id): list(template.checks or []) for template in templates}
    return labels, checklists, next(iter(labels), "")


def _keep_checklist(
    checked: dict[str, bool],
    allowed: list[str] | None,
) -> dict[str, bool]:
    """Оставляет в чек-листе только пункты выбранного шаблона.

    ``allowed is None`` — набор не найден (значение карточки старше списка
    шаблонов): пункты не трогаем, встроенные типы разбирает схема `_TaskForm`.
    Отметки пунктов, которых в шаблоне нет, теряются — как и раньше при
    смене типа карточки.
    """
    if allowed is None:
        return checked
    return {name: bool(checked.get(name)) for name in allowed}


async def _render_board(
    request: Request,
    db: AsyncSession,
    user: User,
    *,
    assignee_id: int | None = None,
    query: str = "",
    show_all: bool = False,
    saved: bool = False,
    deleted: bool = False,
    gcal: str = "",
    edited: bool = False,
    moved: str = "",
    error: str | None = None,
    status_code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    """Рендерит доску: столбцы и фильтр по исполнителю.

    Выбранный сотрудник показывает свои карточки и карточки без исполнителя
    (см. list_board); пустой фильтр — вся доска.

    `moved` — куда карточка переехала при сохранении правки (`queue`, когда
    сняли исполнителя): об этом доска сообщает над столбцами.

    `edited` — событие Google Календаря создало окно правки: доска подписывает
    сообщение словами «Изменения сохранены» (см. tasks/index.html).
    """
    users = await list_users(db)
    # Неизвестный фильтр (сотрудника удалили) сбрасываем: доска показывается целиком
    if assignee_id is not None and all(employee.id != assignee_id for employee in users):
        assignee_id = None
    # Версия доски — до выборки карточек: страница показывает ровно то
    # состояние, отпечаток которого попал в data-board-version (см. task_board)
    version = await board_version(db, users)
    # Столбцы: до BOARD_COLUMN_LIMIT карточек в каждом (ссылка «Показать все»
    # открывает страницу с ?all=1). totals — полное число карточек столбца
    page = await list_board(
        db,
        assignee_id=assignee_id,
        query=query,
        include_all=show_all,
    )
    # Справочник контактов — для окна выбора у поля «Контакт» в окне
    # «Новая карточка» (кнопка справа от поля, js/tasks.js). Список берётся
    # при каждой отрисовке доски: контакты, добавленные в разделе
    # «Контакты», видны после её обновления.
    contacts = await list_contacts(db)
    # Список «Тип задачи» и наборы чек-боксов обоих окон карточки — шаблоны
    # из настроек (Настройки → «Шаблоны карточек для раздела «Задачи»»)
    card_types, checklists, default_card_type = await _card_type_options(db)
    # Сколько задач закреплено за каждым сотрудником — для окна по шестерёнке.
    # Окно есть только у роли «Нотариус» (admin), поэтому и запрос нужен лишь ей.
    assignee_counts = await count_tasks_by_assignee(db) if user.role == "admin" else {}
    return render(
        request,
        "tasks/index.html",
        user=user,
        active_menu=MENU_TASKS,
        columns=group_by_status(page.tasks),
        totals=page.totals,
        show_all=show_all,
        version=version,
        status_labels=STATUS_LABELS,
        status_order=STATUS_ORDER,
        status_classes=STATUS_CLASSES,
        today=date.today(),
        users=users,
        assignee_id=assignee_id,
        query=query,
        assignee_counts=assignee_counts,
        # Контакты справочника — список окна выбора у поля «Контакт»
        contacts=contacts,
        # Фильтры в адресе окна правки: после сохранения доска откроется с ними
        board_filters=_board_filters(assignee_id, query),
        card_types=card_types,
        checklists=checklists,
        default_card_type=default_card_type,
        # Блок «Добавить в Google календарь» в модальном окне: только при
        # настроенной связи (Настройки → Связь с Google Календарём)
        google_calendar_connected=google_calendar.is_connected(),
        # Время события по умолчанию — то же, что подставит TaskCreate
        goog_cal_time=google_calendar.DEFAULT_EVENT_TIME,
        saved=saved,
        deleted=deleted,
        gcal=gcal,
        edited=edited,
        moved=moved,
        error=error,
        status_code=status_code,
    )


async def _render_trash(
    request: Request,
    db: AsyncSession,
    user: User,
    *,
    restored: bool = False,
    purged: bool = False,
    error: str | None = None,
    status_code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    """Рендерит страницу корзины: удалённые карточки, возврат и удаление.

    Кроме самих карточек страница несёт окно «Просмотр карточки»: оно собрано
    из тех же частей полей, что окно правки (_form_fields_main.html и
    _form_fields_extra.html), поэтому в контекст идут сотрудники и шаблоны
    карточек («Настройки» → «Шаблоны карточек для раздела «Задачи»») — так же,
    как у доски (_render_board). Значения полей кладёт js/tasks.js из data-task
    карточки, а поля он же отключает: окно только для просмотра.
    """
    card_types, checklists, default_card_type = await _card_type_options(db)
    return render(
        request,
        "tasks/trash.html",
        user=user,
        active_menu=MENU_TASKS,
        trash=await list_trash(db),
        trash_count=await count_trash(db),
        users=await list_users(db),
        card_types=card_types,
        checklists=checklists,
        default_card_type=default_card_type,
        restored=restored,
        purged=purged,
        error=error,
        status_code=status_code,
    )


async def _render_contacts(
    request: Request,
    db: AsyncSession,
    user: User,
    *,
    edit_contact: Contact | None = None,
    created: bool = False,
    updated: bool = False,
    deleted: bool = False,
    error: str | None = None,
    status_code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    """Рендерит справочник контактов: список и панель формы под ним.

    `edit_contact` переводит форму в режим правки выбранной строки: адрес
    `?edit=<id>` приходит из ссылки «Изменить» в списке.
    """
    return render(
        request,
        "tasks/contacts.html",
        user=user,
        active_menu=MENU_TASKS,
        contacts=await list_contacts(db),
        edit_contact=edit_contact,
        created=created,
        updated=updated,
        deleted=deleted,
        error=error,
        status_code=status_code,
    )


async def _render_task_form(
    request: Request,
    db: AsyncSession,
    user: User,
    *,
    users: list[User],
    task: TaskRead | None = None,
    title: str = "",
    contact: str = "",
    due_date: str = "",
    description: str = "",
    assignee_id: int | None = None,
    card_type: str = "",
    checklist: dict[str, bool] | None = None,
    goog_cal: bool = False,
    goog_cal_time: str = google_calendar.DEFAULT_EVENT_TIME,
    error: str | None = None,
    status_code: int = status.HTTP_200_OK,
    board_filters: str = "",
) -> HTMLResponse:
    """Рендерит форму карточки: создание и правку.

    Список «Тип задачи» и наборы чек-боксов берутся из шаблонов карточек
    в настройках (`_card_type_options`) — те же, что у окон доски, поэтому
    страница /tasks/create и /tasks/update/{id} показывает тот же список.
    Пустой ``card_type`` означает «тип по умолчанию» — первый шаблон
    по алфавиту, так открывается «Новая карточка».
    """
    card_types, checklists, default_card_type = await _card_type_options(db)
    items = checklist if checklist is not None else {}
    return render(
        request,
        "tasks/form.html",
        user=user,
        active_menu=MENU_TASKS,
        users=users,
        task=task,
        title=title,
        contact=contact,
        due_date=due_date,
        description=description,
        assignee_id=assignee_id,
        card_type=card_type,
        checklist=items,
        card_types=card_types,
        checklists=checklists,
        default_card_type=default_card_type,
        status_labels=STATUS_LABELS,
        # Блок «Добавить в Google календарь» рядом со «Сроком» (см. _render_board).
        # Отметка и время возвращаются в форму, если карточку не удалось сохранить
        google_calendar_connected=google_calendar.is_connected(),
        goog_cal=goog_cal,
        goog_cal_time=goog_cal_time,
        board_filters=board_filters,
        error=error,
        status_code=status_code,
    )


@router.get("/", response_class=HTMLResponse, response_model=None)
async def index_page(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
    assignee: str | None = None,
    q: str = "",
    saved: bool = False,
    deleted: bool = False,
    gcal: str = "",
    edited: bool = False,
    moved: str = "",
    all: bool = False,
) -> HTMLResponse:
    """Доска задач: четыре столбца и фильтры (исполнитель и поиск).

    «Все сотрудники» (пустой `?assignee=`) — вся доска; конкретный
    сотрудник — его карточки и карточки без исполнителя.

    ``?all=1`` снимает ограничение на число карточек в столбце: ссылку
    «Показать все» шаблон выводит только тогда, когда столбец урезан
    (BOARD_COLUMN_LIMIT).

    При входе в раздел (адрес без параметров, например пункт меню «Задачи»)
    в фильтре «Исполнитель» подставляется текущий сотрудник: доска сразу
    показывает его карточки и карточки без исполнителя. Туда же ведёт кнопка
    «Сброс» — она очищает поиск и возвращает фильтр к текущему сотруднику.
    Переходы после действий (`?saved=`, `?deleted=`, `?gcal=`, `?edited=`,
    `?moved=`) и поиск (`?q=`) фильтр не подставляют — на экране остаётся то,
    что записано в адресе.
    """
    # «Вход в раздел» — адрес без параметров: подставляем авторизованного
    # сотрудника. Пустой `?assignee=` (пункт «Все сотрудники») и любой
    # другой параметр означают осознанный выбор — адрес не переписываем.
    if assignee is None and not any((q, saved, deleted, gcal, moved, all)):
        assignee_id = user.id
    else:
        assignee_id = _filter_assignee(assignee)
    return await _render_board(
        request,
        db,
        user,
        assignee_id=assignee_id,
        query=q,
        saved=saved,
        deleted=deleted,
        gcal=gcal,
        edited=edited,
        moved=moved,
        show_all=all,
    )


@router.get("/state", response_model=BoardState)
async def task_state(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
    response: Response,
) -> BoardState:
    """Состояние доски для синхронизации экранов сотрудников (js/sync.js).

    Скрипт спрашивает адрес каждые несколько секунд и сравнивает ``version``
    с той, что показывает страница. Разошлись — он забирает столбцы у
    ``GET /tasks/board``; совпали — обновляет только числа метки «Задачи»
    и окна «Задачи по сотрудникам»: они зависят и от карточек вне текущего
    фильтра (чужие карточки, «Готово»), поэтому обновляются на каждом опросе.
    Фильтры доски на версию не влияют — отпечаток общий для всей доски
    (service.board_version).

    Числа метки уже посчитала middleware tasks_menu_badge (она выполняется
    на каждый GET и кладёт их в request.state.tasks_badge), поэтому второго
    запроса нет — только запасной расчёт, если middleware не выполнялась.
    Числа окна по сотрудникам нужны одной роли «Нотариус» — как и на доске
    (count_tasks_by_assignee вызывается только для admin).

    Доступ — только вошедшему сотруднику: истёкшая сессия даёт 401 → 303
    на страницу входа, а js/sync.js на редирект отвечает перезагрузкой
    страницы, а не вставкой формы входа в доску.
    """
    users = await list_users(db)
    badge = getattr(request.state, "tasks_badge", None) or await count_menu_badge(db, user.id)
    # Ответ не кешируется: версия должна быть свежей на каждый опрос
    response.headers["Cache-Control"] = "no-store"
    return BoardState(
        version=await board_version(db, users),
        menu_unassigned=badge.unassigned,
        menu_mine=badge.mine,
        menu_due_soon=badge.due_soon,
        assignee_counts=await count_tasks_by_assignee(db) if user.role == "admin" else {},
    )


@router.get("/board", response_class=HTMLResponse, response_model=None)
async def task_board(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
    assignee: str | None = None,
    q: str = "",
    all: bool = False,
) -> Response:
    """Столбцы доски фрагментом: js/sync.js подменяет ими доску без перезагрузки.

    Разметка одна с доской — столбцы лежат в ``tasks/_board.html``, его же
    подключает ``tasks/index.html``. Ответ несёт заголовок ``X-Section-Version``
    (``core.sync.VERSION_HEADER``) — версию ровно этой разметки: клиент
    запоминает её и сверяет со следующим опросом ``GET /tasks/state``.

    Фильтры приходят из data-атрибутов доски (``data-board-assignee``,
    ``data-board-query``), поэтому «текущего сотрудника» сервер здесь
    не подставляет: пустой ``assignee`` — «Все сотрудники», как явный пустой
    параметр в адресе страницы. Неизвестный сотрудник (его удалили) сбрасывает
    фильтр — так же поступает _render_board.

    Версия считается до выборки карточек: иначе между отпечатком и разметкой
    могла бы встать чужая правка, и клиент запомнил бы версию новее той
    разметки, которую получил, — изменение потерялось бы до следующего.

    Параметр user — зависимость авторизации: фрагмент отдаётся только
    вошедшему сотруднику.
    """
    users = await list_users(db)
    assignee_id = _filter_assignee(assignee)
    if assignee_id is not None and all(employee.id != assignee_id for employee in users):
        assignee_id = None
    version = await board_version(db, users)
    # Лимит столбца и totals — как у страницы: фрагмент обязан повторять доску
    # один в один, иначе после обновления карточки урезанного столбца пропали бы
    page = await list_board(db, assignee_id=assignee_id, query=q, include_all=all)
    return mark_fragment(
        render_partial(
            request,
            "tasks/_board.html",
            columns=group_by_status(page.tasks),
            totals=page.totals,
            show_all=all,
            status_labels=STATUS_LABELS,
            status_order=STATUS_ORDER,
            status_classes=STATUS_CLASSES,
            today=date.today(),
            board_filters=_board_filters(assignee_id, q),
        ),
        version,
    )


@router.get("/trash", response_class=HTMLResponse, response_model=None)
async def trash_page(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
    restored: bool = False,
    purged: bool = False,
) -> HTMLResponse:
    """Корзина: удалённые карточки, возврат на доску и окончательное удаление."""
    return await _render_trash(request, db, user, restored=restored, purged=purged)


@router.get("/create", response_class=HTMLResponse, response_model=None)
async def task_create_form(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
    card_type: str = "",
) -> HTMLResponse:
    """Форма новой карточки: тип можно задать заранее в адресе.

    Тип — id шаблона карточки из настроек; неизвестное значение заменяется
    первым шаблоном по алфавиту.
    """
    card_types, _, default_card_type = await _card_type_options(db)
    kind = card_type if card_type in card_types else default_card_type
    return await _render_task_form(
        request,
        db,
        user,
        users=await list_users(db),
        card_type=kind,
    )


@router.post("/create", response_class=HTMLResponse, response_model=None)
async def task_create(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
    title: Annotated[str, Form()] = "",
    contact: Annotated[str, Form()] = "",
    due_date: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    assignee_id: Annotated[str, Form()] = "",
    card_type: Annotated[str, Form()] = "",
    checklist: Annotated[list[str] | None, Form()] = None,
    goog_cal: Annotated[str, Form(alias="GoogCal")] = "",
    goog_cal_time: Annotated[str, Form(alias="GoogCalTime")] = google_calendar.DEFAULT_EVENT_TIME,
) -> HTMLResponse | RedirectResponse:
    """Создаёт карточку: она встаёт в конец столбца «На очереди».

    Если отмечен чекбокс «Добавить в Google календарь», после сохранения
    карточки создаётся событие: заголовок — из «Заголовка карточки», дата —
    из «Срока», время — из поля времени, описание — из «Контакта»
    и «Описания». Сбой календаря карточку не отменяет: она уже записана,
    а на доске появляется предупреждение.
    """
    users = await list_users(db)
    card_types, checklists, default_card_type = await _card_type_options(db)
    # Шаблонов в настройках нет: список «Тип задачи» пуст, карточку не создаём
    if not card_types:
        return await _render_task_form(
            request,
            db,
            user,
            users=users,
            title=title,
            contact=contact,
            due_date=due_date,
            description=description,
            assignee_id=_to_int(assignee_id) or None,
            checklist=_checked_items(checklist),
            goog_cal=bool(goog_cal),
            goog_cal_time=goog_cal_time,
            error="Добавьте хотя бы один шаблон",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    # Тип — id шаблона карточки; неизвестное значение заменяем типом
    # по умолчанию, а в чек-листе оставляем только пункты этого шаблона
    kind = card_type if card_type in card_types else default_card_type
    checked = _keep_checklist(_checked_items(checklist), checklists.get(kind))
    try:
        data = TaskCreate(
            title=title,
            contact=contact,
            due_date=due_date,
            description=description,
            assignee_id=assignee_id,
            card_type=kind,
            checklist=checked,
        )
    except ValidationError as exc:
        return await _render_task_form(
            request,
            db,
            user,
            users=users,
            title=title,
            contact=contact,
            due_date=due_date,
            description=description,
            assignee_id=_to_int(assignee_id) or None,
            card_type=kind,
            checklist=checked,
            goog_cal=bool(goog_cal),
            goog_cal_time=goog_cal_time,
            error=_validation_message(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if data.assignee_id is not None and all(item.id != data.assignee_id for item in users):
        return await _render_task_form(
            request,
            db,
            user,
            users=users,
            title=title,
            contact=contact,
            due_date=due_date,
            description=description,
            assignee_id=data.assignee_id,
            card_type=data.card_type,
            checklist=checked,
            goog_cal=bool(goog_cal),
            goog_cal_time=goog_cal_time,
            error="Выбранный исполнитель не найден",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    await create_task(db, data, created_by=user.id)

    # Отметка «Добавить в Google календарь»: событие создаётся после записи
    # карточки, чтобы сбой календаря не отменял уже введённые данные
    if not goog_cal:
        return RedirectResponse("/tasks/?saved=1", status_code=status.HTTP_303_SEE_OTHER)

    # Без срока событию некуда встать — карточка сохранена, событие пропущено
    if data.due_date is None:
        return RedirectResponse(
            "/tasks/?saved=1&gcal=no_date", status_code=status.HTTP_303_SEE_OTHER
        )

    try:
        # Google отвечает секундами: запрос уходит в пул потоков, чтобы доска
        # и остальные страницы портала не ждали календарь (как в настройках)
        event = await run_in_threadpool(
            google_calendar.create_task_event,
            data.title,
            data.due_date,
            goog_cal_time,
            data.contact,
            data.description,
        )
    except google_calendar.GoogleCalendarError as exc:
        logger.warning("Событие карточки «%s» не создано: %s", data.title, exc)
        return RedirectResponse(
            "/tasks/?saved=1&gcal=failed", status_code=status.HTTP_303_SEE_OTHER
        )

    logger.info("Событие карточки «%s» создано: %s", data.title, event["html_link"])
    return RedirectResponse(
        "/tasks/?saved=1&gcal=created", status_code=status.HTTP_303_SEE_OTHER
    )


@router.get("/update/{task_id}", response_class=HTMLResponse, response_model=None)
async def task_edit_form(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
    task_id: int,
    assignee: str | None = None,
    q: str = "",
) -> HTMLResponse:
    """Форма правки карточки: заполняется текущими значениями.

    Фильтры доски (`?assignee=&q=`) уходят в адрес формы, поэтому после
    сохранения доска откроется с прежними «Исполнителем» и «Поиском».
    """
    task = await read_task(db, task_id)
    if task is None:
        return await _render_board(
            request,
            db,
            user,
            error="Карточка не найдена",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return await _render_task_form(
        request,
        db,
        user,
        users=await list_users(db),
        task=task,
        title=task.title,
        contact=task.contact or "",
        due_date=task.due_date.isoformat() if task.due_date else "",
        description=task.description or "",
        assignee_id=task.assignee_id,
        card_type=task.card_type,
        checklist=task.checklist,
        board_filters=_board_filters(_filter_assignee(assignee), q),
    )


@router.post("/update/{task_id}", response_class=HTMLResponse, response_model=None)
async def task_update(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
    task_id: int,
    title: Annotated[str, Form()] = "",
    contact: Annotated[str, Form()] = "",
    due_date: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    assignee_id: Annotated[str, Form()] = "",
    card_type: Annotated[str, Form()] = "",
    checklist: Annotated[list[str] | None, Form()] = None,
    goog_cal: Annotated[str, Form(alias="GoogCal")] = "",
    goog_cal_time: Annotated[str, Form(alias="GoogCalTime")] = google_calendar.DEFAULT_EVENT_TIME,
    assignee: str | None = None,
    q: str = "",
) -> HTMLResponse | RedirectResponse:
    """Сохраняет поля карточки; столбец меняет доска или поле «Выполняет».

    Поле «Выполняет» меняет столбец само (service.update_task): «Не выбран»
    возвращает карточку в «На очереди», а карточку из «На очереди»,
    сохранённую с исполнителем, переводит в «В работе». Оба перехода доска
    сообщает над столбцами, иначе карточка молча исчезла бы из своего столбца:
    в адрес возврата добавляется `moved=queue` или `moved=in_progress`
    (tasks/index.html).

    Отметка «Добавить в Google календарь» из окна правки обрабатывается так же,
    как при создании карточки (task_create): событие создаётся после сохранения,
    а его сбой правку не отменяет.
    """
    task = await get_task(db, task_id)
    if task is None:
        return await _render_board(
            request,
            db,
            user,
            error="Карточка не найдена",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    users = await list_users(db)
    card_types, checklists, default_card_type = await _card_type_options(db)
    # Фильтры доски из адреса (их передают окно правки и страница карточки):
    # после сохранения возвращаемся на доску с теми же фильтрами
    board_filters = _board_filters(_filter_assignee(assignee), q)
    if card_types:
        # Тип — id шаблона карточки; неизвестное значение (карточка старше
        # списка шаблонов) заменяем типом по умолчанию, а в чек-листе
        # оставляем только пункты выбранного шаблона
        kind = card_type if card_type in card_types else default_card_type
        checked = _keep_checklist(_checked_items(checklist), checklists.get(kind))
    else:
        # Шаблонов в настройках нет: список «Тип задачи» пуст, поэтому тип
        # и чек-лист карточки оставляем как есть — иначе сохранение стёрло бы их
        kind = task.card_type
        checked = dict(task.checklist or {})
    try:
        data = TaskUpdate(
            title=title,
            contact=contact,
            due_date=due_date,
            description=description,
            assignee_id=assignee_id,
            card_type=kind,
            checklist=checked,
        )
    except ValidationError as exc:
        return await _render_task_form(
            request,
            db,
            user,
            users=users,
            task=await read_task(db, task_id),
            title=title,
            contact=contact,
            due_date=due_date,
            description=description,
            assignee_id=_to_int(assignee_id) or None,
            card_type=kind,
            checklist=checked,
            board_filters=board_filters,
            error=_validation_message(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if data.assignee_id is not None and all(item.id != data.assignee_id for item in users):
        return await _render_task_form(
            request,
            db,
            user,
            users=users,
            task=await read_task(db, task_id),
            title=title,
            contact=contact,
            due_date=due_date,
            description=description,
            assignee_id=data.assignee_id,
            card_type=data.card_type,
            checklist=checked,
            board_filters=board_filters,
            error="Выбранный исполнитель не найден",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    before_status = task.status
    updated = await update_task(db, task, data)
    # Сохранение сменило столбец: снятый исполнитель вернул карточку в
    # «На очереди», выбранный у карточки из очереди — перевёл в «В работе».
    # Доска скажет об этом над столбцами (tasks/index.html)
    moved = f"&moved={updated.status}" if updated.status != before_status else ""
    redirect_url = f"/tasks/?{board_filters}&saved=1{moved}"

    # Отметка «Добавить в Google календарь» из окна правки: правила те же, что
    # у окна создания (task_create). Событие создаётся после записи карточки,
    # чтобы сбой календаря не отменял уже введённые данные; edited=1 — событие
    # создало окно правки, и доска подпишет сообщение словами «Изменения
    # сохранены» (tasks/index.html)
    if not goog_cal:
        return RedirectResponse(redirect_url, status_code=status.HTTP_303_SEE_OTHER)

    gcal_url = f"{redirect_url}&edited=1"
    # Срок пуст — событию некуда встать: карточка сохранена, событие пропущено
    if data.due_date is None:
        return RedirectResponse(
            f"{gcal_url}&gcal=no_date", status_code=status.HTTP_303_SEE_OTHER
        )

    try:
        event = await run_in_threadpool(
            google_calendar.create_task_event,
            data.title,
            data.due_date,
            goog_cal_time,
            data.contact,
            data.description,
        )
    except google_calendar.GoogleCalendarError as exc:
        logger.warning("Событие карточки «%s» не создано: %s", data.title, exc)
        return RedirectResponse(
            f"{gcal_url}&gcal=failed", status_code=status.HTTP_303_SEE_OTHER
        )

    logger.info("Событие карточки «%s» создано: %s", data.title, event["html_link"])
    return RedirectResponse(f"{gcal_url}&gcal=created", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/delete/{task_id}", response_class=HTMLResponse, response_model=None)
async def task_delete(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
    task_id: int,
    assignee: str | None = None,
    q: str = "",
) -> HTMLResponse | RedirectResponse:
    """Убирает карточку в корзину: восстановить можно со страницы корзины.

    Фильтры доски (`?assignee=&q=`) приходят из адреса удаления: их несут
    data-task-delete-url карточки и formaction кнопки «Удалить карточку»
    (board_filters). Поэтому после удаления доска открывается с прежними
    «Исполнителем» и «Поиском»: index_page при `?deleted=` фильтр
    не подставляет. Без фильтров в адресе возврат прежний — /tasks/?deleted=1.
    """
    task = await get_task(db, task_id)
    if task is None:
        return await _render_board(
            request,
            db,
            user,
            error="Карточка не найдена",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    if task.deleted_at is None:
        await archive_task(db, task)
    address = "/tasks/?deleted=1"
    if assignee is not None:
        address = f"/tasks/?{_board_filters(_filter_assignee(assignee), q)}&deleted=1"
    return RedirectResponse(address, status_code=status.HTTP_303_SEE_OTHER)


@router.post("/restore/{task_id}", response_class=HTMLResponse, response_model=None)
async def task_restore(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
    task_id: int,
) -> HTMLResponse | RedirectResponse:
    """Возвращает карточку из корзины в конец её столбца."""
    task = await get_task(db, task_id)
    if task is None:
        return await _render_trash(
            request,
            db,
            user,
            error="Карточка не найдена",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    if task.deleted_at is not None:
        await restore_task(db, task)
    return RedirectResponse("/tasks/trash?restored=1", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/purge/{task_id}", response_class=HTMLResponse, response_model=None)
async def task_purge(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
    task_id: int,
) -> HTMLResponse | RedirectResponse:
    """Удаляет карточку из корзины окончательно: активную карточку не трогает."""
    task = await get_task(db, task_id)
    if task is None:
        return await _render_trash(
            request,
            db,
            user,
            error="Карточка не найдена",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    if task.deleted_at is None:
        return await _render_trash(
            request,
            db,
            user,
            error="Удалить навсегда можно только карточку из корзины",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    await purge_task(db, task)
    return RedirectResponse("/tasks/trash?purged=1", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/move/{task_id}", response_model=TaskMoveResult)
async def task_move(
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
    task_id: int,
    payload: TaskMove,
) -> TaskMoveResult:
    """Переносит карточку по доске: короткий ответ для перетаскивания без перезагрузки.

    Параметр user — зависимость авторизации: перемещать может только вошедший
    сотрудник, отдельных прав на карточки у модуля нет. Если карточку вытащили
    из «На очереди», исполнителем становится этот сотрудник, а перенос в
    «На очереди» исполнителя снимает (move_task), поэтому в ответе возвращается
    исполнитель — доска обновляет его имя в карточке без перезагрузки.

    Здесь же пересчитывается метка «Задачи» в левом меню (count_menu_badge):
    перенос меняет её числа, а страница не перезагружается — без этих полей
    метка оставалась бы старой до следующей загрузки. Считаем после коммита
    переноса, в той же сессии: карточка уже в новом столбце.

    Прогресс полосы в карточке тоже возвращается: он зависит от нового столбца,
    исполнителя и отмеченных пунктов чек-листа (task_progress), а доска
    перерисовывает заливку по ответу, не дожидаясь перезагрузки.

    Окну «Задачи по сотрудникам» (роль «Нотариус») нужны свежие числа загрузки:
    перенос в «Готово» убирает карточку из подсчёта, и без assignee_counts
    окно показывало бы прежнюю цифру до перезагрузки страницы.
    """
    task = await get_task(db, task_id)
    if task is None or task.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Карточка не найдена",
        )
    moved = await move_task(
        db,
        task,
        status=payload.status,
        position=payload.position,
        actor_id=user.id,
    )
    badge = await count_menu_badge(db, user.id)
    # Окна по сотрудникам у остальных ролей нет — им лишний запрос не нужен
    assignee_counts = await count_tasks_by_assignee(db) if user.role == "admin" else {}
    # Версия доски после переноса: клиент запоминает её вместе с обновлённой
    # карточкой, иначе следующий опрос увидел бы расхождение с data-board-version
    # и зря перезапрашивал бы столбцы после каждого перетаскивания
    version = await board_version(db, await list_users(db))
    return TaskMoveResult(
        assignee_id=moved.assignee_id,
        assignee_name=moved.assignee.full_name if moved.assignee else None,
        assignee_color=moved.assignee.marker_color if moved.assignee else None,
        progress=task_progress(moved.status, moved.assignee_id, moved.checklist),
        menu_unassigned=badge.unassigned,
        menu_mine=badge.mine,
        menu_due_soon=badge.due_soon,
        assignee_counts=assignee_counts,
        version=version,
    )


@router.get("/contacts", response_class=HTMLResponse, response_model=None)
async def contacts_page(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
    created: bool = False,
    updated: bool = False,
    deleted: bool = False,
    edit: int | None = None,
) -> HTMLResponse:
    """Справочник контактов: список и форма добавления/правки на одной странице.

    Доступен всем сотрудникам, как и сама доска: отдельной роли у раздела нет.
    Флаги адреса (`?created=`, `?updated=`, `?deleted=`) показывают сообщение
    о результате — по образцу раздела «Пользователи» в настройках.
    """
    edit_contact = await get_contact(db, edit) if edit is not None else None
    if edit is not None and edit_contact is None:
        # Ссылка устарела: контакт уже удалили в другой вкладке
        return await _render_contacts(
            request,
            db,
            user,
            error="Контакт для изменения не найден",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return await _render_contacts(
        request,
        db,
        user,
        edit_contact=edit_contact,
        created=created,
        updated=updated,
        deleted=deleted,
    )


@router.post("/contacts", response_class=HTMLResponse, response_model=None)
async def contact_create(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
    name: Annotated[str, Form()] = "",
    phone: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    """Добавляет контакт и возвращает к списку справочника.

    Форма отправляется обычным POST: без скрипта страница тоже работает.
    Ошибка проверки возвращает ту же страницу с кодом 400 и текстом ошибки.
    """
    try:
        data = ContactInput(name=name, phone=phone, email=email)
    except ValidationError as exc:
        return await _render_contacts(
            request,
            db,
            user,
            error=_validation_message(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    await create_contact(db, data)
    return RedirectResponse("/tasks/contacts?created=1", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/contacts/{contact_id}/update", response_class=HTMLResponse, response_model=None)
async def contact_update(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
    contact_id: int,
    name: Annotated[str, Form()] = "",
    phone: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    """Сохраняет правку контакта и возвращает к списку справочника."""
    contact = await get_contact(db, contact_id)
    if contact is None:
        return await _render_contacts(
            request,
            db,
            user,
            error="Контакт не найден",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    try:
        data = ContactInput(name=name, phone=phone, email=email)
    except ValidationError as exc:
        # Панель остаётся в режиме правки: сотрудник исправляет поле на месте
        return await _render_contacts(
            request,
            db,
            user,
            edit_contact=contact,
            error=_validation_message(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    await update_contact(db, contact, data)
    return RedirectResponse("/tasks/contacts?updated=1", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/contacts/{contact_id}/delete", response_class=HTMLResponse, response_model=None)
async def contact_delete(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
    contact_id: int,
) -> HTMLResponse | RedirectResponse:
    """Удаляет контакт из справочника без возможности восстановления.

    Корзины у справочника нет: это не карточки доски, восстанавливать нечего.
    Подтверждение спрашивает окно из js/tasks.js (атрибут data-confirm).
    """
    contact = await get_contact(db, contact_id)
    if contact is None:
        return await _render_contacts(
            request,
            db,
            user,
            error="Контакт не найден",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    await delete_contact(db, contact)
    return RedirectResponse("/tasks/contacts?deleted=1", status_code=status.HTTP_303_SEE_OTHER)
