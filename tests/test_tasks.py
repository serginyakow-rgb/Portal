"""Тесты раздела «Задачи»: правила столбцов при правке и переносе карточки.

Каждый тест работает на своей базе (tests/conftest.py): сотрудник staff_user —
исполнитель, автор правки и переноса. Карточки создаются через
service.create_task, проверяются оба правила доски:

- карточка из «На очереди», сохранённая с выбранным исполнителем, переходит
  в «В работе» (service.update_task);
- карточка, перенесённая в «На очереди» из любого столбца, теряет
  исполнителя (service.move_task).

Тип карточки — встроенный «Иное» (CARD_TYPE): шаблонов карточек в тестовой
базе нет, а у «Иного» пустой чек-лист, и валидатор схемы его не дополняет.
"""
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.modules.auth.models import User
from app.modules.auth.schemas import UserCreate
from app.modules.auth.service import create_user, reset_users_cache
from app.modules.tasks.schemas import TaskCreate, TaskUpdate
from app.modules.tasks.service import create_task, get_task, move_task, update_task

# Встроенный тип карточки без пунктов чек-листа (см. schemas.CARD_TYPE_CHECKLISTS)
CARD_TYPE = "other"


async def make_second_user(session_maker: async_sessionmaker) -> User:
    """Второй сотрудник: им проверяется смена исполнителя при сохранении."""
    async with session_maker() as db:
        user = await create_user(
            db,
            UserCreate(
                full_name="Петров Пётр Петрович",
                password="notary-2026",
                role="user",
            ),
        )
    # Список сотрудников кэшируется (auth.service): без сброса маршруты и
    # метка меню видели бы прежний состав
    reset_users_cache()
    return user


async def store_task(
    session_maker: async_sessionmaker,
    title: str = "Карточка",
    **fields: object,
) -> int:
    """Создаёт карточку через сервис и возвращает её id.

    Возвращается именно id: объект Task живёт в закрытой сессии, а проверять
    результат нужно по свежему чтению из БД.
    """
    async with session_maker() as db:
        task = await create_task(
            db, TaskCreate(title=title, card_type=CARD_TYPE, **fields)
        )
        return task.id


async def test_update_from_queue_with_assignee_moves_to_in_progress(
    session_maker: async_sessionmaker, staff_user: User
) -> None:
    """Карточка из «На очереди», сохранённая с исполнителем, уходит в «В работе»."""
    async with session_maker() as db:
        task = await create_task(
            db, TaskCreate(title="Собрать документы", card_type=CARD_TYPE)
        )
        assert task.status == "queue"
        assert task.assignee_id is None

        updated = await update_task(
            db,
            task,
            TaskUpdate(
                title="Собрать документы",
                card_type=CARD_TYPE,
                assignee_id=staff_user.id,
            ),
        )
        assert updated.status == "in_progress"
        assert updated.assignee_id == staff_user.id
        task_id = task.id

    async with session_maker() as db:
        stored = await get_task(db, task_id)
        assert stored is not None
        assert stored.status == "in_progress"
        assert stored.assignee_id == staff_user.id


async def test_update_from_queue_places_card_by_due_date(
    session_maker: async_sessionmaker, staff_user: User
) -> None:
    """В «В работе» карточка из очереди встаёт по сроку, как при перетаскивании."""
    async with session_maker() as db:
        late = await create_task(
            db,
            TaskCreate(
                title="Поздняя", due_date=date(2026, 2, 10), card_type=CARD_TYPE
            ),
        )
        await update_task(
            db,
            late,
            TaskUpdate(
                title="Поздняя",
                due_date=date(2026, 2, 10),
                card_type=CARD_TYPE,
                assignee_id=staff_user.id,
            ),
        )
        assert late.status == "in_progress"

        early = await create_task(
            db,
            TaskCreate(
                title="Ранняя", due_date=date(2026, 2, 1), card_type=CARD_TYPE
            ),
        )
        moved = await update_task(
            db,
            early,
            TaskUpdate(
                title="Ранняя",
                due_date=date(2026, 2, 1),
                card_type=CARD_TYPE,
                assignee_id=staff_user.id,
            ),
        )
        # Столбец выстраивается по сроку: ранняя карточка встала выше поздней
        assert moved.status == "in_progress"
        assert moved.position < late.position


