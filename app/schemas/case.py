"""Схемы (Pydantic v2) реестра наследственных дел.

Модель одна — Case, поэтому схем четыре: CaseCreate (POST), CaseUpdate (PATCH
и форма правки), CaseShort (строка списка), CaseRead (карточка целиком).
CaseListParams собирает параметры пагинации, фильтра и поиска, а
CaseListResponse — форму ответа списка: ``{"items", "total", "limit", "offset"}``.

Пустая строка из браузерной формы означает «значение не задано»: у дат и
необязательных текстов валидаторы превращают её в ``None``. У CaseUpdate
переданный ``null`` — это осознанная очистка поля, поэтому «не передано»
и «передано пустым» различает ``model_dump(exclude_unset=True)`` в сервисе.
"""
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Границы длины полей из модели (String(50), String(100) и String(200))
MAX_CASE_NUMBER = 50
MAX_NAME_PART = 100
MAX_DEATH_ACT_NUMBER = 50
MAX_DOCUMENT_NAME = 200
MAX_DOCUMENT_NUMBER = 50
MAX_DRAFT_STATE = 200
# Полный путь к папке наследственного дела (String(500) в модели)
MAX_CASE_FOLDER = 500

# Пределы пагинации: защита от запроса всей таблицы одним запросом
DEFAULT_LIMIT = 50
MAX_LIMIT = 500

# Значения параметров страницы списка: столбцы сортировки и статус дела
CASE_SORT_FIELDS: tuple[str, ...] = ("fio", "number", "opened")
CASE_STATUSES: tuple[str, ...] = ("opened", "closed", "transferred")


def _clean_required_text(value: Any, label: str, max_length: int) -> str:
    """Снимает пробелы по краям и требует непустое значение."""
    cleaned = str(value).strip() if value is not None else ""
    if not cleaned:
        raise ValueError(f"{label}: значение обязательно")
    if len(cleaned) > max_length:
        raise ValueError(f"{label}: не длиннее {max_length} символов")
    return cleaned


def _clean_optional_text(
    value: Any, label: str, max_length: int | None = None
) -> str | None:
    """Снимает пробелы по краям; пустая строка означает «значения нет»."""
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    if max_length is not None and len(cleaned) > max_length:
        raise ValueError(f"{label}: не длиннее {max_length} символов")
    return cleaned


