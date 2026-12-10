"""Модель реестра наследственных дел: схема notary_probate, таблица cases.

Таблица одна: наследники, объекты имущества, чек-листы и данные Росреестра
появятся отдельными модулями, поэтому дочерних таблиц и внешних ключей здесь
нет. Схема PostgreSQL задана в модели, а не только в миграции: так SQLAlchemy
строит те же имена и в запросах, и в метаданных, из которых сверяется
autogenerate.
"""
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    false,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

# Схема PostgreSQL, в которой живёт реестр наследственных дел
CASES_SCHEMA = "notary_probate"


class Case(Base):
    """Наследственное дело: реквизиты дела и данные наследодателя.

    Поля — только атрибуты дела (дата начала производства, дата и акт смерти,
    документ наследодателя, адрес наследодателя, папка дела) и техническая
    ``created_at``: «даты запроса/ответа» в реестре не хранятся.

    Индексы: ``ix_cases_case_number`` — поиск и сортировка списка по номеру;
    ``ix_cases_deceased_fio`` — поиск по ФИО наследодателя, порядок колонок
    совпадает с конкатенацией в запросе поиска; ``ix_cases_case_end_date`` —
    фильтр «Окончено» (год даты окончания); ``ix_cases_is_transferred`` —
    чекбокс «Скрыть переданные» и статус «Передано».
    """

    __tablename__ = "cases"
    __table_args__ = (
        Index("ix_cases_case_number", "case_number"),
        Index(
            "ix_cases_deceased_fio",
            "deceased_last_name",
            "deceased_first_name",
            "deceased_middle_name",
        ),
        Index("ix_cases_case_end_date", "case_end_date"),
        Index("ix_cases_is_transferred", "is_transferred"),
        {"schema": CASES_SCHEMA},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Номер дела уникален: дубликат — ошибка CASE_NUMBER_DUPLICATE (409)
    case_number: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    # Дата начала производства по делу (не дата запроса — атрибут дела)
    case_start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Дата окончания производства: по ней фильтр «Окончено» (год)
    case_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    deceased_last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    deceased_first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    deceased_middle_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    deceased_birth_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    deceased_birth_place: Mapped[str | None] = mapped_column(Text, nullable=True)
    deceased_death_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    # Акт о смерти: номер, дата и орган, выдавший документ
    death_act_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    death_act_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    death_act_authority: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Документ наследодателя: наименование, номер, кем и когда выдан.
    # Все четыре поля необязательные: у дел из Access этих сведений нет
    document_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    document_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    document_issued_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    document_issue_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    deceased_last_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Состояние заявки на регистрацию дела в ЕИС (колонка DraftState базы
    # нотариуса). Заполняется только экспортом из Access — в форме правки
    # поля нет.
    draft_state: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Полный путь к папке наследственного дела на компьютере портала: его
    # записывает кнопка «Создать» на вкладке «Запросы» карточки. Экспорт
    # из Access это поле не трогает.
    case_folder: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Открыто ли дело (статус «открыто/закрыто» в списке и карточке)
    opened_flag: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    # Дело передано (в архив или другому нотариусу): фильтр «Скрыть переданные»
    is_transferred: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # Техническая отметка создания записи; схема TIMESTAMPTZ (с поясом)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    def __repr__(self) -> str:  # pragma: no cover - отладочное представление
        return f"<Case id={self.id} number={self.case_number!r}>"