async def test_update_from_queue_without_assignee_stays_in_queue(
    session_maker: async_sessionmaker,
) -> None:
    """Сохранение карточки «На очереди» без исполнителя столбец не меняет."""
    async with session_maker() as db:
        task = await create_task(
            db, TaskCreate(title="Остаётся в очереди", card_type=CARD_TYPE)
        )
        updated = await update_task(
            db,
            task,
            TaskUpdate(title="Новое имя", card_type=CARD_TYPE, assignee_id=None),
        )
        assert updated.status == "queue"
        assert updated.assignee_id is None
        assert updated.title == "Новое имя"


async def test_update_outside_queue_with_new_assignee_keeps_column(
    session_maker: async_sessionmaker, staff_user: User
) -> None:
    """Карточка в работе при смене исполнителя остаётся в своём столбце."""
    other_user = await make_second_user(session_maker)
    async with session_maker() as db:
        task = await create_task(
            db, TaskCreate(title="В работе", card_type=CARD_TYPE)
        )
        await update_task(
            db,
            task,
            TaskUpdate(
                title="В работе", card_type=CARD_TYPE, assignee_id=staff_user.id
            ),
        )
        assert task.status == "in_progress"

        updated = await update_task(
            db,
            task,
            TaskUpdate(
                title="В работе", card_type=CARD_TYPE, assignee_id=other_user.id
            ),
        )
        assert updated.status == "in_progress"
        assert updated.assignee_id == other_user.id


async def test_update_clear_assignee_returns_to_queue(
    session_maker: async_sessionmaker, staff_user: User
) -> None:
    """Снятый исполнитель возвращает карточку в «На очереди» (прежнее правило)."""
    async with session_maker() as db:
        task = await create_task(
            db, TaskCreate(title="Вернуть в очередь", card_type=CARD_TYPE)
        )
        await update_task(
            db,
            task,
            TaskUpdate(
                title="Вернуть в очередь",
                card_type=CARD_TYPE,
                assignee_id=staff_user.id,
            ),
        )
        assert task.status == "in_progress"

        updated = await update_task(
            db,
            task,
            TaskUpdate(title="Вернуть в очередь", card_type=CARD_TYPE, assignee_id=None),
        )
        assert updated.status == "queue"
        assert updated.assignee_id is None
        task_id = task.id

    async with session_maker() as db:
        stored = await get_task(db, task_id)
        assert stored is not None
        assert stored.status == "queue"
        assert stored.assignee_id is None
        assert stored.assignee is None


@pytest.mark.parametrize("source", ["in_progress", "review"])
async def test_move_into_queue_clears_assignee(
    session_maker: async_sessionmaker, staff_user: User, source: str
) -> None:
    """Карточка, перенесённая в «На очереди», теряет исполнителя."""
    async with session_maker() as db:
        # Карточка уже с исполнителем (так выглядят карточки прежних версий):
        # перенос в исходный столбец исполнителя не меняет
        task = await create_task(
            db,
            TaskCreate(
                title="Вернуть в очередь",
                card_type=CARD_TYPE,
                assignee_id=staff_user.id,
            ),
        )
        await move_task(db, task, status=source, position=0, actor_id=staff_user.id)
        assert task.status == source
        assert task.assignee_id == staff_user.id

        moved = await move_task(
            db, task, status="queue", position=0, actor_id=staff_user.id
        )
        assert moved.status == "queue"
        assert moved.assignee_id is None
        assert moved.assignee is None
        task_id = task.id

    async with session_maker() as db:
        stored = await get_task(db, task_id)
        assert stored is not None
        assert stored.status == "queue"
        assert stored.assignee_id is None
        assert stored.assignee is None


async def test_move_out_of_queue_sets_actor(
    session_maker: async_sessionmaker, staff_user: User
) -> None:
    """Карточку вытащили из «На очереди» — исполнитель тот, кто перенёс."""
    async with session_maker() as db:
        task = await create_task(
            db, TaskCreate(title="Взять в работу", card_type=CARD_TYPE)
        )
        moved = await move_task(
            db, task, status="in_progress", position=0, actor_id=staff_user.id
        )
        assert moved.status == "in_progress"
        assert moved.assignee_id == staff_user.id
        assert moved.assignee is not None
        assert moved.assignee.full_name == staff_user.full_name


