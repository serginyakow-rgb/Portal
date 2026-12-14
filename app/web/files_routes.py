"""Выдача файлов документов: общий маршрут просмотра PDF из архива.

Маршрут не привязан к разделу: раздел строит ссылку
``app.services.file_preview.preview_url`` и открывает её в новой вкладке.
Отдаётся только PDF: браузер показывает его встроенно
(``Content-Disposition: inline``), а не сохраняет в загрузки.
"""
import asyncio

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import Response

from app.modules.auth.dependencies import CurrentUser
from app.services import file_preview

router = APIRouter(tags=["files-web"])


@router.get("/files/archive-pdf")
async def archive_pdf(user: CurrentUser, token: str = Query("")) -> Response:
    """PDF из сохранённого файла по подписанной ссылке.

    404 — ссылка подделана или истекла, файл удалён или в архиве нет PDF:
    вкладка показывает короткое сообщение вместо пустой страницы.
    """
    path = file_preview.verify_token(token)
    if path is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Ссылка устарела или файл не найден"
        )
    found = await asyncio.to_thread(file_preview.pdf_from_file, path)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "В файле нет PDF-документа")
    name, data = found
    return Response(
        content=data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": file_preview.content_disposition(name),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
