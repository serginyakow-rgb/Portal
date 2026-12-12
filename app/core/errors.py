"""Единый формат ошибок API: ``{"detail": "...", "code": "..."}``.

Сервис раздела «Наследственные дела» поднимает AppError (или его наследника),
а не HTTPException: слой бизнес-логики не должен знать про HTTP. Обработчики
ниже превращают такую ошибку — и служебные ошибки разбора запроса FastAPI —
в один и тот же JSON, поэтому JSON-клиент разбирает ответ не глядя, какой
слой его сформировал.

HTML-роуты исключения ловят сами: сотруднику показывается сообщение в форме,
а не JSON (см. app/web/routes.py).

Обработчик StarletteHTTPException здесь намеренно не регистрируется: в портале
на 401 и 403 уже подписаны редиректы (app/main.py), а обработчик по классу
перекрыл бы их и сломал вход.
"""
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

# Код ошибки, когда данные запроса не прошли проверку схемой Pydantic
VALIDATION_ERROR = "VALIDATION_ERROR"


class AppError(Exception):
    """Ошибка бизнес-логики, которую API отдаёт как ``{"detail", "code"}``.

    ``errors`` — человекочитаемые сообщения по полям формы. API их не отдаёт
    (формат ответа строгий), а HTML-роут выводит списком над формой.
    """

    status_code: int = status.HTTP_400_BAD_REQUEST
    code: str = "BAD_REQUEST"
    detail: str = "Некорректный запрос"

    def __init__(
        self,
        detail: str | None = None,
        *,
        code: str | None = None,
        status_code: int | None = None,
        errors: list[str] | None = None,
    ) -> None:
        self.detail = detail or type(self).detail
        self.code = code or type(self).code
        self.status_code = status_code or type(self).status_code
        self.errors = list(errors or [])
        super().__init__(self.detail)

    def as_dict(self) -> dict[str, str]:
        """Пара полей ответа API; лишние ключи в ответ не попадают."""
        return {"detail": self.detail, "code": self.code}


class CaseNotFound(AppError):
    """Дело не найдено: карточка, правка или удаление по неизвестному id."""

    status_code = status.HTTP_404_NOT_FOUND
    code = "CASE_NOT_FOUND"
    detail = "Дело не найдено"


class CaseNumberDuplicate(AppError):
    """Номер дела уже занят: case_number уникален."""

    status_code = status.HTTP_409_CONFLICT
    code = "CASE_NUMBER_DUPLICATE"
    detail = "Дело с таким номером уже существует"


class CaseValidationError(AppError):
    """Данные дела не прошли проверку бизнес-правил сервиса."""

    status_code = status.HTTP_400_BAD_REQUEST
    code = VALIDATION_ERROR
    detail = "Некорректные данные дела"


class RosreestrNotFound(AppError):
    """Ответ Росреестра не найден: карточка, привязка или файл по id."""

    status_code = status.HTTP_404_NOT_FOUND
    code = "ROSREESTR_NOT_FOUND"
    detail = "Ответ Росреестра не найден"


class RosreestrLinkError(AppError):
    """Ответ не удалось связать с делом: дело не найдено или не подходит."""

    status_code = status.HTTP_400_BAD_REQUEST
    code = "ROSREESTR_LINK_ERROR"
    detail = "Не удалось связать ответ с делом"


def _validation_detail(exc: RequestValidationError) -> str:
    """Первое сообщение проверки схемы — короткой строкой для сотрудника.

    Ответ API остаётся в едином формате ``{"detail", "code"}``, поэтому список
    ошибок по полям в него не попадает: для формы такой список собирает
    HTML-роут, разбирая ValidationError сам.
    """
    errors: list[Any] = list(exc.errors())
    if not errors:
        return "Некорректные данные"
    first = errors[0]
    message = str(first.get("msg", "Некорректные данные"))
    location = [str(part) for part in first.get("loc", ()) if str(part) != "body"]
    return f"{'.'.join(location)}: {message}" if location else message


def register_error_handlers(app: FastAPI) -> None:
    """Подключает обработчики ошибок в едином формате к приложению."""

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        """Ошибка бизнес-логики: 400/404/409 с кодом для клиента."""
        return JSONResponse(exc.as_dict(), status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def request_validation_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """Данные запроса не прошли проверку схемой — 422 в том же формате."""
        return JSONResponse(
            {"detail": _validation_detail(exc), "code": VALIDATION_ERROR},
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