async def test_move_between_other_columns_keeps_assignee(
    session_maker: async_sessionmaker, staff_user: User
) -> None:
    """Перенос между остальными столбцами исполнителя не меняет."""
    other_user = await make_second_user(session_maker)
    async with session_maker() as db:
        task = await create_task(
            db, TaskCreate(title="Передать на проверку", card_type=CARD_TYPE)
        )
        await move_task(
            db, task, status="in_progress", position=0, actor_id=staff_user.id
        )
        assert task.assignee_id == staff_user.id

        moved = await move_task(
            db, task, status="review", position=0, actor_id=other_user.id
        )
        assert moved.status == "review"
        assert moved.assignee_id == staff_user.id


async def test_update_http_redirects_with_moved_in_progress(
    client: AsyncClient, session_maker: async_sessionmaker, staff_user: User
) -> None:
    """Сохранение карточки из очереди с исполнителем: в адресе moved=in_progress."""
    task_id = await store_task(session_maker, "Проверить документы")
    response = await client.post(
        f"/tasks/update/{task_id}",
        data={"title": "Проверить документы", "assignee_id": str(staff_user.id)},
    )
    assert response.status_code == 303, response.text
    location = response.headers["location"]
    assert "saved=1" in location
    assert "moved=in_progress" in location

    async with session_maker() as db:
        stored = await get_task(db, task_id)
        assert stored is not None
        assert stored.status == "in_progress"
        assert stored.assignee_id == staff_user.id


async def test_update_http_redirects_with_moved_queue(
    client: AsyncClient, session_maker: async_sessionmaker, staff_user: User
) -> None:
    """Снятый исполнитель возвращает карточку в очередь с признаком moved=queue."""
    task_id = await store_task(session_maker, "Вернуть в очередь")
    taken = await client.post(
        f"/tasks/update/{task_id}",
        data={"title": "Вернуть в очередь", "assignee_id": str(staff_user.id)},
    )
    assert taken.status_code == 303, taken.text
    assert "moved=in_progress" in taken.headers["location"]

    returned = await client.post(
        f"/tasks/update/{task_id}",
        data={"title": "Вернуть в очередь", "assignee_id": ""},
    )
    assert returned.status_code == 303, returned.text
    assert "moved=queue" in returned.headers["location"]

    async with session_maker() as db:
        stored = await get_task(db, task_id)
        assert stored is not None
        assert stored.status == "queue"
        assert stored.assignee_id is None


async def test_move_http_into_queue_returns_null_assignee(
    client: AsyncClient, session_maker: async_sessionmaker, staff_user: User
) -> None:
    """Перетаскивание в «На очереди»: ответ /tasks/move без исполнителя."""
    task_id = await store_task(session_maker, "Отдать в очередь")
    taken = await client.post(
        f"/tasks/move/{task_id}", json={"status": "in_progress", "position": 0}
    )
    assert taken.status_code == 200, taken.text
    assert taken.json()["assignee_id"] == staff_user.id

    returned = await client.post(
        f"/tasks/move/{task_id}", json={"status": "queue", "position": 0}
    )
    assert returned.status_code == 200, returned.text
    payload = returned.json()
    assert payload["assignee_id"] is None
    assert payload["assignee_name"] is None
    assert payload["assignee_color"] is None


async def test_board_message_moved_in_progress(client: AsyncClient) -> None:
    """Доска объясняет перенос карточки в «В работе» после сохранения."""
    response = await client.get("/tasks/?saved=1&moved=in_progress")
    assert response.status_code == 200, response.text
    assert "Выбран исполнитель — карточка перенесена в «В работе»." in response.text


async def test_board_message_moved_queue(client: AsyncClient) -> None:
    """Прежнее сообщение о возврате в «На очереди» осталось на месте."""
    response = await client.get("/tasks/?saved=1&moved=queue")
    assert response.status_code == 200, response.text
    assert "Исполнитель не выбран — карточка возвращена в «На очереди»." in response.text
