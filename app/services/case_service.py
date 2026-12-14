"""Бизнес-логика реестра наследственных дел.

Сервис — единственное место, где живут правила: номер дела обязателен и
уникален, отсутствующее дело превращается в CaseNotFound, частичное
обновление применяет только переданные поля, транзакцией владеет сервис.
Про Jinja2 и HTTP сервис не знает: он возвращает ORM-объекты, а маршруты
(JSON- и HTML-) сами решают, как их показать.
"""
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import CaseNotFound, CaseNumberDuplicate, CaseValidationError
from app.models.case import Case
from app.repositories import case_repository as repository
from app.schemas.case import MAX_CASE_FOLDER, CaseCreate, CaseListParams, CaseUpdate


@dataclass(frozen=True)
class ImportResult:
    """Итог экспорта из базы Access: сколько дел добавлено и пропущено."""

    # Добавлено новых дел
    added: int = 0
    # Пропущено: дело с тем же номером и ФИО уже есть в реестре
    skipped_copied: int = 0
    # Пропущено: номер занят делом с другим наследодателем
    skipped_conflict: int = 0
    # Уже скопированные дела, у которых обновилась папка наследственного дела
    updated: int = 0


def _fio_key(
    last_name: str | None, first_name: str | None, middle_name: str | None
) -> str:
    """Ключ сравнения ФИО наследодателя: регистр и лишние пробелы не важны."""
    fio = f"{last_name or ''} {first_name or ''} {middle_name or ''}"
    return " ".join(fio.casefold().split())


def _clean_case_number(value: object) -> str:
    """Номер дела без пробелов по краям; пустая строка — ошибка валидации.

    Схемы Pydantic проверяют это же правило раньше. Повтор здесь нужен для
    вызовов сервиса в обход схем (HTML-роут передаёт уже готовый CaseCreate,
    но правило не должно держаться на том, кто вызвал сервис).
    """
    cleaned = str(value).strip() if value is not None else ""
    if not cleaned:
        raise CaseValidationError(
            "Номер дела обязателен", errors=["Номер дела обязателен"]
        )
    return cleaned


async def _ensure_number_is_free(
    db: AsyncSession, case_number: str, *, exclude_id: int | None = None
) -> None:
    """Проверяет, что номер не занят другим делом (свой же номер — не дубликат)."""
    existing = await repository.get_case_by_number(db, case_number)
    if existing is not None and existing.id != exclude_id:
        raise CaseNumberDuplicate()


async def list_cases(
    db: AsyncSession, params: CaseListParams
) -> tuple[list[Case], int]:
    """Порция дел и общее число под теми же условиями (для «Стр. X из Y»).

    Условия и порядок берутся из params целиком: панель фильтров страницы
    и параметры JSON-API собираются в один CaseListParams.

    Отбор по наследодателю (``deceased``) идёт в Python: LIKE в PostgreSQL
    с локалью C не сворачивает регистр кириллицы, поэтому поиск «иванов»
    не нашёл бы «Иванов». Правило то же, что в «Базе знаний» и «Задачах»:
    дела под остальными условиями выбираются запросом, затем отбираются
    по ФИО без учёта регистра и режутся на страницу.
    """
    filters = params.filters()
    deceased = filters.pop("deceased", None)
    if deceased:
        needle = " ".join(deceased.casefold().split())
        rows = await repository.list_cases(
            db,
            sort_by=params.sort_by,
            sort_dir=params.sort_dir,
            **filters,
        )
        found = [
            case
            for case in rows
            if needle
            in _fio_key(
                case.deceased_last_name,
                case.deceased_first_name,
                case.deceased_middle_name,
            )
        ]
        page = found[params.offset : params.offset + params.limit]
        return page, len(found)
    total = await repository.count_cases(db, **filters)
    items = await repository.list_cases(
        db,
        limit=params.limit,
        offset=params.offset,
        sort_by=params.sort_by,
        sort_dir=params.sort_dir,
        **filters,
    )
    return items, total


async def get_case(db: AsyncSession, case_id: int) -> Case:
    """Дело или CaseNotFound (404 CASE_NOT_FOUND)."""
    case = await repository.get_case(db, case_id)
    if case is None:
        raise CaseNotFound()
    return case


