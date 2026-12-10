"""Данные для импорта наследственных дел: путь к базе Access и резервная копия.

Раздел настроек «Наследственные дела» хранит два источника дел:

* **путь к файлу базы Access** на компьютере портала (``settings.json``) —
  основной источник: база нотариальной программы обновляется независимо от
  портала, и импорт читает её актуальное состояние. Повторно загружать файл
  через браузер не нужно — достаточно указать путь один раз;
* **резервную копию файла** (``cases.mdb``, сведения в ``cases.json``) —
  запасной источник: используется, если файл по пути недоступен (отключилась
  сетевая папка, портал перенесли на другой компьютер, файл удалили).

Рядом (``settings.json``) хранится **папка по умолчанию** — каталог, который
окно выбора папки открывает первым: нотариус указывает его один раз кнопкой
«Выбрать папку» в разделе настроек, полный путь сохраняется целиком.

Оба файла лежат в ``config/inheritance_cases`` и исключены из git: в них данные
наследственных дел. Разбор содержимого — ``reader.py``: кнопка «Импорт» в
реестре наследственных дел переносит дела выбранного года в портал.
"""
import json
import logging
import os
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# Каталог принятых файлов (исключён из git: данные наследственных дел)
EXPORT_DIR = Path("config") / "inheritance_cases"
# Имя копии фиксировано: последующий разбор не зависит от имени файла нотариуса
EXPORT_FILE_NAME = "cases.mdb"
# Сведения о загрузке копии: исходное имя файла и дата (в самом mdb их нет)
META_FILE_NAME = "cases.json"
# Настройка источника: полный путь к файлу базы на компьютере портала
SETTINGS_FILE_NAME = "settings.json"
# Ключ настройки в settings.json: полный путь к папке по умолчанию
DEFAULT_DIRECTORY_KEY = "default_directory"

# Предел размера: база Access наследственных дел занимает единицы мегабайт
MAX_EXPORT_SIZE = 64 * 1024 * 1024
# Допустимое расширение: база Access 97–2003
EXPORT_SUFFIX = ".mdb"
# Сигнатура базы Access: после четырёх служебных байт идёт "Standard Jet DB"
ACCESS_SIGNATURE_OFFSET = 4
ACCESS_SIGNATURE = b"Standard Jet DB"

# Формат даты загрузки в строке статуса
META_DATE_FORMAT = "%d.%m.%Y %H:%M"


@dataclass(frozen=True)
class InheritanceExportStatus:
    """Состояние источников данных для импорта на странице настроек.

    ``uploaded`` и связанные поля описывают резервную копию: она нужна, когда
    файл по сохранённому пути недоступен. ``source_*`` описывают файл базы на
    компьютере портала — основной источник импорта.
    """

    # Сохранена ли резервная копия на компьютере портала
    uploaded: bool
    # Имя, под которым файл выбрал нотариус
    file_name: str | None = None
    # Размер копии для строки статуса («12,3 МБ»)
    size_text: str | None = None
    # Когда копия загружена («09.12.2026 14:05»)
    uploaded_at: str | None = None
    # Полный путь к файлу базы Access на компьютере портала
    source_path: str | None = None
    # Доступен ли файл по этому пути сейчас
    source_available: bool = False
    # Размер файла по пути («48,8 МБ»)
    source_size_text: str | None = None
    # Когда файл по пути изменён («09.12.2026 15:40»)
    source_modified_at: str | None = None
    # Сколько строк было в таблице Inheritance при последней проверке пути
    source_rows: int | None = None
    # Открыта ли база в Access (рядом лежит файл блокировки .ldb)
    source_in_use: bool = False
    # Почему файл по пути недоступен (для строки статуса)
    source_error: str | None = None
    # Отстала ли копия от файла по пути: True/False, None — сравнивать нечем
    copy_stale: bool | None = None
    # Полный путь к папке по умолчанию (её открывает окно выбора папки)
    default_directory: str | None = None


