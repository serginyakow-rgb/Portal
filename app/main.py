"""Точка входа: сборка FastAPI, статика, шаблоны, метка меню и обработчики ошибок."""
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool
from starlette.middleware.gzip import GZipMiddleware

from app.api.v1.cases import router as cases_api_router
from app.api.v1.rosreestr import router as rosreestr_api_router
from app.core.config import get_settings
from app.core.database import async_session_maker, engine, upgrade_postgres_schema
from app.core.errors import register_error_handlers
from app.core.templating import MENU_PANEL, render

# Модели импортируются, чтобы таблицы попали в Base.metadata: по нему работает
# Alembic (миграции) и модуль резервного копирования
from app.modules.auth import models as auth_models  # noqa: F401
from app.modules.auth.dependencies import CurrentUser, get_optional_user
from app.modules.auth.routes import router as auth_router

# Регистрация разделов резервного копирования: таблиц у модуля нет, но его
# импорт добавляет разделы в реестр (app/modules/backup/registry.py)
from app.modules import backup as backup_module  # noqa: F401
from app.modules.backup.routes import router as backup_router
from app.modules.calculators.routes import router as calculators_router
from app.modules.settings.routes import router as settings_router
from app.modules.tasks import models as tasks_models  # noqa: F401 (таблица tasks)
from app.modules.tasks.routes import router as tasks_router
from app.modules.tasks.service import count_menu_badge
from app.modules.templates_db.routes import router as templates_db_router

# Модель реестра наследственных дел: импорт регистрирует таблицу в Base.metadata
from app.models import case as case_models  # noqa: F401 (таблица notary_probate.cases)
# Ответы Росреестра: таблицы rosreestr_responses и properties
from app.models import rosreestr as rosreestr_models  # noqa: F401
from app.services.rosreestr_scheduler import start_scheduler, stop_scheduler
from app.web.files_routes import router as files_web_router
from app.web.rosreestr_routes import router as rosreestr_web_router
from app.web.routes import router as cases_web_router


logger = logging.getLogger(__name__)


async def _prepare_backup_dir() -> None:
    """Создаёт папку резервных копий из настроек (BACKUP_DIR).

    Сбой (например, каталог только на чтение) запуску не мешает: портал
    работает как раньше, а раздел «Резервное копирование» сообщит об ошибке
    записи при попытке создать файл.
    """
    directory = get_settings().BACKUP_DIR
    try:
        await run_in_threadpool(directory.mkdir, parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("Папка резервных копий %s недоступна: %s", directory, exc)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Готовит схему БД и папку копий при старте, освобождает движок при остановке.

    Схему ведут миграции Alembic (``alembic upgrade head``): на PostgreSQL
    ``create_all`` не создаёт схему notary_probate и расходится с версией
    в alembic_version. Апгрейд идёт в отдельном потоке: env.py Alembic
    поднимает свой цикл событий.
    """
    await _prepare_backup_dir()
    await run_in_threadpool(upgrade_postgres_schema)
    # Автопроверка почты Росреестра: галка и интервал блока «Обработка
    # ответов» раздела настроек; выключена — None. После сохранения блока
    # планировщик перезапускает сам маршрут настроек (reload_scheduler).
    start_scheduler()
    try:
        yield
    finally:
        stop_scheduler()
        await engine.dispose()


class NoCacheStaticFiles(StaticFiles):
    """Статика с явным Cache-Control: версия в адресе кэшируется, остальное — нет.

    Без заголовка Cache-Control браузер держит styles.css и app.js в
    эвристическом кеше и продолжает показывать старую вёрстку — правки
    интерфейса не доходили до сотрудников даже после обновления страницы.
    Поэтому файл без `?v=N` браузер обязан перепроверять у сервера,
    а версионированный (`?v=N` шаблоны меняют вместе с файлом) можно держать
    в кеше год: новый номер версии даёт новый адрес.
    """

    async def get_response(self, path: str, scope: Any) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            # Адрес со ?v= версионирован в шаблонах: такой файл можно кешировать
            # надолго, и браузер не перепроверяет его на каждом переходе
            versioned = b"v=" in scope.get("query_string", b"")
            response.headers["Cache-Control"] = (
                "public, max-age=31536000, immutable"
                if versioned
                else "no-cache, must-revalidate"
            )
        return response


app = FastAPI(title="Портал нотариальной конторы", lifespan=lifespan)

app.mount("/static", NoCacheStaticFiles(directory="app/static"), name="static")
app.state.templates = Jinja2Templates(directory="app/templates")
# Кириллица в data-атрибутах (tojson) без \uXXXX-эскейпов: разметка карточек
# короче до трёх раз, браузер разбирает её быстрее. Экранирование <, >, &, '
# остаётся прежним — его делает htmlsafe_json_dumps уже после этих настроек
app.state.templates.env.policies["json.dumps_kwargs"] = {"ensure_ascii": False}

# Ошибки API в едином формате {"detail", "code"}: AppError из сервисов и
# ошибки разбора запроса. Обработчики 401/403 портала не затрагиваются
register_error_handlers(app)


# Маршруты без левого меню: метка им не нужна, а фрагмент доски запрашивается
# раз в 5 секунд каждым открытым экраном
BADGE_SKIP_PATHS = frozenset({"/tasks/board"})


@app.middleware("http")
async def tasks_menu_badge(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Считает метку «Задачи» в левом меню один раз на страницу.

    Меню общее для всех страниц, поэтому числа нужны не только в разделе
    «Задачи». Значение кладётся в request.state, откуда его забирает render()
    (core/templating.py); по умолчанию — None, метки нет: так страница входа,
    статика и фрагменты без меню остаются без лишних запросов к БД. Сессия
    закрывается до call_next, чтобы не держать два соединения к базе
    одновременно.
    """
    request.state.tasks_badge = None
    if (
        request.method == "GET"
        and not request.url.path.startswith("/static")
        and request.url.path not in BADGE_SKIP_PATHS
    ):
        async with async_session_maker() as db:
            user = await get_optional_user(request, db)
            # Пользователя, найденного здесь, переиспользуют зависимости
            # маршрута (auth.dependencies._resolve_user): иначе каждый GET
            # читал одну и ту же строку users дважды. Сессия закрывается
            # до call_next, поэтому объект приходит отсоединённым — все
            # колонки уже загружены, а связей у User нет
            request.state.user = user
            if user is not None:
                request.state.tasks_badge = await count_menu_badge(db, user.id)
    return await call_next(request)


# Сжатие ответов: доска на 2000 карточек уезжает как 100 КБ вместо 5.7 МБ,
# страница «База знаний» — 32 КБ вместо 278 КБ, styles.css — 18 КБ вместо 72 КБ.
# Добавляется последним, поэтому оказывается внешним слоем и сжимает в том числе
# ответы /static.
# minimum_size при нынешнем устройстве мелкие ответы не отсекает: метка меню —
# BaseHTTPMiddleware, её тело приходит чанками, а такие ответы сжимаются всегда
# (/tasks/state: 104 → 101 байт). Параметр оставлен на случай, если метку
# перепишут на чистом ASGI.
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)