def _empty_date_to_none(value: Any) -> Any:
    """Пустое поле <input type="date"> означает «дата не задана»."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return value


class CaseCreate(BaseModel):
    """Создание дела: обязательны номер, фамилия и имя наследодателя."""

    case_number: str
    case_start_date: date | None = None
    case_end_date: date | None = None
    deceased_last_name: str
    deceased_first_name: str
    deceased_middle_name: str | None = None
    deceased_birth_date: date | None = None
    deceased_birth_place: str | None = None
    deceased_death_date: date | None = None
    death_act_number: str | None = None
    death_act_date: date | None = None
    death_act_authority: str | None = None
    document_name: str | None = None
    document_number: str | None = None
    document_issued_by: str | None = None
    document_issue_date: date | None = None
    deceased_last_address: str | None = None
    note: str | None = None
    draft_state: str | None = None
    case_folder: str | None = None
    opened_flag: bool = True
    is_transferred: bool = False

    @field_validator("case_number")
    @classmethod
    def validate_case_number(cls, value: str) -> str:
        """Номер дела обязателен; пробелы по краям не хранятся."""
        return _clean_required_text(value, "Номер дела", MAX_CASE_NUMBER)

    @field_validator("deceased_last_name", "deceased_first_name")
    @classmethod
    def validate_name_part(cls, value: str) -> str:
        """Фамилия и имя наследодателя обязательны."""
        return _clean_required_text(value, "ФИО наследодателя", MAX_NAME_PART)

    @field_validator("deceased_middle_name")
    @classmethod
    def validate_middle_name(cls, value: str | None) -> str | None:
        """Отчество необязательно: пустая строка становится NULL."""
        return _clean_optional_text(value, "Отчество", MAX_NAME_PART)

    @field_validator("death_act_number")
    @classmethod
    def validate_death_act_number(cls, value: str | None) -> str | None:
        """Номер акта о смерти необязателен."""
        return _clean_optional_text(value, "Номер акта о смерти", MAX_DEATH_ACT_NUMBER)

    @field_validator("document_name")
    @classmethod
    def validate_document_name(cls, value: str | None) -> str | None:
        """Наименование документа необязательно."""
        return _clean_optional_text(value, "Документ", MAX_DOCUMENT_NAME)

    @field_validator("document_number")
    @classmethod
    def validate_document_number(cls, value: str | None) -> str | None:
        """Номер документа необязателен."""
        return _clean_optional_text(value, "Номер документа", MAX_DOCUMENT_NUMBER)

    @field_validator("draft_state")
    @classmethod
    def validate_draft_state(cls, value: str | None) -> str | None:
        """Папка наследственного дела необязательна: пустая строка — NULL."""
        return _clean_optional_text(value, "Папка дела", MAX_DRAFT_STATE)

    @field_validator("case_folder")
    @classmethod
    def validate_case_folder(cls, value: str | None) -> str | None:
        """Путь к папке дела необязателен: пустая строка — NULL."""
        return _clean_optional_text(value, "Путь к папке дела", MAX_CASE_FOLDER)

    @field_validator(
        "deceased_birth_place",
        "death_act_authority",
        "document_issued_by",
        "deceased_last_address",
        "note",
    )
    @classmethod
    def validate_long_text(cls, value: str | None) -> str | None:
        """Многострочные тексты: только пробелы по краям, пустое — NULL."""
        return _clean_optional_text(value, "Текст")

    @field_validator(
        "case_start_date",
        "case_end_date",
        "deceased_birth_date",
        "deceased_death_date",
        "death_act_date",
        "document_issue_date",
        mode="before",
    )
    @classmethod
    def validate_date(cls, value: Any) -> Any:
        """Пустая строка из формы — «дата не задана»."""
        return _empty_date_to_none(value)


class CaseUpdate(BaseModel):
    """Частичное обновление: не переданное поле не меняется, null очищает.

    Обязательные в модели поля (номер, фамилия, имя) нельзя обнулить:
    переданный null для них — ошибка проверки, а не очистка.
    """

    case_number: str | None = None
    case_start_date: date | None = None
    case_end_date: date | None = None
    deceased_last_name: str | None = None
    deceased_first_name: str | None = None
    deceased_middle_name: str | None = None
    deceased_birth_date: date | None = None
    deceased_birth_place: str | None = None
    deceased_death_date: date | None = None
    death_act_number: str | None = None
    death_act_date: date | None = None
    death_act_authority: str | None = None
    document_name: str | None = None
    document_number: str | None = None
    document_issued_by: str | None = None
    document_issue_date: date | None = None
    deceased_last_address: str | None = None
    note: str | None = None
    draft_state: str | None = None
    case_folder: str | None = None
    opened_flag: bool | None = None
    is_transferred: bool | None = None

    @field_validator("case_number")
    @classmethod
    def validate_case_number(cls, value: str | None) -> str:
        """Номер дела обязателен, даже при частичном обновлении."""
        return _clean_required_text(value, "Номер дела", MAX_CASE_NUMBER)

    @field_validator("deceased_last_name", "deceased_first_name")
    @classmethod
    def validate_name_part(cls, value: str | None) -> str:
        """Фамилия и имя наследодателя обязательны."""
        return _clean_required_text(value, "ФИО наследодателя", MAX_NAME_PART)

    @field_validator("deceased_middle_name")
    @classmethod
    def validate_middle_name(cls, value: str | None) -> str | None:
        """Переданная пустая строка очищает отчество."""
        return _clean_optional_text(value, "Отчество", MAX_NAME_PART)

    @field_validator("death_act_number")
    @classmethod
    def validate_death_act_number(cls, value: str | None) -> str | None:
        """Переданная пустая строка очищает номер акта о смерти."""
        return _clean_optional_text(value, "Номер акта о смерти", MAX_DEATH_ACT_NUMBER)

    @field_validator("document_name")
    @classmethod
    def validate_document_name(cls, value: str | None) -> str | None:
        """Переданная пустая строка очищает наименование документа."""
        return _clean_optional_text(value, "Документ", MAX_DOCUMENT_NAME)

    @field_validator("document_number")
    @classmethod
    def validate_document_number(cls, value: str | None) -> str | None:
        """Переданная пустая строка очищает номер документа."""
        return _clean_optional_text(value, "Номер документа", MAX_DOCUMENT_NUMBER)

    @field_validator("draft_state")
    @classmethod
    def validate_draft_state(cls, value: str | None) -> str | None:
        """Переданная пустая строка очищает папку наследственного дела."""
        return _clean_optional_text(value, "Папка дела", MAX_DRAFT_STATE)

    @field_validator("case_folder")
    @classmethod
    def validate_case_folder(cls, value: str | None) -> str | None:
        """Переданная пустая строка очищает путь к папке дела."""
        return _clean_optional_text(value, "Путь к папке дела", MAX_CASE_FOLDER)

    @field_validator(
        "deceased_birth_place",
        "death_act_authority",
        "document_issued_by",
        "deceased_last_address",
        "note",
    )
    @classmethod
    def validate_long_text(cls, value: str | None) -> str | None:
        """Переданная пустая строка очищает текстовое поле."""
        return _clean_optional_text(value, "Текст")

    @field_validator(
        "case_start_date",
        "case_end_date",
        "deceased_birth_date",
        "deceased_death_date",
        "death_act_date",
        "document_issue_date",
        mode="before",
    )
    @classmethod
    def validate_date(cls, value: Any) -> Any:
        """Пустая дата из формы очищает поле."""
        return _empty_date_to_none(value)


class CaseShort(BaseModel):
    """Строка списка дел: номер, ФИО наследодателя, дата начала и статус."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    case_number: str
    deceased_last_name: str
    deceased_first_name: str
    deceased_middle_name: str | None = None
    deceased_birth_date: date | None = None
    deceased_death_date: date | None = None
    case_start_date: date | None = None
    opened_flag: bool


