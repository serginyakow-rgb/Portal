"""Общие фикстуры тестов портала.

Приложение поднимается целиком (app.main) — тесты проверяют и JSON-API, и
HTML-страницы через настоящие маршруты. База подменяется: на каждый тест
готовится отдельная база PostgreSQL (по умолчанию — <база портала>_test) со
всеми таблицами портала и подменой зависимости get_db. Тесты идут на том же
диалекте, что и рабочий портал, поэтому схема notary_probate и поведение
запросов проверяются как в бою.

Раздел закрыт авторизацией, поэтому рабочий клиент входит как сотрудник:
staff_user создаёт пользователя в тестовой базе, client вызывает
POST /auth/login и сохраняет cookie portal_token. Клиент без сессии —
anon_client: им проверяется, что без входа раздел недоступен.
"""
import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app import main as main_module
from app.core import database as core_database
from app.core.config import get_settings
from app.db.base import Base
from app.main import app
from app.models.case import CASES_SCHEMA
from app.modules.auth.models import User
from app.modules.auth.schemas import UserCreate
from app.modules.auth.service import create_user, reset_users_cache
from app.modules.inheritance_export import service as inheritance_export
from app.services import mail_settings, rosreestr_files

# Логин тестового сотрудника. Роль admin — чтобы в меню был пункт «Настройки»:
# так проверяется, что раздел не «теряет» пункты меню, зависящие от роли
STAFF_NAME = "Иванов Иван Иванович"
STAFF_PASSWORD = "notary-2026"
# Суффикс тестовой базы: рабочая база портала при прогоне не затрагивается
TEST_DATABASE_SUFFIX = "_test"


def _test_database_url() -> URL:
    """Адрес тестовой базы: TEST_DATABASE_URL или рабочая база с суффиксом _test."""
    override = os.environ.get("TEST_DATABASE_URL")
    if override:
        return make_url(override)
    url = make_url(get_settings().DATABASE_URL)
    return url.set(database=f"{url.database}{TEST_DATABASE_SUFFIX}")


async def _create_database_if_missing(url: URL) -> None:
    """Создаёт тестовую базу, если её ещё нет (роль должна уметь CREATEDB)."""
    admin_engine = create_async_engine(
        url.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    try:
        async with admin_engine.connect() as conn:
            exists = await conn.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": url.database},
            )
            if not exists:
                await conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    finally:
        await admin_engine.dispose()


# Базы, где схема портала уже создана: готовить её повторно не нужно
_PREPARED_DATABASES: set[str] = set()


async def _ensure_schema(url: URL) -> None:
    """Создаёт тестовую базу и таблицы портала — один раз за прогон."""
    if url.database in _PREPARED_DATABASES:
        return
    await _create_database_if_missing(url)
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            # Схема реестра наследственных дел: create_all её не создаёт
            await conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{CASES_SCHEMA}"'))
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
    finally:
        await engine.dispose()
    _PREPARED_DATABASES.add(url.database)


async def _truncate_tables(conn) -> None:
    """Очищает таблицы портала: каждый тест начинает с пустой базы.

    TRUNCATE дешевле пересоздания схемы; RESTART IDENTITY возвращает счётчики
    к единице, CASCADE снимает зависимость по внешним ключам.
    """
    names = ", ".join(
        f'"{table.schema or "public"}"."{table.name}"'
        for table in Base.metadata.sorted_tables
    )
    await conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


@pytest.fixture
def export_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Временная папка файлов наследственных дел вместо рабочей папки портала.

    В ней лежат настройка пути к базе (``settings.json``) и резервная копия
    (``cases.mdb``); рабочая папка ``config/inheritance_cases`` при прогоне
    не затрагивается.
    """
    directory = tmp_path / "inheritance_cases"
    monkeypatch.setattr(inheritance_export, "EXPORT_DIR", directory)
    yield directory


@pytest.fixture
def storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Временная папка архивов вместо config/rosreestr рабочего портала."""
    target = tmp_path / "rosreestr"
    monkeypatch.setattr(rosreestr_files, "STORAGE_DIR", target)
    return target


