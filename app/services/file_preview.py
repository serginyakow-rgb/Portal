"""Просмотр документа в браузере: универсальная выдача PDF из сохранённого файла.

Любой раздел, у которого файл документа лежит на диске, строит ссылку
:func:`preview_url` и кладёт её в контекст шаблона; кнопка открывает
``GET /files/archive-pdf?token=…`` в новой вкладке (маршрут —
``app/web/files_routes.py``). Ссылка подписана ``SECRET_KEY`` и живёт
ограниченное время: путь к файлу нельзя подменить в адресе, а сам маршрут
не знает, из какого раздела пришёл файл. Путь передаёт раздел — обычно уже
проверенный его собственным ``resolve_path`` (файл внутри каталога хранения).
"""
import base64
import hashlib
import hmac
import time
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from app.core.config import get_settings

# Адрес просмотра: его строит preview_url, его же слушает files_routes
PREVIEW_ROUTE = "/files/archive-pdf"

# Сколько живёт ссылка на просмотр: её открывают с уже загруженной карточки
PREVIEW_TTL_SECONDS = 60 * 60

# Предел для PDF, который отдаём в браузер (архив Росреестра заметно меньше)
MAX_PDF_BYTES = 32 * 1024 * 1024

# Служебное уведомление Росреестра: если в архиве есть обычный документ,
# показываем его, а уведомление — только когда другого PDF нет
NOTICE_PREFIX = "Уведомление о получении ответа"


def _secret() -> bytes:
    """Ключ подписи ссылок — тот же, что у JWT портала."""
    return get_settings().SECRET_KEY.encode("utf-8")


def _signature(payload: str) -> str:
    """HMAC-SHA256 подписи в hex: сравнение без утечки по времени."""
    return hmac.new(_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def _encode(payload: str) -> str:
    """base64url без padding: в токене не бывает точки — она разделитель."""
    return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")


def _decode(value: str) -> str | None:
    """Обратное к :func:`_encode`; None — строка не base64url."""
    padding = "=" * (-len(value) % 4)
    try:
        return base64.urlsafe_b64decode(value + padding).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None


def sign_path(path: Path, ttl_seconds: int = PREVIEW_TTL_SECONDS) -> str:
    """Подписанная ссылка-токен: срок годности и путь к файлу внутри.

    ``ttl_seconds`` отрицательный — токен уже просрочен (так проверяют срок
    в тестах, не подменяя системные часы).
    """
    payload = f"{int(time.time()) + ttl_seconds}.{path}"
    return f"{_encode(payload)}.{_signature(payload)}"


def verify_token(token: str) -> Path | None:
    """Файл из токена или None: подпись не сходится, срок истёк, файла нет."""
    encoded, _, signature = (token or "").partition(".")
    payload = _decode(encoded) if signature else None
    if payload is None:
        return None
    if not hmac.compare_digest(_signature(payload), signature):
        return None
    expires, _, text = payload.partition(".")
    try:
        if int(expires) < time.time():
            return None
    except ValueError:
        return None
    path = Path(text)
    return path.resolve() if path.is_file() else None


def _pdf_name(member: str) -> str:
    """Имя PDF без каталога и расширения — как в списке документов архива."""
    name = PurePosixPath((member or "").replace("\\", "/")).name
    return name[:-4] if name.lower().endswith(".pdf") else name


def _pdf_infos(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """PDF-записи архива: обычный документ раньше служебного уведомления."""
    infos = [
        info
        for info in archive.infolist()
        if not info.is_dir() and info.filename.lower().endswith(".pdf")
    ]
    infos.sort(
        key=lambda info: (
            _pdf_name(info.filename).startswith(NOTICE_PREFIX),
            info.filename,
        )
    )
    return infos


def pdf_names(path: Path | None) -> list[str]:
    """Имена PDF, которые есть в файле: у ZIP — записи архива, у PDF — он сам.

    Читается только оглавление ZIP, поэтому проверку можно делать при
    отрисовке карточки: решать, показывать ли кнопку просмотра.
    """
    if path is None:
        return []
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return [path.name]
    if suffix != ".zip":
        return []
    try:
        with zipfile.ZipFile(path) as archive:
            return [_pdf_name(info.filename) for info in _pdf_infos(archive)]
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError):
        return []


def pdf_from_file(path: Path | None) -> tuple[str, bytes] | None:
    """Имя и содержимое PDF: файл целиком или первая подходящая запись ZIP.

    None — файла нет, он не PDF/ZIP, архив битый, PDF в нём нет или он больше
    ``MAX_PDF_BYTES``: маршрут ответит 404, а карточка просто не покажет кнопку.
    """
    if path is None:
        return None
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            if path.stat().st_size > MAX_PDF_BYTES:
                return None
            return _pdf_name(path.name), path.read_bytes()
        if suffix != ".zip":
            return None
        with zipfile.ZipFile(path) as archive:
            infos = _pdf_infos(archive)
            if not infos:
                return None
            info = infos[0]
            if info.file_size > MAX_PDF_BYTES:
                return None
            return _pdf_name(info.filename), archive.read(info)
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError):
        return None


def preview_url(path: Path | None) -> str | None:
    """Адрес просмотра PDF в новой вкладке или None, если показывать нечего."""
    if not pdf_names(path):
        return None
    return f"{PREVIEW_ROUTE}?token={sign_path(path)}"


def content_disposition(name: str) -> str:
    """Открыть PDF во вкладке: имя в UTF-8 плюс запасное ASCII для старых браузеров."""
    file_name = f"{name or 'Документ'}.pdf"
    return f"inline; filename=\"document.pdf\"; filename*=UTF-8''{quote(file_name)}"