@dataclass(frozen=True)
class SourceFile:
    """Файл, из которого импорт читает дела: база по пути или резервная копия."""

    # Путь, который передаётся разборщику
    path: Path
    # Имя файла для строки статуса («Inheritance2024.mdb»)
    file_name: str
    # Размер файла («48,8 МБ»)
    size_text: str | None = None
    # Когда файл изменён («09.12.2026 15:40»)
    modified_at: str | None = None
    # True — файл прочитан по пути из настроек, False — резервная копия
    from_path: bool = False


def _export_path() -> Path:
    """Путь к резервной копии файла данных для импорта."""
    return EXPORT_DIR / EXPORT_FILE_NAME


def _meta_path() -> Path:
    """Путь к сведениям о загрузке (имя исходного файла и дата)."""
    return EXPORT_DIR / META_FILE_NAME


def _format_size(size: int) -> str:
    """Размер файла в мегабайтах, килобайтах или байтах — для строки статуса."""
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} МБ".replace(".", ",")
    if size >= 1024:
        return f"{size / 1024:.1f} КБ".replace(".", ",")
    return f"{size} Б"


def _format_date(value: object) -> str | None:
    """Дата загрузки в читаемом виде: из ISO-строки сведений или из файла."""
    if isinstance(value, str) and value.strip():
        try:
            moment = datetime.fromisoformat(value)
        except ValueError:
            return None
    elif isinstance(value, (int, float)):
        try:
            moment = datetime.fromtimestamp(value)
        except (OverflowError, OSError, ValueError):
            return None
    else:
        return None
    return moment.strftime(META_DATE_FORMAT)


def _read_meta() -> dict[str, object]:
    """Сведения о загрузке из файла рядом с копией; пустой словарь при ошибке."""
    try:
        raw = _meta_path().read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _looks_like_access(raw: bytes) -> bool:
    """Похож ли файл на базу Access 97–2003: сигнатура ``Standard Jet DB``."""
    start = ACCESS_SIGNATURE_OFFSET
    return raw[start : start + len(ACCESS_SIGNATURE)] == ACCESS_SIGNATURE


def _settings_path() -> Path:
    """Путь к настройке источника: полный путь к файлу базы Access."""
    return EXPORT_DIR / SETTINGS_FILE_NAME


def _read_settings() -> dict[str, object]:
    """Настройка источника из файла рядом с копией; пустой словарь при ошибке."""
    try:
        raw = _settings_path().read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_settings(data: dict[str, object]) -> None:
    """Записывает настройку источника атомарно: недописанный файл не заменит прежний."""
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    temp_path = EXPORT_DIR / f"{SETTINGS_FILE_NAME}.tmp"
    temp_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    os.replace(temp_path, _settings_path())


def get_source_path() -> str | None:
    """Сохранённый путь к файлу базы на компьютере портала; None — не задан."""
    value = _read_settings().get("source_path")
    text = value.strip() if isinstance(value, str) else ""
    return text or None


def get_default_directory() -> str | None:
    """Сохранённая папка по умолчанию; None — нотариус её не выбирал."""
    value = _read_settings().get(DEFAULT_DIRECTORY_KEY)
    text = value.strip() if isinstance(value, str) else ""
    return text or None


def remember_default_directory(directory: Path) -> str | None:
    """Сохраняет папку, выбранную в стандартном окне Windows.

    Путь пишется целиком (``str(path)``): раздел настроек показывает его
    в поле «Выбор папки», а окно выбора открывает эту папку первой.
    Возвращает текст ошибки или ``None``.
    """
    if not directory.is_dir():
        return f"Папка не найдена: {directory}"

    data = _read_settings()
    data[DEFAULT_DIRECTORY_KEY] = str(directory)
    try:
        _write_settings(data)
    except OSError:
        logger.exception("Не удалось сохранить папку по умолчанию")
        return "Не удалось сохранить настройку: проверьте права на папку портала"
    return None


