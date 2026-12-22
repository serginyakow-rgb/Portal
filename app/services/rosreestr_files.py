"""Файловое хранилище ZIP-архивов ответов Росреестра.

Архивы лежат в каталоге STORAGE_DIR (config/rosreestr) и исключены из git:
в них персональные данные. Имя файла на диске — случайный UUID с исходным
расширением: одинаковые имена вложений из разных писем не перетирают друг
друга, а исходное имя остаётся в базе.

Имя, которое видит сотрудник, одно на все три места: скачивание из браузера,
поле «Имя файла» в карточке ответа и копия в папке наследственного дела.
Его строит ``download_name`` по XML архива — ``<тип>_<дата>_<объект>_
<улица>, <дом>-<квартира>.zip``. Если короткое имя построить не удалось,
остаётся имя, сохранённое при импорте, без служебной фразы об ориентире.

Запись и удаление блокирующие; сервис вызывает их через asyncio.to_thread.
Удаление проверяет, что путь находится внутри STORAGE_DIR: значение из базы
не должно позволить стереть чужой файл. Запись из базы указывает на другую
папку (базу перенесли или портал поставлен в другой каталог) — файл с тем же
именем ищется внутри STORAGE_DIR (``resolve_path``): имена на диске —
случайные UUID, поэтому совпадение имени и есть тот же архив.
"""
from __future__ import annotations

import asyncio
import filecmp
import logging
import os
import shutil
import zipfile
from datetime import datetime
from pathlib import Path, PureWindowsPath
from uuid import uuid4

from app.adapters import mail_receiver
from app.adapters.rosreestr_rules import strip_address_prefix
from app.core.case_folder import clean_name
from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Каталог архивов: подменяется в тестах, как EXPORT_DIR у экспорта из Access
STORAGE_DIR = get_settings().STORAGE_DIR

# Допустимые расширения вложений: ZIP — обычный конверт, XML — «голый» документ
ALLOWED_SUFFIXES = (".zip", ".xml")


def _root() -> Path:
    """Каталог хранения в виде абсолютного пути."""
    return STORAGE_DIR.resolve()


def ensure_storage_dir() -> Path:
    """Создаёт каталог хранения при первом импорте и возвращает его."""
    target = _root()
    target.mkdir(parents=True, exist_ok=True)
    return target


def save_archive(data: bytes, file_name: str) -> Path:
    """Сохраняет архив под случайным именем и возвращает полный путь.

    ``OSError`` — каталог недоступен для записи; сервис сохранит ответ без
    файла и покажет причину в карточке.
    """
    suffix = Path(file_name or "").suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        suffix = ".bin"
    target = ensure_storage_dir() / f"{uuid4().hex}{suffix}"
    target.write_bytes(data)
    return target


def resolve_path(stored_path: str | None) -> Path | None:
    """Существующий файл внутри STORAGE_DIR или None.

    Проверка вложенности обязательна: путь приходит из базы, и без неё
    подменённое значение увело бы скачивание за пределы каталога.

    Путь из базы бывает из другой папки (портал поставлен на компьютер, где
    база велась в папке репозитория, или базу перенесли): тогда записанный
    абсолютный путь на диск не указывает, и файл ищется по имени внутри
    STORAGE_DIR. Имена архивов на диске — случайные UUID, поэтому совпадение
    имени означает тот же файл; поиск идёт в каталоге хранения, так что
    подменённое значение по-прежнему не выводит за его пределы.
    """
    text = (stored_path or "").strip()
    if not text:
        return None
    candidate = Path(text)
    name = candidate.name
    if name in ("", ".", ".."):
        return None
    try:
        resolved = candidate.resolve()
        if resolved.is_relative_to(_root()):
            return resolved if resolved.is_file() else None
        local = _root() / name
        if not local.is_file():
            return None
        resolved = local.resolve()
        return resolved if resolved.is_relative_to(_root()) else None
    except (OSError, ValueError):
        return None


def zip_members(path: Path | None) -> list[str]:
    """Имена файлов внутри ZIP-архива в порядке архива (каталоги пропущены).

    Читается только центральный каталог, без распаковки, поэтому список
    можно строить при отрисовке карточки ответа. ``None``, битый архив или
    сбой чтения — пустой список: карточка покажет подсказку вместо списка.
    Подписи ``.sig`` не отфильтровываются: это тоже файлы архива.
    """
    if path is None:
        return []
    try:
        with zipfile.ZipFile(path) as archive:
            return [
                info.filename for info in archive.infolist() if not info.is_dir()
            ]
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError):
        return []


