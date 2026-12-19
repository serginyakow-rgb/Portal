"""Привязка ответов Росреестра к наследственным делам.

Автоматическая привязка идёт по двум признакам:

1. **кадастровый номер** — если объект с таким номером уже есть в деле,
   новый ответ относится к тому же делу (самый надёжный признак);
2. **ФИО и дата рождения** — ответ связывается с делом, у которого совпали
   фамилия и имя наследодателя, а отчество и дата рождения (если заданы
   с обеих сторон) не противоречат.

При связывании объекты ответа становятся строками ``properties`` с
источником auto_fio / auto_cadastral / manual. При отвязке удаляются только
эти строки: сохранённый архив остаётся у ответа, а объекты, заведённые другим
ответом или вручную, остаются в деле.

Повторная привязка (вручную или кнопкой «Автопривязка») заново разбирает
сохранённый архив: сводные поля ответа хранят только первый объект и не
содержат долю наследодателя. Если архив недоступен, используются эти поля —
привязка состоится, хотя доля может остаться пустой.

Две настройки раздела «Ответы из Росреестра» определяют, что делается
автоматически (``services/mail_settings``):

* «Привязывать ответ к наследственному делу автоматически» — без неё
  ``autolink_response`` не связывает ответ: это делает сотрудник вручную;
* «Скачивать файл ответа в папку наследственного дела» — решает, копировать
  ли архив в папку дела (``link_response(copy_file=...)``); действует только
  при включённой автопривязке.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.rosreestr_parser import (
    ParseError,
    ParsedDocument,
    parse_attachment,
)
from app.core.errors import RosreestrLinkError
from app.models.case import Case
from app.models.rosreestr import RosreestrResponse
from app.repositories import case_repository
from app.repositories import rosreestr_repository as repository
from app.schemas.case import CaseListParams
from app.schemas.rosreestr import RosreestrAutolinkResult
from app.services import case_service, mail_settings, rosreestr_files

logger = logging.getLogger(__name__)


class PropertyLike(Protocol):
    """Объект ответа: строка properties или результат разбора XML."""

    cadastral_number: str | None
    object_type: str | None
    address: str | None
    share: str | None


@dataclass(frozen=True)
class _PropertyInfo:
    """Объект из уже сохранённого ответа — когда XML под рукой нет."""

    cadastral_number: str | None
    object_type: str | None
    address: str | None
    share: str | None = None


@dataclass(frozen=True)
class LinkOutcome:
    """Итог привязки: ответ и копия архива в папке наследственного дела.

    ``file_error`` не отменяет привязку: дело и объекты уже сохранены. Карточка
    ответа показывает предупреждение, чтобы сотрудник создал папку или
    проверил её путь и при необходимости привязал ответ повторно.
    """

    response: RosreestrResponse
    file_path: Path | None = None
    file_error: str | None = None


def _normalize(value: str | None) -> str:
    """Ключ сравнения: регистр и лишние пробелы не важны."""
    return " ".join((value or "").casefold().split())


def same_person(
    case: Case, person_fio: str | None, birth_date: object | None
) -> bool:
    """Совпадает ли наследодатель дела с лицом из ответа.

    Фамилия и имя обязательны; отчество сравнивается, только когда оно есть
    у обеих сторон; дата рождения — только когда она есть у обеих. Пустая
    дата в деле не мешает: у дел из Access её часто нет.
    """
    parts = _normalize(person_fio).split()
    if len(parts) < 2:
        return False
    if _normalize(case.deceased_last_name) != parts[0]:
        return False
    if _normalize(case.deceased_first_name) != parts[1]:
        return False
    if (
        len(parts) > 2
        and case.deceased_middle_name
        and _normalize(case.deceased_middle_name) != parts[2]
    ):
        return False
    if (
        birth_date is not None
        and case.deceased_birth_date is not None
        and case.deceased_birth_date != birth_date
    ):
        return False
    return True


def _cadastral_numbers(properties: Sequence[PropertyLike]) -> list[str]:
    """Уникальные кадастровые номера объектов ответа в порядке появления."""
    numbers: list[str] = []
    for item in properties:
        value = (getattr(item, "cadastral_number", None) or "").strip()
        if value and value not in numbers:
            numbers.append(value)
    return numbers


def _summary_properties(response: RosreestrResponse) -> list[_PropertyInfo]:
    """Первый объект из сводных полей ответа — резерв без доли.

    Доля в ``rosreestr_responses`` не хранится: эти поля нужны списку и
    поиску. Резерв используется, только если сохранённый архив не удалось
    прочитать или разобрать.
    """
    if not response.cadastral_number:
        return []
    return [
        _PropertyInfo(
            cadastral_number=response.cadastral_number,
            object_type=response.object_type,
            address=response.address,
        )
    ]


def _parse_stored(
    stored_path: str | None, file_name: str | None, response_id: int
) -> ParsedDocument | None:
    """Читает и разбирает сохранённый архив ответа; None — файла нет.

    Разбор повторяет импорт: именно из XML берутся все объекты и доля
    наследодателя, которых нет в сводных полях записи ответа. Параметры
    передаются отдельно, чтобы ORM-объект не использовался в другом потоке.
    """
    path = rosreestr_files.resolve_path(stored_path)
    if path is None:
        return None
    try:
        return parse_attachment(file_name or path.name, path.read_bytes())
    except (OSError, ParseError) as exc:
        logger.warning(
            "Не удалось повторно разобрать архив ответа %s: %s", response_id, exc
        )
        return None


async def _properties_for_link(
    db: AsyncSession, response: RosreestrResponse
) -> Sequence[PropertyLike]:
    """Объекты для привязки: уже созданные, из архива или сводные поля.

    После отвязки созданных строк нет, поэтому архив разбирается заново.
    Это возвращает долю наследодателя и все объекты документа, а не только
    первый, сохранённый в полях ответа для списка.
    """
    stored = await repository.list_properties_by_response(db, response.id)
    if stored:
        return stored
    parsed = await asyncio.to_thread(
        _parse_stored, response.stored_path, response.file_name, response.id
    )
    if parsed is not None and parsed.properties:
        return parsed.properties
    return _summary_properties(response)


async def find_case(
    db: AsyncSession,
    response: RosreestrResponse,
    properties: Sequence[PropertyLike],
) -> tuple[Case | None, str | None]:
    """Дело и источник связи: кадастровый номер важнее ФИО."""
    for cadastral_number in _cadastral_numbers(properties):
        case_id = await repository.find_case_by_cadastral(db, cadastral_number)
        if case_id is not None:
            case = await case_repository.get_case(db, case_id)
            if case is not None:
                return case, "auto_cadastral"
    if response.person_fio:
        items, _ = await case_service.list_cases(
            db, CaseListParams(deceased=response.person_fio, limit=5)
        )
        for case in items:
            if same_person(case, response.person_fio, response.person_birth_date):
                return case, "auto_fio"
    return None, None


async def link_response(
    db: AsyncSession,
    response: RosreestrResponse,
    case: Case,
    source: str,
    properties: Sequence[PropertyLike],
    *,
    copy_file: bool = True,
) -> LinkOutcome:
    """Связывает ответ с делом, переносит новые объекты и копирует архив.

    Объект добавляется, только если в деле ещё нет объекта с таким кадастровым
    номером. Проверка идёт по всем объектам дела, а не только по строкам этого
    ответа: повторный ответ по той же недвижимости не создаёт дубль.

    Если ответ уже был связан с другим делом, его прежние строки удаляются:
    один ответ относится к одному делу. После коммита архив копируется в папку
    наследственного дела (``case.case_folder``), если ``copy_file`` включён, —
    под тем же именем, что сотрудник видит в карточке и получает при
    скачивании (``rosreestr_files.download_name``).
    Ошибка копирования не отменяет привязку — она возвращается в
    ``LinkOutcome.file_error``. Настройка «Скачивать файл ответа в папку
    дела» передаётся сюда вызывающими функциями.
    """
    if response.case_id is not None and response.case_id != case.id:
        await repository.delete_properties_by_response(db, response.id)
    response.case_id = case.id
    response.link_source = source

    existing = await repository.list_properties(db, case.id)
    known = {
        _normalize(item.cadastral_number)
        for item in existing
        if _normalize(item.cadastral_number)
    }
    for item in properties:
        cadastral_number = (getattr(item, "cadastral_number", None) or "").strip()
        address = (getattr(item, "address", None) or "").strip() or None
        if not cadastral_number and not address:
            continue
        key = _normalize(cadastral_number)
        if key and key in known:
            continue
        await repository.add_property(
            db,
            {
                "case_id": case.id,
                "cadastral_number": cadastral_number or None,
                "object_type": (getattr(item, "object_type", None) or "").strip()
                or None,
                "address": address,
                "share": (getattr(item, "share", None) or "").strip() or None,
                "source": source,
                "source_response_id": response.id,
            },
        )
        if key:
            known.add(key)
    await db.commit()

    file_path: Path | None = None
    file_error: str | None = None
    if copy_file:
        # Копия в папке дела называется так же, как скачанный файл и поле
        # «Имя файла» в карточке: короткое имя по XML, иначе сохранённое
        copy_name = await rosreestr_files.download_name(
            response.stored_path, response.file_name, response.received_at
        )
        try:
            file_path = await asyncio.to_thread(
                rosreestr_files.copy_to_case_folder,
                response.stored_path,
                case.case_folder,
                copy_name,
            )
        except OSError as exc:
            file_error = f"Файл ответа не скопирован в папку дела: {exc}"
            if case.case_folder:
                logger.warning(
                    "Ответ %s связан с делом %s, но файл не скопирован: %s",
                    response.id,
                    case.id,
                    exc,
                )
            else:
                logger.info(
                    "Ответ %s связан с делом %s без копии файла: папка не задана",
                    response.id,
                    case.id,
                )
    return LinkOutcome(response=response, file_path=file_path, file_error=file_error)


async def autolink_response(
    db: AsyncSession,
    response: RosreestrResponse,
    properties: Sequence[PropertyLike] | None = None,
) -> bool:
    """Пытается связать один ответ; True — связь установлена.

    Настройка «Привязывать ответ к наследственному делу автоматически»
    проверяется здесь: если она выключена, ответ остаётся несвязанным до
    ручной привязки сотрудником. Вторая настройка («Скачивать файл ответа
    в папку дела») решает, копировать ли архив. Обе — общие для раздела
    «Ответы из Росреестра» (mail_settings.processing_settings).

    Если разобранные объекты не переданы, они берутся из уже созданных строк,
    а после отвязки — из сохранённого архива. Так повторная автопривязка
    сохраняет долю наследодателя.
    """
    if response.case_id is not None:
        return False
    processing = await asyncio.to_thread(mail_settings.processing_settings)
    if not processing.auto_link:
        return False
    if properties is None:
        properties = await _properties_for_link(db, response)
    case, source = await find_case(db, response, properties)
    if case is None or source is None:
        return False
    await link_response(
        db,
        response,
        case,
        source,
        properties,
        copy_file=processing.auto_copy_to_case,
    )
    return True


async def autolink_all(db: AsyncSession) -> RosreestrAutolinkResult:
    """Пробует связать все несвязанные ответы; ошибки одного не мешают другим."""
    responses = await repository.list_unlinked(db)
    linked = 0
    for response in responses:
        try:
            if await autolink_response(db, response):
                linked += 1
        except Exception:  # noqa: BLE001 — пакетная операция продолжается
            await db.rollback()
            logger.exception("Автопривязка ответа %s не удалась", response.id)
    return RosreestrAutolinkResult(checked=len(responses), linked=linked)


async def candidate_cases(
    db: AsyncSession, response: RosreestrResponse, limit: int = 5
) -> list[Case]:
    """Дела, похожие на ответ по ФИО и дате рождения, — подсказка в карточке."""
    if not response.person_fio:
        return []
    items, _ = await case_service.list_cases(
        db, CaseListParams(deceased=response.person_fio, limit=limit)
    )
    return [
        case
        for case in items
        if same_person(case, response.person_fio, response.person_birth_date)
    ]


async def link_manual(
    db: AsyncSession, response: RosreestrResponse, case_id: int
) -> LinkOutcome:
    """Ручная привязка к выбранному делу; неизвестное дело — ошибка.

    После отвязки объекты созданных строк уже удалены, поэтому они заново
    разбираются из сохранённого архива — вместе с долей наследодателя.
    Копия архива в папку дела зависит от настройки «Скачивать файл ответа
    в папку наследственного дела» — общей для раздела.
    """
    case = await case_repository.get_case(db, case_id)
    if case is None:
        raise RosreestrLinkError("Дело не найдено — обновите список дел")
    properties = await _properties_for_link(db, response)
    processing = await asyncio.to_thread(mail_settings.processing_settings)
    return await link_response(
        db,
        response,
        case,
        "manual",
        properties,
        copy_file=processing.auto_copy_to_case,
    )


async def unlink_response(db: AsyncSession, response: RosreestrResponse) -> int:
    """Отвязывает ответ: удаляет только созданные им объекты.

    Строки properties других ответов и заведённые вручную остаются. Запись
    ответа сохраняется как история: в ней остаются письмо, тип, имя файла и
    сохранённый архив. Архив не удаляется, поэтому скачивание работает и
    после отвязки.
    """
    removed = await repository.delete_properties_by_response(db, response.id)
    response.case_id = None
    response.link_source = None
    await db.commit()
    return removed
