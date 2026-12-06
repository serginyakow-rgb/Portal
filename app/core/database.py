"""Подключение к БД: асинхронный движок PostgreSQL, фабрика сессий и get_db()."""
from collections.abc import AsyncGenerator
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db.base import Base

_DATABASE_URL = get_settings().DATABASE_URL

# Сессия работает в UTC: колонки времени объявлены без пояса (время портала —
# UTC), и server_default=now() должен давать то же время, что пишет
# models.now_utc(); иначе timestamp пересчитается по поясу сервера.
_CONNECT_ARGS: dict[str, Any] = {"server_settings": {"timezone": "UTC"}}

# Пул: до 15 сотрудников, каждый открытый экран опрашивает /tasks/state раз
# в несколько секунд. pre_ping переживает перезапуск сервера БД: испорченное
# соединение заменяется новым, запрос не падает.
_POOL_ARGS: dict[str, Any] = {"pool_size": 10, "max_overflow": 20, "pool_pre_ping": True}

# Асинхронный движок (разрешённая глобальная переменная)
engine = create_async_engine(
    _DATABASE_URL,
    echo=False,
    future=True,
    connect_args=_CONNECT_ARGS,
    **_POOL_ARGS,
)

async_session_maker = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Зависимость FastAPI: открывает сессию на время запроса и закрывает её."""
    async with async_session_maker() as session:
        yield session


def upgrade_postgres_schema() -> None:
    """Приводит схему PostgreSQL к последней миграции Alembic (блокирующий вызов).

    Вызывается при старте портала и из скриптов (создание администратора).
    ``env.py`` Alembic сам поднимает цикл событий (``asyncio.run``), поэтому
    вызывать функцию из работающего цикла uvicorn нельзя — только через
    run_in_threadpool (или ``asyncio.to_thread``).
    """
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config("alembic.ini"), "head")


async def sync_sequences(session: AsyncSession) -> None:
    """Поднимает последовательности PostgreSQL до MAX(id) таблиц портала.

    Восстановление резервной копии вставляет строки с явными ``id``, а счётчик
    последовательности при этом не растёт: следующая вставка через ORM
    получила бы занятый ключ и упала.

    Список таблиц берётся из метаданных — модуль резервного копирования
    по-прежнему не знает ни одной таблицы. Таблицы без колонки ``id``
    (block_tags) пропускаются: счётчика у них нет.
    """
    for table in Base.metadata.sorted_tables:
        if "id" not in table.columns:
            continue
        # fullname учитывает схему: таблица реестра наследственных дел живёт
        # в notary_probate, у остальных таблиц портала fullname == name
        await session.execute(
            text(
                "SELECT setval(pg_get_serial_sequence(:table_name, 'id'), "
                "COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) FROM " + table.fullname
            ),
            {"table_name": table.fullname},
        )
