"""Подключение к БД: асинхронный движок, фабрика сессий и зависимость get_db()."""
from collections.abc import AsyncGenerator
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db.base import Base

_DATABASE_URL = get_settings().DATABASE_URL
_IS_SQLITE = _DATABASE_URL.startswith("sqlite")

# Параметры соединения. SQLite: таймаут ожидания блокировки, секунды —
# синхронизация разделов добавляет постоянные чтения параллельно записям (экраны
# сотрудников опрашивают сервер), и запросу лучше подождать чужой коммит, чем
# упасть с «database is locked».
# PostgreSQL: сессия работает в UTC — колонки времени объявлены без пояса
# (время портала — UTC), и server_default=now() должен давать то же время,
# что пишет models.now_utc(); иначе timestamp пересчитается по поясу сервера.
_CONNECT_ARGS: dict[str, Any] = (
    {"timeout": 15} if _IS_SQLITE else {"server_settings": {"timezone": "UTC"}}
)

# Пул PostgreSQL: до 15 сотрудников, каждый открытый экран опрашивает
# /tasks/state раз в несколько секунд. pre_ping переживает перезапуск сервера
# БД: испорченное соединение заменяется новым, запрос не падает.
# SQLite файловый — параметры пула ему не передаются
_POOL_ARGS: dict[str, Any] = (
    {}
    if _IS_SQLITE
    else {"pool_size": 10, "max_overflow": 20, "pool_pre_ping": True}
)

# Асинхронный движок (разрешённая глобальная переменная)
engine = create_async_engine(
    _DATABASE_URL,
    echo=False,
    future=True,
    connect_args=_CONNECT_ARGS,
    **_POOL_ARGS,
)

if _IS_SQLITE:

    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_synchronous(dbapi_connection: Any, connection_record: Any) -> None:
        """Ставит synchronous=NORMAL на каждое соединение SQLite.

        Умолчание SQLite — FULL: каждый commit ждёт fsync журнала, а опрос
        экранов и сохранение карточек пишут в базу часто, поэтому сотрудник
        ждал диск на каждой правке. При журнале WAL (включается при старте,
        app.main._enable_sqlite_wal) NORMAL безопасен: база не повреждается
        при отключении питания, незавершённой остаётся максимум последняя
        транзакция. Прагма действует на соединение, а не на файл базы, поэтому
        её ставят здесь — на connect, для каждого соединения пула.
        """
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA synchronous=NORMAL")
        finally:
            cursor.close()


# Фабрика асинхронных сессий (разрешённая глобальная переменная)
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

    Вызывается только для PostgreSQL: у SQLite-сборки схему по-прежнему
    создаёт ``Base.metadata.create_all`` (app/main.py). ``env.py`` Alembic
    сам поднимает цикл событий (``asyncio.run``), поэтому вызывать функцию
    из работающего цикла uvicorn нельзя — только через run_in_threadpool.
    """
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config("alembic.ini"), "head")


async def sync_sequences(session: AsyncSession) -> None:
    """Поднимает последовательности PostgreSQL до MAX(id) таблиц портала.

    Восстановление резервной копии и перенос данных из SQLite вставляют
    строки с явными ``id``, а счётчик последовательности при этом не растёт:
    следующая вставка через ORM получила бы занятый ключ и упала. На SQLite
    счётчик rowid обновляется сам, поэтому вызов ничего не делает.

    Список таблиц берётся из метаданных — модуль резервного копирования
    по-прежнему не знает ни одной таблицы. Таблицы без колонки ``id``
    (block_tags) пропускаются: счётчика у них нет.
    """
    if session.get_bind().dialect.name != "postgresql":
        return
    for table in Base.metadata.sorted_tables:
        if "id" not in table.columns:
            continue
        await session.execute(
            text(
                "SELECT setval(pg_get_serial_sequence(:table_name, 'id'), "
                "COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) FROM " + table.name
            ),
            {"table_name": table.name},
        )