def delete_default_directory() -> None:
    """Забывает папку по умолчанию; путь к базе и резервная копия остаются."""
    data = _read_settings()
    data.pop(DEFAULT_DIRECTORY_KEY, None)
    try:
        if data:
            _write_settings(data)
        else:
            _settings_path().unlink(missing_ok=True)
    except OSError:
        logger.warning(
            "Не удалось удалить папку по умолчанию: %s", _settings_path()
        )


def _source_state() -> tuple[Path | None, os.stat_result | None, str | None]:
    """Путь из настройки и его текущее состояние: путь, stat, причина недоступности.

    Ошибки доступа не бросаются: раздел настроек должен показать нотариусу
    строку статуса, а импорт — понятную причину вместо падения.
    """
    text = get_source_path()
    if not text:
        return None, None, None
    path = Path(text)
    try:
        stat = path.stat()
    except OSError:
        return path, None, f"Файл недоступен: {text}"
    if not path.is_file():
        return path, None, f"По пути указана папка, а не файл: {text}"
    return path, stat, None


def _source_is_open(path: Path) -> bool:
    """Открыта ли база в Access: рядом лежит файл блокировки ``.ldb``/``.laccdb``."""
    return path.with_suffix(".ldb").exists() or path.with_suffix(".laccdb").exists()


def _copy_is_stale(meta: dict[str, object], stat: os.stat_result) -> bool | None:
    """Отстала ли копия от файла по пути: True/False, None — сравнивать нечем.

    Сравниваются размер и время изменения файла на момент копирования. Их
    записывает копирование с диска; загрузка через браузер их не знает, поэтому
    для такой копии ответ — ``None`` (неизвестно, а не «устарела»).
    """
    size = meta.get("source_size")
    modified = meta.get("source_modified")
    if not isinstance(size, int) or isinstance(size, bool):
        return None
    if not isinstance(modified, (int, float)) or isinstance(modified, bool):
        return None
    # Допуск в секунду: время изменения на сетевом диске округляется
    return size != stat.st_size or abs(float(modified) - stat.st_mtime) > 1.0


def get_status() -> InheritanceExportStatus:
    """Состояние источников: резервная копия, путь к базе и их расхождение."""
    path = _export_path()
    copy_exists = path.is_file()
    meta = _read_meta()
    file_name = size_text = uploaded_at = None
    if copy_exists:
        try:
            copy_stat = path.stat()
        except OSError:
            logger.warning("Не удалось прочитать файл данных для импорта: %s", path)
            copy_exists = False
        else:
            file_name = str(meta.get("file_name") or EXPORT_FILE_NAME)
            size_text = _format_size(copy_stat.st_size)
            uploaded_at = _format_date(meta.get("uploaded_at")) or _format_date(
                copy_stat.st_mtime
            )

    source_path, source_stat, source_error = _source_state()
    settings = _read_settings()
    rows = settings.get("rows")
    directory = settings.get(DEFAULT_DIRECTORY_KEY)
    copy_stale = (
        _copy_is_stale(meta, source_stat)
        if source_stat is not None and copy_exists
        else None
    )

    return InheritanceExportStatus(
        uploaded=copy_exists,
        file_name=file_name,
        size_text=size_text,
        uploaded_at=uploaded_at,
        source_path=str(source_path) if source_path is not None else None,
        source_available=source_stat is not None,
        source_size_text=_format_size(source_stat.st_size) if source_stat else None,
        source_modified_at=_format_date(source_stat.st_mtime) if source_stat else None,
        source_rows=rows if isinstance(rows, int) and not isinstance(rows, bool) else None,
        source_in_use=_source_is_open(source_path) if source_path is not None else False,
        source_error=source_error,
        copy_stale=copy_stale,
        default_directory=(
            directory.strip()
            if isinstance(directory, str) and directory.strip()
            else None
        ),
    )