@pytest.fixture(autouse=True)
def mail_settings_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Path]:
    """Временный каталог настроек почты вместо config/rosreestr.

    Автоиспользование: привязка ответов и проверка почты читают настройки
    действующего ящика (``services/mail_settings``), поэтому тесты не должны
    зависеть от файла ``mail.json``, который нотариус сохранил в рабочей папке
    портала. Рабочий каталог при прогоне не затрагивается.

    По той же причине закрыт и ``mail.env`` рабочей папки: на машине, где ящик
    Росреестра настроен, «действующий ящик» находился бы в каждом тесте — так
    сохранение галки «Проверять почту автоматически» поднимало настоящий
    планировщик (``services/rosreestr_scheduler``) на событийном цикле теста, а
    после его закрытия следующий тест падал на остановке планировщика. Тесты,
    которым нужен ящик из mail.env, просят фикстуру ``env_settings``.
    """
    directory = tmp_path / "mail_settings"
    monkeypatch.setattr(mail_settings, "SETTINGS_DIR", directory)
    no_mail_env = get_settings().model_copy(
        update={"MAIL_HOST": "", "MAIL_USER": "", "MAIL_PASSWORD": ""}
    )
    monkeypatch.setattr(mail_settings, "get_settings", lambda: no_mail_env)
    yield directory


@pytest_asyncio.fixture
async def db_engine() -> AsyncIterator[AsyncEngine]:
    """Пустая база со всеми таблицами портала; живёт один тест.

    Данные предыдущего теста не влияют на следующий: таблицы очищаются
    перед каждым тестом, а упавший прогон не оставляет мусор в тестовой базе.
    """
    url = _test_database_url()
    await _ensure_schema(url)
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await _truncate_tables(conn)
    except BaseException:
        await engine.dispose()
        raise
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def session_maker(
    db_engine: AsyncEngine, monkeypatch
) -> AsyncIterator[async_sessionmaker]:
    """Фабрика сессий тестовой базы, общая для маршрутов и middleware."""
    maker = async_sessionmaker(
        bind=db_engine, class_=AsyncSession, expire_on_commit=False
    )

    # Middleware метки меню (app/main.py) открывает сессию собственной фабрикой:
    # без подмены она читала бы рабочую базу портала вместо тестовой
    monkeypatch.setattr(main_module, "async_session_maker", maker)

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with maker() as session:
            yield session

    # get_db объявлен один раз (app/core/database.py) и импортирован во все
    # маршруты, поэтому подмена dependency_overrides видна и разделу,
    # и зависимостям авторизации
    app.dependency_overrides[core_database.get_db] = override_get_db
    reset_users_cache()
    yield maker
    app.dependency_overrides.pop(core_database.get_db, None)
    reset_users_cache()


@pytest_asyncio.fixture
async def staff_user(session_maker: async_sessionmaker) -> User:
    """Сотрудник-нотариус в тестовой базе: под ним тесты входят в портал."""
    async with session_maker() as db:
        return await create_user(
            db,
            UserCreate(full_name=STAFF_NAME, password=STAFF_PASSWORD, role="admin"),
        )


@pytest_asyncio.fixture
async def anon_client() -> AsyncIterator[AsyncClient]:
    """Клиент без сессии портала; редиректы не следуются (важно для 303)."""
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
        follow_redirects=False,
    ) as test_client:
        yield test_client


@pytest_asyncio.fixture
async def client(
    anon_client: AsyncClient, staff_user: User
) -> AsyncIterator[AsyncClient]:
    """Клиент с сессией сотрудника: вход ставит cookie portal_token.

    staff_user подтягивает session_maker, поэтому вход и последующие запросы
    идут в тестовую базу, а не в рабочую базу портала.
    """
    response = await anon_client.post(
        "/auth/login",
        data={"full_name": STAFF_NAME, "password": STAFF_PASSWORD},
    )
    assert response.status_code == 303, response.text
    yield anon_client
