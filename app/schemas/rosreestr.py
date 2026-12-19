"""Схемы (Pydantic v2) раздела «Ответы из Росреестра».

Список отдаёт короткую строку на архив, карточка — все реквизиты и объекты.
Параметры списка собирают пагинацию, фильтры типа и статуса и поиск; статус
``linked`` означает «есть дело», ``unlinked`` — «дело ещё не выбрано».
"""
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Пределы пагинации — как у реестра наследственных дел
DEFAULT_LIMIT = 50
MAX_LIMIT = 500

# Статусы ответа: связан с делом или нет
RESPONSE_STATUSES: tuple[str, ...] = ("linked", "unlinked")
# Столбцы сортировки списка: ключ «received» — столбец «Получено»
# (момент создания записи, created_at с датой и временем), «document» —
# столбец «Дата и документ» (дата документа, received_at)
ROSREESTR_SORT_FIELDS: tuple[str, ...] = ("received", "document")
# Источники связи: по ФИО, по кадастровому номеру, вручную
LINK_SOURCES: tuple[str, ...] = ("auto_fio", "auto_cadastral", "manual")

LINK_SOURCE_LABELS: dict[str, str] = {
    "auto_fio": "связано по ФИО",
    "auto_cadastral": "связано по кад. номеру",
    "manual": "связано вручную",
}


class RosreestrPropertyRead(BaseModel):
    """Объект недвижимости, попавший в дело из ответа."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    case_id: int
    cadastral_number: str | None = None
    object_type: str | None = None
    address: str | None = None
    share: str | None = None
    source: str | None = None
    source_response_id: int | None = None
    created_at: datetime


class RosreestrResponseShort(BaseModel):
    """Строка списка ответов: документ, наследодатель, объект и дело."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    received_at: datetime
    file_name: str
    display_name: str | None = None
    doc_type: str | None = None
    person_fio: str | None = None
    person_birth_date: date | None = None
    cadastral_number: str | None = None
    object_type: str | None = None
    address: str | None = None
    case_id: int | None = None
    # Номер дела подставляется сервисом: связи в модели нет
    case_number: str | None = None
    link_source: str | None = None
    error: str | None = None


class RosreestrResponseRead(RosreestrResponseShort):
    """Карточка ответа: письмо, корневой тег и список объектов."""

    subject: str | None = None
    sender: str | None = None
    root_tag: str | None = None
    created_at: datetime
    properties: list[RosreestrPropertyRead] = Field(default_factory=list)


class RosreestrListParams(BaseModel):
    """Параметры списка: пагинация, тип документа, статус, поиск и сортировка.

    ``sort_by`` — столбец сортировки: «received» — «Получено» (момент
    создания записи ``created_at`` с датой и временем) или «document» —
    «Дата и документ» (дата документа ``received_at``); ``sort_dir`` —
    направление: по умолчанию новые сверху (``desc``), как в реестре
    наследственных дел.
    """

    limit: int = Field(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)
    offset: int = Field(0, ge=0)
    doc_type: str | None = None
    status: Literal["linked", "unlinked"] | None = None
    search: str | None = None
    sort_by: Literal["received", "document"] = "received"
    sort_dir: Literal["asc", "desc"] = "desc"

    @field_validator("doc_type", "search")
    @classmethod
    def validate_text(cls, value: str | None) -> str | None:
        """Пустое поле фильтра означает «условие не задано»."""
        cleaned = (value or "").strip()
        return cleaned or None

    def filters(self) -> dict[str, Any]:
        """Условия выборки одним словарём для репозитория."""
        return {
            "doc_type": self.doc_type,
            "status": self.status,
            "search": self.search,
        }


class RosreestrListResponse(BaseModel):
    """Ответ списка: порция строк, общее число и параметры выборки."""

    items: list[RosreestrResponseShort]
    total: int
    limit: int
    offset: int


class RosreestrLinkRequest(BaseModel):
    """Ручная привязка ответа к наследственному делу."""

    case_id: int = Field(gt=0)


class RosreestrSyncResult(BaseModel):
    """Итог импорта ответов: сколько писем и вложений обработано.

    ``busy`` — импорт не начинался: в этот момент уже идёт другой проход —
    проверка почты (планировщик другого экземпляра портала или кнопка в
    соседней вкладке) либо загрузка ZIP/XML кнопкой «Загрузить ZIP».
    Встречная операция не начинается, иначе два прохода приняли бы один
    документ по разным ссылкам за два новых (или один и тот же файл
    импортировался бы дважды).
    """

    configured: bool = True
    busy: bool = False
    scanned: int = 0
    added: int = 0
    skipped: int = 0
    linked: int = 0
    errors: list[str] = Field(default_factory=list)


class RosreestrAutolinkResult(BaseModel):
    """Итог автопривязки: сколько ответов проверено и связано."""

    checked: int = 0
    linked: int = 0
