"""Вкладка «Росреестр» карточки наследственного дела: выборки и действия.

Вкладка состоит из трёх секций: справка о правах отдельного лица (базовый
документ дела), объекты недвижимости с документами по каждому объекту и
прочие документы дела. Сервис собирает выборки по существующим связям
(``case_id``, ``property_id``, ``doc_type``) и выполняет действия вкладки.

Логика привязки не дублируется: ручное прикрепление справки и открепление
идут через ``rosreestr_link_service`` (``link_manual`` / ``unlink_response``),
удаление объекта — через репозиторий (прикреплённые к объекту документы
удаляются каскадом внешнего ключа). Архивы удалённых каскадом ответов
сервис стирает с диска после коммита — как ``delete_response``.
"""
from __future__ import annotations

import asyncio

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.rosreestr_rules import DOC_TYPE_PERSON_RIGHTS
from app.core.errors import (
    CaseNotFound,
    CaseValidationError,
    RosreestrLinkError,
    RosreestrNotFound,
)
from app.models.rosreestr import Property, RosreestrResponse
from app.repositories import case_repository
from app.repositories import rosreestr_repository as repository
from app.services import rosreestr_files, rosreestr_link_service


def _clean(value: str | None) -> str | None:
    """Значение поля без лишних пробелов; пустая строка — None."""
    cleaned = (value or "").strip()
    return cleaned or None


# ------------------------------------------------------------- Выборки ---


async def get_person_rights_for_case(
    db: AsyncSession, case_id: int
) -> RosreestrResponse | None:
    """Справка о правах отдельного лица, привязанная к делу (или None)."""
    return await repository.get_for_case_by_doc_type(
        db, case_id, DOC_TYPE_PERSON_RIGHTS
    )


async def get_property_documents(
    db: AsyncSession, property_id: int
) -> list[RosreestrResponse]:
    """Документы, прикреплённые к объекту недвижимости: свежие сверху."""
    return await repository.list_by_property(db, property_id)


async def get_other_documents_for_case(
    db: AsyncSession, case_id: int
) -> list[RosreestrResponse]:
    """Прочие документы дела: без объекта и не справка о правах."""
    return await repository.list_other_for_case(
        db, case_id, DOC_TYPE_PERSON_RIGHTS
    )


async def list_property_documents(
    db: AsyncSession, properties: list[Property]
) -> dict[int, list[RosreestrResponse]]:
    """Документы по каждому объекту дела: id объекта → список документов."""
    return {
        item.id: await get_property_documents(db, item.id)
        for item in properties
    }


async def list_unlinked_person_rights(
    db: AsyncSession,
) -> list[RosreestrResponse]:
    """Непривязанные к делу справки о правах — для ручного прикрепления."""
    return await repository.list_unlinked_by_doc_type(
        db, DOC_TYPE_PERSON_RIGHTS
    )


async def list_attachable_documents(
    db: AsyncSession, case_id: int
) -> list[RosreestrResponse]:
    """Ответы без объекта (кроме справки), которые можно прикрепить к объекту."""
    return await repository.list_attachable(
        db, case_id, DOC_TYPE_PERSON_RIGHTS
    )


# ------------------------------------------------------------- Действия ---


async def attach_person_rights(
    db: AsyncSession, response: RosreestrResponse, case_id: int
) -> None:
    """Ручное прикрепление справки к делу — существующий ``link_manual``.

    Объекты из справки переносятся в дело той же логикой, что и при ручной
    привязке ответа в разделе «Ответы из Росреестра».
    """
    if response.doc_type != DOC_TYPE_PERSON_RIGHTS:
        raise RosreestrLinkError(
            "Выбранный ответ не является справкой о правах отдельного лица"
        )
    await rosreestr_link_service.link_manual(db, response, case_id)


async def attach_document_to_property(
    db: AsyncSession,
    response: RosreestrResponse,
    case_id: int,
    property_id: int,
) -> None:
    """Прикрепляет документ к объекту дела.

    Объект ищется по id и делу: подменив адрес, нельзя прикрепить документ
    к объекту чужого дела. Если ответ ещё не в деле, он сначала связывается
    с делом существующим ``link_manual`` (ответ получает ``case_id`` и свои
    объекты), затем отмечается объект документа.
    """
    if await repository.get_property(db, case_id, property_id) is None:
        raise RosreestrLinkError("Объект не найден — обновите вкладку")
    if response.case_id is None:
        await rosreestr_link_service.link_manual(db, response, case_id)
    elif response.case_id != case_id:
        raise RosreestrLinkError("Ответ привязан к другому делу")
    response.property_id = property_id
    await db.commit()


async def add_property_manual(
    db: AsyncSession,
    case_id: int,
    *,
    cadastral_number: str | None,
    object_type: str | None,
    address: str | None,
    share: str | None,
) -> Property:
    """Добавляет объект в дело вручную (``source = 'manual'``).

    Нужен хотя бы кадастровый номер или адрес: пустая строка объекта не
    относится ни к чему. Объект не связан с ответом Росреестра —
    ``source_response_id`` пуст, поэтому отвязка справки его не тронет.
    """
    if await case_repository.get_case(db, case_id) is None:
        raise CaseNotFound()
    number = _clean(cadastral_number)
    addr = _clean(address)
    if not number and not addr:
        raise CaseValidationError("Укажите кадастровый номер или адрес объекта")
    item = await repository.add_property(
        db,
        {
            "case_id": case_id,
            "cadastral_number": number,
            "object_type": _clean(object_type),
            "address": addr,
            "share": _clean(share),
            "source": "manual",
            "source_response_id": None,
        },
    )
    await db.commit()
    return item


async def delete_property_with_documents(
    db: AsyncSession, case_id: int, property_id: int
) -> int:
    """Удаляет объект дела; прикреплённые к нему документы уходят каскадом.

    Возвращает число удалённых документов. Строка объекта ищется по id и
    делу: чужой объект не удаляется, повторная отправка формы — тот же
    результат без ошибки. Архивы удалённых каскадом ответов стираются после
    коммита: если запись уже удалена, осиротевший файл безопаснее оставить.
    """
    if await repository.get_property(db, case_id, property_id) is None:
        return 0
    documents = await repository.list_by_property(db, property_id)
    stored = [doc.stored_path for doc in documents if doc.stored_path]
    await repository.delete_property(db, case_id, property_id)
    await db.commit()
    for path in stored:
        await asyncio.to_thread(rosreestr_files.remove_file, path)
    return len(documents)


async def unlink_person_rights(db: AsyncSession, case_id: int) -> int:
    """Открепляет справку о правах от дела.

    Использует существующий ``rosreestr_link_service.unlink_response``: он
    удаляет объекты, созданные справкой (``source_response_id``), и снимает
    с ответа ``case_id`` и ``link_source``. Документы, прикреплённые к этим
    объектам, удаляются каскадом внешнего ключа; их архивы стираются после
    коммита. Возвращает число удалённых объектов.
    """
    response = await get_person_rights_for_case(db, case_id)
    if response is None:
        raise RosreestrNotFound(
            "Справка о правах отдельного лица к делу не привязана"
        )
    documents = await repository.list_attached_to_response_properties(
        db, response.id
    )
    stored = [
        doc.stored_path
        for doc in documents
        if doc.stored_path and doc.id != response.id
    ]
    removed = await rosreestr_link_service.unlink_response(db, response)
    for path in stored:
        await asyncio.to_thread(rosreestr_files.remove_file, path)
    return removed