def _read_head(path: Path) -> bytes:
    """Первые байты файла: по ним видна сигнатура базы Access."""
    with path.open("rb") as file:
        return file.read(ACCESS_SIGNATURE_OFFSET + len(ACCESS_SIGNATURE))


def validate_source_path(raw_path: str) -> tuple[Path | None, str | None]:
    """Проверяет путь к файлу базы Access, ничего не сохраняя.

    Возвращает пару «путь, ошибка»: путь заполнен, только если проверка прошла.
    Проверяются полнота пути, расширение, размер и сигнатура Access — чтение
    таблицы дел делает маршрут настроек (``reader.probe_cases``).
    """
    # Кавычки появляются, если путь скопирован в проводнике («Копировать как путь»)
    text = (raw_path or "").strip().strip('"').strip()
    if not text:
        return None, (
            "Укажите полный путь к файлу базы Access (.mdb) на компьютере портала"
        )

    path = Path(text)
    if not path.is_absolute():
        return None, "Укажите полный путь к файлу, например C:\\Notary\\Inheritance2024.mdb"
    if path.suffix.lower() != EXPORT_SUFFIX:
        return None, "Выберите файл базы данных Access с расширением .mdb"

    try:
        stat = path.stat()
    except FileNotFoundError:
        return None, (
            f"Файл не найден: {text}. Путь проверяется на компьютере, "
            "где запущен портал"
        )
    except OSError:
        return None, (
            f"Не удалось получить доступ к файлу: {text}. Проверьте права и сеть"
        )
    if not path.is_file():
        return None, f"По пути указана папка, а не файл: {text}"
    if stat.st_size > MAX_EXPORT_SIZE:
        return None, "Файл больше 64 МБ: выберите базу с данными наследственных дел"
    if stat.st_size == 0:
        return None, "Файл пустой: выберите базу с данными наследственных дел"

    try:
        head = _read_head(path)
    except OSError:
        return None, (
            "Не удалось прочитать файл: закройте его в Access и проверьте права на папку"
        )
    if not _looks_like_access(head):
        return None, "Файл не похож на базу данных Access (.mdb)"
    return path, None


def remember_source_path(path: Path, *, rows: int | None = None) -> str | None:
    """Сохраняет проверенный путь к базе и сведения о проверке.

    ``rows`` — сколько строк было в таблице Inheritance: раздел настроек
    показывает это число как подтверждение, что путь ведёт к базе дел.
    """
    try:
        stat = path.stat()
    except OSError:
        return f"Файл не найден: {path}"

    data = _read_settings()
    data.update(
        {
            "source_path": str(path),
            "checked_at": datetime.now()
            .replace(microsecond=0)
            .isoformat(timespec="seconds"),
            "size": stat.st_size,
            "modified": stat.st_mtime,
        }
    )
    if rows is not None:
        data["rows"] = rows
    try:
        _write_settings(data)
    except OSError:
        logger.exception("Не удалось сохранить путь к файлу базы Access")
        return "Не удалось сохранить настройку: проверьте права на папку портала"
    return None


def delete_source_path() -> None:
    """Забывает путь к файлу базы; резервная копия остаётся на месте."""
    data = _read_settings()
    for key in ("source_path", "checked_at", "size", "modified", "rows"):
        data.pop(key, None)
    try:
        if data:
            _write_settings(data)
        else:
            _settings_path().unlink(missing_ok=True)
    except OSError:
        logger.warning("Не удалось удалить настройку источника: %s", _settings_path())


