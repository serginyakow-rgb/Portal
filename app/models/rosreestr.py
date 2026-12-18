"""Ответы из Росреестра: почтовые выгрузки и объекты недвижимости.

Раздел «Ответы из Росреестра» принимает ZIP-архивы из почтового ящика,
разбирает XML документа и связывает выгрузку с наследственным делом.
Таблиц три:

* ``rosreestr_responses`` — одна строка на ZIP-архив (или «голый» XML):
  письмо, исходное имя файла, путь к сохранённому архиву, распознанный тип
  документа, наследодатель, первый объект (для списка; без доли) и ссылка
  на дело;
* ``rosreestr_response_hashes`` — отпечатки содержимого импортированных
  ответов (SHA-256 документов): по ним письмо с тем же документом по другой
  ссылке узнаётся как дубль, даже если история файлов потеряна или документ
  уже выгружен из истории;
* ``properties`` — объекты недвижимости, попавшие в дело из ответа: один
  объект — одна строка. ``source_response_id`` помнит, какой ответ создал
  строку: отвязка удаляет только созданное ею и не трогает объекты,
  заведённые вручную или другим ответом.

Схема PostgreSQL задана в моделях, а не только в миграции: SQLAlchemy строит
те же имена и в запросах, и в метаданных, из которых сверяется autogenerate.
"""
from datetime import date, datetime, timezone

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.case import CASES_SCHEMA


class RosreestrResponse(Base):
    """ZIP-архив (или XML) ответа Росреестра, принятый из почты.

    ``message_id`` уникален: одно и то же письмо не импортируется дважды,
    даже если сотрудник повторно нажмёт «Проверить почту». Поля документа
    (``doc_type``, ``root_tag``, ``display_name``, наследодатель, первый
    объект) заполняет разбор XML; ``error`` — причина, по которой разобрать
    файл не удалось (тогда тип и объекты пусты, но архив сохранён).
    ``stored_path`` — путь к сохранённому архиву внутри STORAGE_DIR.
    Архив остаётся у записи и после отвязки: его можно скачать в любой момент.
    """

    __tablename__ = "rosreestr_responses"
    __table_args__ = (
        # Список раздела: свежие ответы сверху, фильтр по типу и статусу
        Index("ix_rosreestr_responses_received_at", "received_at"),
        Index("ix_rosreestr_responses_case_id", "case_id"),
        Index("ix_rosreestr_responses_doc_type", "doc_type"),
        {"schema": CASES_SCHEMA},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Идентификатор письма: Message-ID, а при его отсутствии — UID письма.
    # Повторный импорт того же письма пропускается
    message_id: Mapped[str] = mapped_column(String(500), nullable=False, unique=True)
    subject: Mapped[str | None] = mapped_column(Text, nullable=True)
    sender: Mapped[str | None] = mapped_column(String(300), nullable=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    # Исходное имя вложения и путь к сохранённому архиву
    file_name: Mapped[str] = mapped_column(String(500), nullable=False)
    stored_path: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Результат классификации: 7 типов документов и корневой тег схемы
    doc_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    root_tag: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Человеческое имя для интерфейса: «Выписка из ЕГРН о правах ул. Ленина,
    # д. 30» или «Справка о правах отдельного лица Иванов Иван Иванович»
    # (ФИО справки — полностью); внутренний ключ типа остаётся сокращённым
    display_name: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Наследодатель (правообладатель) и первый объект — для поиска и списка
    person_fio: Mapped[str | None] = mapped_column(String(300), nullable=True)
    person_birth_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    cadastral_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    object_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Наследственное дело: NULL — ответ ещё не связан. Удаление дела
    # не удаляет историю ответов — только снимает ссылку
    case_id: Mapped[int | None] = mapped_column(
        ForeignKey(f"{CASES_SCHEMA}.cases.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Как установлена связь: auto_fio, auto_cadastral, manual
    link_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Причина ошибки разбора; NULL — документ разобран
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    @property
    def created_at_local(self) -> datetime:
        """Момент создания записи в часовом поясе компьютера.

        В БД ``created_at`` хранится с часовым поясом (PostgreSQL отдаёт UTC),
        поэтому для показа на страницах время переводится в местное — так же
        компьютер показывает его в «Запись создана» и в столбце «Получено».
        """
        if self.created_at.tzinfo is None:
            return self.created_at.replace(tzinfo=timezone.utc).astimezone()
        return self.created_at.astimezone()

    def __repr__(self) -> str:  # pragma: no cover - отладочное представление
        return f"<RosreestrResponse id={self.id} file_name={self.file_name!r}>"


class RosreestrResponseHash(Base):
    """Отпечаток содержимого ответа: защита от повторного импорта документа.

    ``sha256`` — первичный ключ: отпечаток документа (PDF, а без него XML
    или сам файл — см. ``rosreestr_fingerprint.ArchiveFingerprint.
    identity_hashes``) помнится один раз и указывает на первый ответ, в
    котором встретился. Повтор того же документа по новой ссылке из письма
    отсекается до создания строки, даже если файл уже выпал из истории
    последних десяти. Удаление ответа снимает его отпечатки (ON DELETE
    CASCADE): документ снова можно импортировать письмом.
    """

    __tablename__ = "rosreestr_response_hashes"
    __table_args__ = (
        Index("ix_rosreestr_response_hashes_response_id", "response_id"),
        {"schema": CASES_SCHEMA},
    )

    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    response_id: Mapped[int] = mapped_column(
        ForeignKey(f"{CASES_SCHEMA}.rosreestr_responses.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    def __repr__(self) -> str:  # pragma: no cover - отладочное представление
        return (
            f"<RosreestrResponseHash sha256={self.sha256[:12]!r} "
            f"response_id={self.response_id}>"
        )


class Property(Base):
    """Объект недвижимости наследственного дела.

    Строка появляется при связывании ответа с делом: кадастровый номер,
    тип объекта, адрес и доля берутся из XML. ``source`` показывает, как
    объект попал в дело (auto_fio, auto_cadastral, manual), а
    ``source_response_id`` — каким ответом создан. Отвязка ответа удаляет
    только его строки.
    """

    __tablename__ = "properties"
    __table_args__ = (
        Index("ix_properties_case_id", "case_id"),
        Index("ix_properties_cadastral_number", "cadastral_number"),
        {"schema": CASES_SCHEMA},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Дело, к которому относится объект: удаление дела удаляет его объекты
    case_id: Mapped[int] = mapped_column(
        ForeignKey(f"{CASES_SCHEMA}.cases.id", ondelete="CASCADE"),
        nullable=False,
    )
    cadastral_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    object_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    share: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Источник строки: auto_fio, auto_cadastral, manual
    source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Ответ, создавший строку; удаление ответа оставляет объект в деле
    source_response_id: Mapped[int | None] = mapped_column(
        ForeignKey(f"{CASES_SCHEMA}.rosreestr_responses.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    def __repr__(self) -> str:  # pragma: no cover - отладочное представление
        return (
            f"<Property id={self.id} case_id={self.case_id} "
            f"cadastral_number={self.cadastral_number!r}>"
        )
