"""Окружение Alembic: метаданные портала и строка подключения из настроек.

DSN берётся из ``DATABASE_URL`` (.env, app/core/config.py), поэтому alembic.ini
её не хранит: одна точка переключения БД на всё приложение.
"""
import asyncio
import logging
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import get_settings
from app.db.base import Base

# Модели импортируются ради регистрации таблиц в Base.metadata: без них
# autogenerate видит пустые метаданные и предлагает удалить все таблицы
from app.modules.auth import models as auth_models  # noqa: F401
from app.modules.settings import models as settings_models  # noqa: F401
from app.modules.tasks import models as tasks_models  # noqa: F401
from app.modules.templates_db import models as templates_db_models  # noqa: F401

# Модель раздела «Наследственные дела»: таблица в схеме notary_probate
from app.models import case as case_models  # noqa: F401

config = context.config

# Настройки журналирования из alembic.ini применяются только при запуске
# Alembic из командной строки (обработчиков ещё нет). Портал зовёт миграции
# при старте (lifespan, desktop/launcher.py) со своим файловым журналом, а
# fileConfig() заменил бы корневой обработчик и отключил уже созданные логгеры —
# сообщения портала и uvicorn пропали бы из portal-desktop.log.
if config.config_file_name is not None and not logging.getLogger().handlers:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def include_name(name: str | None, type_: str, parent_names: dict) -> bool:
    """Оставляет в сверке схем только схемы портала.

    Без ``include_schemas=True`` таблица ``notary_probate.cases`` не попадает
    в сравнение, и ``alembic check`` вечно предлагает её создать. С флагом
    инспектор PostgreSQL перечисляет и служебные схемы (``pg_catalog``,
    ``information_schema``) — этот фильтр их отбрасывает.
    """
    if type_ == "schema":
        return name in (None, case_models.CASES_SCHEMA)
    return True


# «%» в пароле DSN — служебный символ ConfigParser, поэтому экранируется
config.set_main_option(
    "sqlalchemy.url", get_settings().DATABASE_URL.replace("%", "%%")
)


def run_migrations_offline() -> None:
    """Собирает SQL миграций без подключения к базе (alembic upgrade --sql)."""
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        include_schemas=True,
        include_name=include_name,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Выполняет миграции в уже открытом соединении."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        include_schemas=True,
        include_name=include_name,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Поднимает асинхронный движок и прогоняет миграции."""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    """Точка входа online-режима: alembic и lifespan портала зовут её.

    Вызов блокирующий (``asyncio.run``), поэтому app/main.py запускает его
    в отдельном потоке через run_in_threadpool.
    """
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