def resolve_source() -> SourceFile | None:
    """Файл для импорта: база по сохранённому пути или резервная копия.

    Путь важнее копии: база нотариальной программы обновляется независимо от
    портала, поэтому импорт читает её актуальное состояние. Копия нужна, когда
    путь не задан или файл по нему недоступен (сетевая папка, другой компьютер).
    """
    path, stat, _ = _source_state()
    if path is not None and stat is not None:
        return SourceFile(
            path=path,
            file_name=path.name,
            size_text=_format_size(stat.st_size),
            modified_at=_format_date(stat.st_mtime),
            from_path=True,
        )

    copy_path = _export_path()
    if not copy_path.is_file():
        return None
    try:
        copy_stat = copy_path.stat()
    except OSError:
        logger.warning("Не удалось прочитать резервную копию: %s", copy_path)
        return None

    meta = _read_meta()
    return SourceFile(
        path=copy_path,
        file_name=str(meta.get("file_name") or EXPORT_FILE_NAME),
        size_text=_format_size(copy_stat.st_size),
        modified_at=_format_date(meta.get("uploaded_at"))
        or _format_date(copy_stat.st_mtime),
        from_path=False,
    )


def copy_from_source() -> str | None:
    """Обновляет резервную копию из файла по сохранённому пути.

    Копия пишется во временный файл и подменяет прежнюю атомарно — так же, как
    при загрузке через браузер. Возвращает текст ошибки или ``None``.
    """
    path, stat, error = _source_state()
    if path is None or stat is None:
        return error or "Путь к файлу базы не задан: укажите его в настройках"
    if stat.st_size > MAX_EXPORT_SIZE:
        return "Файл больше 64 МБ: скопируйте его вручную и загрузите через браузер"
    if stat.st_size == 0:
        return "Файл пустой: выберите базу с данными наследственных дел"

    try:
        if not _looks_like_access(_read_head(path)):
            return "Файл не похож на базу данных Access (.mdb)"
    except OSError:
        return "Не удалось прочитать файл: закройте его в Access и проверьте права"

    try:
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        # Копию пишем во временный файл: недописанный файл не заменит прежний
        temp_path = EXPORT_DIR / f"{EXPORT_FILE_NAME}.tmp"
        shutil.copyfile(path, temp_path)
        os.replace(temp_path, _export_path())
        _meta_path().write_text(
            json.dumps(
                {
                    "file_name": path.name,
                    "uploaded_at": datetime.now()
                    .replace(microsecond=0)
                    .isoformat(timespec="seconds"),
                    "source_path": str(path),
                    "source_size": stat.st_size,
                    "source_modified": stat.st_mtime,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except OSError:
        logger.exception("Не удалось скопировать файл базы Access: %s", path)
        return "Не удалось скопировать файл: проверьте права на папку портала"
    return None


def save_export(raw: bytes, file_name: str) -> str | None:
    """Сохраняет резервную копию файла данных для импорта, заменяя прежнюю.

    Путь к файлу базы в настройках не меняется: копия лишь страховка на случай,
    когда файл по пути недоступен. Возвращает текст ошибки или ``None``.
    """
    if not raw:
        return "Файл не выбран"

    name = Path(file_name or "").name.strip()
    if Path(name).suffix.lower() != EXPORT_SUFFIX:
        return "Выберите файл базы данных Access с расширением .mdb"
    if len(raw) > MAX_EXPORT_SIZE:
        return "Файл больше 64 МБ: выберите базу с данными наследственных дел"
    if not _looks_like_access(raw):
        return "Файл не похож на базу данных Access (.mdb)"

    try:
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        # Копию пишем во временный файл: недописанный файл не заменит прежний
        temp_path = EXPORT_DIR / f"{EXPORT_FILE_NAME}.tmp"
        temp_path.write_bytes(raw)
        os.replace(temp_path, _export_path())
        _meta_path().write_text(
            json.dumps(
                {
                    "file_name": name,
                    "uploaded_at": datetime.now()
                    .replace(microsecond=0)
                    .isoformat(timespec="seconds"),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except OSError:
        logger.exception("Не удалось сохранить резервную копию файла для импорта")
        return "Не удалось сохранить файл: проверьте права на папку портала"
    return None


def delete_export() -> None:
    """Удаляет резервную копию и сведения о загрузке; путь к базе остаётся."""
    for path in (_export_path(), _meta_path()):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.warning("Не удалось удалить резервную копию файла: %s", path)
