"""Запросы к таблице ``notary_probate.cases``.

Слой без бизнес-логики: здесь только выборки, вставка и удаление. Уникальность
номера, проверка существования дела и сообщения об ошибках — в
app/services/case_service.py.
"""
from typing import Any

from sqlalchemy import ColumnElement, Integer, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.case import Case


def fio_expression() -> ColumnElement[str]:
    """ФИО наследодателя одной строкой: «Фамилия Имя Отчество».

    Отчество может быть не задано, поэтому вместо конкатенации с NULL
    (она дала бы NULL на всё выражение) берётся COALESCE. Оператор ``+``
    у текстовых колонок SQLAlchemy переводит в ``||``.
    """
    return (
        Case.deceased_last_name
        + " "
        + Case.deceased_first_name
        + " "
        + func.coalesce(Case.deceased_middle_name, "")
    )


def _like_pattern(search: str) -> str:
    """Шаблон ILIKE: символы % и _ в запросе ищутся буквально."""
    escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def number_tail_expression() -> ColumnElement[str]:
    """Часть номера дела после первого «-»: у 44438252-240/2026 — «240/2026».

    Префикс до дефиса — служебный идентификатор записи, порядок в реестре
    задаёт собственно номер дела. Регулярное выражение даёт всё после
    первого дефиса (номера вида 44438252-240/2026), а номер без дефиса
    сравнивается целиком: COALESCE подставляет его вместо NULL.
    """
    tail = func.substring(Case.case_number, r"-([\s\S]*)$")
    return func.coalesce(tail, Case.case_number)


def _number_sort_columns() -> tuple[Any, ...]:
    """Ключ сортировки по номеру: номер и год из части после «-».

    Сравнение числовое, а не строковое: 9/2025 идёт раньше 10/2026, хотя
    строка «10» меньше «9». Часть после «/» — год: при одинаковом номере
    дела разных лет порядок задаёт он. Текст самой части — последний ключ:
    так номера без цифр («б/н») всё равно упорядочены.
    """
    tail = number_tail_expression()
    return (
        cast(func.substring(tail, r"^(\d+)"), Integer),
        cast(func.substring(tail, r"/(\d+)"), Integer),
        tail,
    )


# Столбцы сортировки списка: key — значение параметра sort страницы
SORT_COLUMNS: dict[str, tuple[Any, ...]] = {
    "number": _number_sort_columns(),
    "fio": (
        Case.deceased_last_name,
        Case.deceased_first_name,
        Case.deceased_middle_name,
    ),
    "opened": (Case.case_start_date,),
}


def _order_by(sort_by: str, sort_dir: str) -> list[Any]:
    """Порядок строк: выбранный столбец, NULL в конце, id — для устойчивости.

    NULL в конце нужен годам и датам: дела без даты начала или окончания
    не должны занимать первые строки при сортировке по убыванию.
    """
    columns = SORT_COLUMNS.get(sort_by, SORT_COLUMNS["number"])
    ordered = [
        column.desc().nulls_last() if sort_dir == "desc" else column.asc().nulls_last()
        for column in columns
    ]
    return [*ordered, Case.id.asc()]