async def create_case(db: AsyncSession, data: CaseCreate) -> Case:
    """Создаёт дело: проверяет номер и перехватывает гонку по уникальности."""
    values = data.model_dump()
    values["case_number"] = _clean_case_number(values["case_number"])
    await _ensure_number_is_free(db, values["case_number"])
    try:
        case = await repository.add_case(db, values)
        await db.commit()
    except IntegrityError as exc:
        # Между проверкой и вставкой номер мог занять другой сотрудник:
        # ограничение БД — последняя инстанция, ответ тот же 409
        await db.rollback()
        raise CaseNumberDuplicate() from exc
    return case


async def import_cases(db: AsyncSession, cases: Sequence[CaseCreate]) -> ImportResult:
    """Переносит дела из базы Access, пропуская уже скопированные.

    Дело считается скопированным, если в реестре уже есть дело с тем же
    номером и тем же ФИО наследодателя: повторный экспорт того же года
    ничего не дублирует. Если номер занят делом с другим наследодателем,
    строка пропускается и попадает в отчёт — номер в реестре уникален.

    У уже скопированного дела обновляется папка наследственного дела
    (``draft_state``): в базе нотариуса состояние заявки на регистрацию
    меняется, и повторный экспорт доводит его до портала. Пустое значение
    из файла уже записанную папку не стирает.

    Все вставки и обновления идут одной транзакцией: обрыв не оставит
    половину года.
    """
    numbers = [case.case_number for case in cases]
    existing = {
        case.case_number: case
        for case in await repository.list_cases_by_numbers(db, numbers)
    }
    added = skipped_copied = skipped_conflict = updated = 0
    try:
        for case in cases:
            values = case.model_dump()
            key = _fio_key(
                values["deceased_last_name"],
                values["deceased_first_name"],
                values["deceased_middle_name"],
            )
            known = existing.get(values["case_number"])
            if known is not None:
                known_key = _fio_key(
                    known.deceased_last_name,
                    known.deceased_first_name,
                    known.deceased_middle_name,
                )
                if known_key != key:
                    skipped_conflict += 1
                    continue
                skipped_copied += 1
                draft_state = values["draft_state"]
                if draft_state and known.draft_state != draft_state:
                    known.draft_state = draft_state
                    updated += 1
                continue
            added_case = await repository.add_case(db, values)
            existing[values["case_number"]] = added_case
            added += 1
        if added or updated:
            await db.commit()
    except IntegrityError as exc:
        # Номер заняли между выборкой и вставкой — правило то же, что в create_case
        await db.rollback()
        raise CaseNumberDuplicate() from exc
    return ImportResult(
        added=added,
        skipped_copied=skipped_copied,
        skipped_conflict=skipped_conflict,
        updated=updated,
    )


async def set_case_folder(db: AsyncSession, case_id: int, folder: str) -> Case:
    """Запоминает полный путь к папке наследственного дела.

    Путь строит карточка дела (``app/core/case_folder.py``): здесь только
    запись значения, проверка длины колонки и COMMIT. Пустая строка очищает
    поле — как у остальных необязательных реквизитов.
    """
    case = await get_case(db, case_id)
    text = (folder or "").strip()
    if len(text) > MAX_CASE_FOLDER:
        raise CaseValidationError(
            f"Путь к папке дела длиннее {MAX_CASE_FOLDER} символов",
            errors=[f"Путь к папке дела длиннее {MAX_CASE_FOLDER} символов"],
        )
    case.case_folder = text or None
    await db.commit()
    return case


async def update_case(db: AsyncSession, case_id: int, data: CaseUpdate) -> Case:
    """Применяет только переданные поля; null очищает необязательное поле."""
    case = await get_case(db, case_id)
    changes = data.model_dump(exclude_unset=True)
    if "case_number" in changes:
        changes["case_number"] = _clean_case_number(changes["case_number"])
        await _ensure_number_is_free(db, changes["case_number"], exclude_id=case.id)
    for field, value in changes.items():
        setattr(case, field, value)
    if not changes:
        # Передан пустой объект: менять нечего, отвечаем текущим делом
        return case
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise CaseNumberDuplicate() from exc
    return case


async def delete_case(db: AsyncSession, case_id: int) -> None:
    """Физически удаляет дело; отсутствующее — CaseNotFound (404)."""
    case = await get_case(db, case_id)
    await repository.delete_case(db, case)
    await db.commit()