app.include_router(auth_router)
app.include_router(settings_router)
app.include_router(backup_router)
app.include_router(calculators_router, prefix="/calculators", tags=["calculators"])
app.include_router(tasks_router, prefix="/tasks")
app.include_router(templates_db_router, prefix="/templates-db")

# Раздел «Наследственные дела»: JSON-API (/api/v1/cases) и HTML-страницы
# (/cases/) на портальном base.html
app.include_router(cases_api_router, prefix="/api/v1")
app.include_router(cases_web_router)

# Раздел «Ответы из Росреестра»: JSON-API (/api/v1/rosreestr) и страницы
# (/rosreestr/) — список ответов и карточка документа
app.include_router(rosreestr_api_router, prefix="/api/v1")
app.include_router(rosreestr_web_router)

# Общий просмотр PDF из сохранённого файла (/files/archive-pdf): ссылку на него
# строит любой раздел через app.services.file_preview.preview_url
app.include_router(files_web_router)


@app.get("/")
async def root() -> RedirectResponse:
    """Корень портала: ведём на панель, неавторизованных встретит обработчик 401."""
    return RedirectResponse("/dashboard", status_code=status.HTTP_303_SEE_OTHER)


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request, user: CurrentUser, denied: bool = False) -> HTMLResponse:
    """Главная зона портала: демонстрационных карточек нет, реальные дела появятся в следующих задачах."""
    return render(
        request,
        "dashboard/index.html",
        user=user,
        active_menu=MENU_PANEL,
        denied=denied,
    )


@app.exception_handler(status.HTTP_401_UNAUTHORIZED)
async def unauthorized_handler(request: Request, exc: HTTPException) -> RedirectResponse:
    """Неавторизованного сотрудника отправляем на страницу входа."""
    return RedirectResponse("/auth/login", status_code=status.HTTP_303_SEE_OTHER)


@app.exception_handler(status.HTTP_403_FORBIDDEN)
async def forbidden_handler(request: Request, exc: HTTPException) -> RedirectResponse:
    """Сотрудника без нужных прав возвращаем на панель с пояснением."""
    return RedirectResponse("/dashboard?denied=1", status_code=status.HTTP_303_SEE_OTHER)