async def download_name(
    stored_path: str | None, fallback: str, received_at: datetime | None = None
) -> str:
    """Имя, под которым архив видят и получают: короткое по XML, иначе сохранённое.

    Одно имя для трёх мест — скачивания из браузера (``Content-Disposition``),
    поля «Имя файла» в карточке ответа и копии в папке наследственного дела:
    ``<тип>_<дата>_<объект>_<улица>, <дом>-<квартира>.zip``, а для архива без
    XML — ``Документ_<дата> <имя PDF>.zip``. Строится в момент обращения,
    поэтому уже сохранённые ответы получают его без переименования в базе
    и без миграций.

    ``received_at`` — дата получения из записи: она же заполняла имя при
    импорте, если в XML нет даты выдачи. ``fallback`` возвращается, если файл
    потерян, больше ``MAX_ATTACHMENT_BYTES`` или имя не строится: справка
    о правах отдельного лица, тип не определён, в адресе нет улицы (садовые
    товарищества, адрес по ориентиру), в архиве нет XML и нет PDF с датой.
    Сохранённое имя перед возвратом чистится от служебной фразы об ориентире
    (``strip_address_prefix``) — в том числе у ответов, импортированных
    прежней версией.
    """
    fallback = strip_address_prefix(fallback)
    path = resolve_path(stored_path)
    if path is None:
        return fallback
    try:
        size = path.stat().st_size
    except OSError:
        return fallback
    if size <= 0 or size > mail_receiver.MAX_ATTACHMENT_BYTES:
        return fallback
    try:
        data = await asyncio.to_thread(path.read_bytes)
    except OSError:
        return fallback
    short = await asyncio.to_thread(
        mail_receiver.short_download_name, data, received_at
    )
    return short or fallback


def remove_file(stored_path: str | None) -> bool:
    """Удаляет файл ответа; возвращает True, если файл был удалён.

    Отсутствие файла ошибкой не считается: его могли убрать вручную.
    """
    target = resolve_path(stored_path)
    if target is None:
        return False
    try:
        target.unlink()
    except OSError as exc:
        logger.warning("Не удалось удалить файл ответа %s: %s", target, exc)
        return False
    return True


def _copy_name(file_name: str | None, source: Path) -> str:
    """Имя файла в папке дела без каталогов и запрещённых Windows символов.

    Имя приходит из письма, поэтому путь из него не собирается: берётся только
    последний элемент, а недопустимые символы заменяются, как у папки дела.
    """
    raw = PureWindowsPath(file_name or source.name).name
    return clean_name(raw) or source.name


def _same_content(source: Path, target: Path) -> bool:
    """Одинаковые ли файлы: размер и побайтовое сравнение."""
    try:
        if source.stat().st_size != target.stat().st_size:
            return False
        return filecmp.cmp(source, target, shallow=False)
    except OSError:
        return False


def _target_for_copy(directory: Path, name: str, source: Path) -> Path:
    """Куда копировать файл: тот же по содержимому или первое свободное имя.

    Проверяются не только основное имя, но и варианты «файл (2).zip»,
    «файл (3).zip»: повторная привязка ответа не должна создавать ещё одну
    копию, если такой же файл уже лежит под соседним именем.
    """
    stem = Path(name).stem
    suffix = Path(name).suffix
    candidates = [directory / name]
    candidates.extend(
        directory / f"{stem} ({index}){suffix}" for index in range(2, 1000)
    )
    for candidate in candidates:
        if not candidate.exists():
            return candidate
        if _same_content(source, candidate):
            return candidate
    raise OSError(f"в папке уже слишком много файлов с именем «{name}»")


def copy_to_case_folder(
    stored_path: str | None, case_folder: str | None, file_name: str | None
) -> Path:
    """Копирует архив ответа в папку наследственного дела.

    ``OSError`` с понятным текстом — файл ответа потерян, папка не задана или
    недоступна для записи. Повторная привязка того же ответа не создаёт копию:
    совпадающий по содержимому файл остаётся один. Если имя занято другим
    документом, копия получает суффикс « (2)».

    Файл сначала пишется во временное имя и затем переименовывается: обрыв
    копирования не оставит в папке дела недописанный ZIP/XML.
    """
    source = resolve_path(stored_path)
    if source is None:
        raise OSError("сохранённый файл ответа не найден")

    text = (case_folder or "").strip()
    if not text:
        raise OSError(
            "папка наследственного дела не задана — создайте её на вкладке «Запросы»"
        )
    try:
        directory = Path(text).resolve()
    except (OSError, ValueError) as exc:
        raise OSError(f"не удалось открыть папку наследственного дела: {exc}") from None
    if not directory.is_dir():
        raise OSError(f"папка наследственного дела не найдена: {directory}")

    name = _copy_name(file_name, source)
    target = _target_for_copy(directory, name, source)
    if target.resolve() == source:
        return target

    temp = directory / f".{target.name}.{uuid4().hex}.tmp"
    try:
        shutil.copyfile(source, temp)
        os.replace(temp, target)
    except OSError as exc:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise OSError(
            f"не удалось скопировать файл в папку дела {directory}: "
            f"{exc.strerror or exc}"
        ) from None
    return target
