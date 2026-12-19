"""Просмотр документа в браузере: универсальная выдача PDF из сохранённого файла.

Любой раздел, у которого файл документа лежит на диске, строит ссылку
:func:`preview_url` и кладёт её в контекст шаблона; кнопка открывает
``GET /files/archive-pdf?token=…`` в новой вкладке (маршрут —
``app/web/files_routes.py``). Ссылка подписана ``SECRET_KEY`` и живёт
ограниченное время: путь к файлу нельзя подменить в адресе, а сам маршрут
не знает, из какого раздела пришёл файл. Путь передаёт раздел — обычно уже
проверенный его собственным ``resolve_path`` (файл внутри каталога хранения).

Если в архиве несколько PDF, раздел берёт :func:`pdf_links` — пары
«подпись, ссылка» на каждый файл: запись архива тоже входит в подписанные
данные, поэтому окно выбора файла открывает именно выбранный документ.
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


def sign_path(
    path: Path, ttl_seconds: int = PREVIEW_TTL_SECONDS, member: str = ""
) -> str:
    """Подписанная ссылка-токен: срок годности и путь к файлу внутри.

    ``member`` — запись ZIP-архива, которую нужно показать (пусто — первая
    подходящая); она входит в подписанные данные, поэтому подменить её в
    адресе нельзя. ``ttl_seconds`` отрицательный — токен уже просрочен (так
    проверяют срок в тестах, не подменяя системные часы).
    """
    payload = f"{int(time.time()) + ttl_seconds}.{path}"
    if member:
        # Имя записи — после перевода строки: в пути его не бывает, а сам
        # путь может содержать любые знаки, кроме разделителей payload
        payload = f"{payload}\n{member}"
    return f"{_encode(payload)}.{_signature(payload)}"


def verify_target(token: str) -> tuple[Path, str] | None:
    """Файл и запись архива из токена: (path, member); member пуст — первая.

    None — подпись не сходится, срок истёк или файла нет. Старая ссылка без
    записи возвращает пустой member: показывается первый подходящий PDF.
    """
    encoded, _, signature = (token or "").partition(".")
    payload = _decode(encoded) if signature else None
    if payload is None:
        return None
    if not hmac.compare_digest(_signature(payload), signature):
        return None
    expires, _, rest = payload.partition(".")
    try:
        if int(expires) < time.time():
            return None
    except ValueError:
        return None
    text, _, member = rest.partition("\n")
    path = Path(text)
    resolved = path.resolve() if path.is_file() else None
    if resolved is None:
        return None
    return resolved, member


def verify_token(token: str) -> Path | None:
    """Файл из токена или None: подпись не сходится, срок истёк, файла нет."""
    target = verify_target(token)
    return target[0] if target is not None else None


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


def pdf_entries(path: Path | None) -> list[tuple[str, str]]:
    """PDF файла: (подпись, запись архива) — по паре на каждый документ.

    У ZIP — записи архива в порядке ``_pdf_infos``: обычный документ раньше
    служебного уведомления; запись — имя в архиве как есть, её подписывает
    ссылка. У отдельного PDF — одна пара: имя без расширения и пустая запись
    (файл отдаётся целиком). Пусто — PDF нет, архив битый или файла нет.
    """
    if path is None:
        return []
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return [(_pdf_name(path.name), "")]
    if suffix != ".zip":
        return []
    try:
        with zipfile.ZipFile(path) as archive:
            return [
                (_pdf_name(info.filename), info.filename)
                for info in _pdf_infos(archive)
            ]
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError):
        return []


def pdf_from_file(
    path: Path | None, member: str | None = None
) -> tuple[str, bytes] | None:
    """Имя и содержимое PDF: файл целиком или запись ZIP.

    ``member`` — запись архива из подписанной ссылки; None — первая подходящая
    (обычный документ раньше служебного уведомления). None в ответе — файла
    нет, он не PDF/ZIP, архив битый, PDF в нём нет, запись не найдена или PDF
    больше ``MAX_PDF_BYTES``: маршрут ответит 404, а карточка просто не покажет
    кнопку.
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
            if member:
                infos = [info for info in infos if info.filename == member]
            if not infos:
                return None
            info = infos[0]
            if info.file_size > MAX_PDF_BYTES:
                return None
            return _pdf_name(info.filename), archive.read(info)
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError):
        return None


def _url(path: Path, member: str) -> str:
    """Адрес просмотра: общий маршрут и токен с путём и записью архива."""
    return f"{PREVIEW_ROUTE}?token={sign_path(path, member=member)}"


def preview_url(path: Path | None, member: str = "") -> str | None:
    """Адрес просмотра PDF в новой вкладке или None, если показывать нечего."""
    if path is None or not pdf_names(path):
        return None
    return _url(path, member)


def pdf_links(path: Path | None) -> list[tuple[str, str]]:
    """Подпись и адрес просмотра каждого PDF — для окна выбора файла архива.

    Оглавление архива читается один раз (``pdf_entries``), ссылка каждой
    записи подписана отдельно: у ZIP — своя запись архива, у отдельного PDF —
    файл целиком. Пустой список — показывать нечего.
    """
    if path is None:
        return []
    return [(label, _url(path, member)) for label, member in pdf_entries(path)]


def content_disposition(name: str) -> str:
    """Открыть PDF во вкладке: имя в UTF-8 плюс запасное ASCII для старых браузеров."""
    file_name = f"{name or 'Документ'}.pdf"
    return f"inline; filename=\"document.pdf\"; filename*=UTF-8''{quote(file_name)}"