def _conditions(
    *,
    opened_flag: bool | None = None,
    search: str | None = None,
    case_number: str | None = None,
    opened_year: int | None = None,
    closed_year: int | None = None,
    status: str | None = None,
    hide_transferred: bool = False,
) -> list[ColumnElement[bool]]:
    """Условия фильтра и поиска — общие для выборки строк и подсчёта total.

    Параметры приходят словарём CaseListParams.filters(): ``opened_flag``
    и ``search`` — прежние условия API, остальные — поля панели фильтров
    страницы списка. Отбора по наследодателю (``deceased``) здесь нет:
    регистр кириллицы в PostgreSQL с локалью C не сворачивается, поэтому
    этот фильтр применяет сервис (case_service.list_cases). Год начала
    и год окончания сравниваются с EXTRACT (year FROM …): отдельного года
    в таблице нет, а по дате индекс работает.
    """
    conditions: list[ColumnElement[bool]] = []
    if opened_flag is not None:
        conditions.append(Case.opened_flag.is_(opened_flag))
    if search:
        pattern = _like_pattern(search)
        conditions.append(
            or_(
                Case.case_number.ilike(pattern, escape="\\"),
                fio_expression().ilike(pattern, escape="\\"),
            )
        )
    if case_number:
        conditions.append(
            Case.case_number.ilike(_like_pattern(case_number), escape="\\")
        )
    if opened_year is not None:
        conditions.append(func.extract("year", Case.case_start_date) == opened_year)
    if closed_year is not None:
        conditions.append(func.extract("year", Case.case_end_date) == closed_year)
    if status == "opened":
        conditions.append(Case.opened_flag.is_(True))
    elif status == "closed":
        conditions.append(Case.opened_flag.is_(False))
    elif status == "transferred":
        conditions.append(Case.is_transferred.is_(True))
    if hide_transferred:
        conditions.append(Case.is_transferred.is_(False))
    return conditions


async def get_case(db: AsyncSession, case_id: int) -> Case | None:
    """Дело по идентификатору или None, если его нет."""
    return await db.get(Case, case_id)


async def get_case_by_number(db: AsyncSession, case_number: str) -> Case | None:
    """Дело по номеру: единственная строка или None (номер уникален)."""
    stmt = select(Case).where(Case.case_number == case_number)
    return (await db.execute(stmt)).scalar_one_or_none()


async def list_cases(
    db: AsyncSession,
    *,
    limit: int | None = None,
    offset: int = 0,
    sort_by: str = "number",
    sort_dir: str = "asc",
    **filters: Any,
) -> list[Case]:
    """Порция дел: условия — из filters(), порядок — sort_by/sort_dir.

    ``filters`` — словарь CaseListParams.filters(); без условий остаётся
    полный реестр. ``limit`` не задан — возвращаются все строки под
    условиями (так сервис отбирает дела по наследодателю в Python).
    Сортировка по умолчанию прежняя: номер по возрастанию.
    """
    stmt = select(Case)
    conditions = _conditions(**filters)
    if conditions:
        stmt = stmt.where(*conditions)
    stmt = stmt.order_by(*_order_by(sort_by, sort_dir))
    if limit is not None:
        stmt = stmt.limit(limit)
    if offset:
        stmt = stmt.offset(offset)
    return list((await db.scalars(stmt)).all())


async def count_cases(db: AsyncSession, **filters: Any) -> int:
    """Общее число дел под теми же условиями, что и у list_cases."""
    stmt = select(func.count()).select_from(Case)
    conditions = _conditions(**filters)
    if conditions:
        stmt = stmt.where(*conditions)
    return int((await db.scalar(stmt)) or 0)


async def list_cases_by_numbers(
    db: AsyncSession, case_numbers: list[str]
) -> list[Case]:
    """Существующие дела с указанными номерами — целиком, для экспорта.

    Нужно экспорту из базы Access: по этой выборке видно, какие дела уже
    скопированы в портал, какие номера заняты другими делами и у каких дел
    пора обновить папку наследственного дела (значение ``draft_state``).
    Сравнение и нормализацию ФИО, а также решение об обновлении делает
    сервис — здесь только чтение.
    """
    if not case_numbers:
        return []
    stmt = select(Case).where(Case.case_number.in_(case_numbers))
    return list((await db.scalars(stmt)).all())


async def add_case(db: AsyncSession, values: dict[str, Any]) -> Case:
    """Добавляет дело в сессию; flush даёт id, коммит — делу сервиса."""
    case = Case(**values)
    db.add(case)
    await db.flush()
    return case


async def delete_case(db: AsyncSession, case: Case) -> None:
    """Ставит дело на физическое удаление; коммит — делу сервиса."""
    await db.delete(case)
    await db.flush()