class CaseRead(BaseModel):
    """Карточка дела целиком: все поля модели."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    case_number: str
    case_start_date: date | None = None
    case_end_date: date | None = None
    deceased_last_name: str
    deceased_first_name: str
    deceased_middle_name: str | None = None
    deceased_birth_date: date | None = None
    deceased_birth_place: str | None = None
    deceased_death_date: date | None = None
    death_act_number: str | None = None
    death_act_date: date | None = None
    death_act_authority: str | None = None
    document_name: str | None = None
    document_number: str | None = None
    document_issued_by: str | None = None
    document_issue_date: date | None = None
    deceased_last_address: str | None = None
    note: str | None = None
    draft_state: str | None = None
    case_folder: str | None = None
    opened_flag: bool
    is_transferred: bool
    created_at: datetime


class CaseListParams(BaseModel):
    """Параметры списка: пагинация, фильтры панели, поиск и сортировка.

    ``opened_flag`` и ``search`` — прежние параметры JSON-API (поиск сразу
    по номеру и ФИО); ``deceased``/``case_number`` — раздельные поля панели
    фильтров, ``opened_year``/``closed_year`` — годы начала и окончания,
    ``status`` — «открыто / окончено / передано», ``hide_transferred`` —
    чекбокс «Скрыть переданные».
    """

    limit: int = Field(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)
    offset: int = Field(0, ge=0)
    opened_flag: bool | None = None
    search: str | None = None
    deceased: str | None = None
    case_number: str | None = None
    opened_year: int | None = Field(None, ge=1900, le=2100)
    closed_year: int | None = Field(None, ge=1900, le=2100)
    status: Literal["opened", "closed", "transferred"] | None = None
    hide_transferred: bool = False
    sort_by: Literal["fio", "number", "opened"] = "number"
    sort_dir: Literal["asc", "desc"] = "asc"

    @field_validator("search")
    @classmethod
    def validate_search(cls, value: str | None) -> str | None:
        """Пустая строка поиска означает «без поиска»."""
        return _clean_optional_text(value, "Поиск")

    @field_validator("deceased", "case_number")
    @classmethod
    def validate_panel_text(cls, value: str | None) -> str | None:
        """Пустое поле панели фильтров — «условие не задано»."""
        return _clean_optional_text(value, "Фильтр")

    def filters(self) -> dict[str, Any]:
        """Условия выборки одним словарём: их принимают list_cases/count_cases."""
        return {
            "opened_flag": self.opened_flag,
            "search": self.search,
            "deceased": self.deceased,
            "case_number": self.case_number,
            "opened_year": self.opened_year,
            "closed_year": self.closed_year,
            "status": self.status,
            "hide_transferred": self.hide_transferred,
        }


class CaseListResponse(BaseModel):
    """Ответ списка: порция, общее число и параметры выборки."""

    items: list[CaseShort]
    total: int
    limit: int
    offset: int
