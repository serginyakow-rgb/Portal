"""Папка наследственного дела на диске компьютера портала.

На вкладке «Запросы» карточки дела появилась кнопка «Создать»: она заводит
папку дела в каталоге, выбранном в настройках («Наследственные дела» →
«Выбор папки»), и записывает полный путь в ``notary_probate.cases.case_folder``.
Когда путь записан, кнопка меняется на «Открыть» и показывает папку
в проводнике компьютера портала.

Имя папки строится по номеру дела и ФИО наследодателя: «НД 2026-171 Дегтярев
В.О.». Год — число после «/», порядковый номер — число между «-» и «/»
(номера реестра имеют вид ``41443203-1/2026``), ФИО — фамилия и инициалы
имени и отчества. Запрещённые Windows символы в имени заменяются, чтобы
папку можно было создать в любой папке.

Проводник и диск — серверные: браузер не может ни создать папку на машине
портала, ни открыть чужой проводник. Поэтому обе операции выполняет серверная
часть — тем же способом, что «Открыть папку» в резервном копировании
(``os.startfile``).
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

# Обязательное начало имени папки: «НД 2026-171 Фамилия И.О.»
FOLDER_PREFIX = "НД "
# Символы, запрещённые в именах файлов и папок Windows
FORBIDDEN_CHARS = '<>:"/\\|?*'
# Замена запрещённого символа: дефис не ломает чтение фамилии
FORBIDDEN_REPLACEMENT = "-"
# Предел длины полного пути: колонка case_folder — varchar(500)
MAX_FOLDER_PATH = 500


class FolderError(Exception):
    """Папку не удалось построить, создать или открыть.

    Текст исключения показывается нотариусу строкой предупреждения в карточке
    дела: он объясняет причину (нет настройки, нет прав, папку убрали).
    """


def _first_number(text: str) -> str:
    """Первое число в строке; пустая строка — числа нет."""
    match = re.search(r"\d+", text or "")
    return match.group() if match else ""


def split_case_number(case_number: str) -> tuple[str, str]:
    """Год и порядковый номер дела: «41443203-171/2026» → («2026», «171»).

    Год — число после «/» (он же год открытия дела), порядковый номер — первое
    число между «-» и «/»: у номера ``12345678-20-Иванова А.С./1994`` это 20.
    Если дефиса в номере нет, порядковым номером считается часть до «/»:
    так работает и номер «43/2026», введённый вручную. Не разобранный номер
    даёт пустые строки — имя папки по нему не построить.
    """
    text = (case_number or "").strip()
    if "/" in text:
        head, _, tail = text.rpartition("/")
        year = _first_number(tail)
    else:
        head, year = text, ""
    part = head.split("-", 1)[1] if "-" in head else head
    return year, _first_number(part)


def _initials(first_name: str | None, middle_name: str | None) -> str:
    """Инициалы имени и отчества: «Валентин Олегович» → «В.О.»."""
    letters = []
    for part in (first_name, middle_name):
        text = (part or "").strip()
        if text:
            letters.append(f"{text[0].upper()}.")
    return "".join(letters)


def clean_name(raw: str) -> str:
    """Убирает запрещённые Windows символы и лишние пробелы из имени.

    Общая функция папок и файлов: ею же пользуется XML для Росреестра
    (``app/core/rosreestr_xml.py``) — имя файла «Фамилия Имя Отчество.xml»
    должно ложиться в любую папку.
    """
    cleaned = raw
    for char in FORBIDDEN_CHARS:
        cleaned = cleaned.replace(char, FORBIDDEN_REPLACEMENT)
    return " ".join(cleaned.split()).strip(" .")


def build_folder_name(
    case_number: str,
    last_name: str | None,
    first_name: str | None,
    middle_name: str | None = None,
) -> str:
    """Имя папки дела: «НД 2026-171 Дегтярев В.О.».

    ``FolderError`` — из номера дела не достать год и порядковый номер или
    у наследодателя не указана фамилия: имя молча не угадывается.
    """
    year, number = split_case_number(case_number)
    if not year or not number:
        raise FolderError(
            "Не удалось построить имя папки по номеру дела "
            f"«{case_number}»: ожидается номер вида 41443203-171/2026"
        )
    surname = (last_name or "").strip()
    if not surname:
        raise FolderError(
            "У наследодателя не указана фамилия: имя папки не построить"
        )
    name = clean_name(
        f"{FOLDER_PREFIX}{year}-{number} {surname} "
        f"{_initials(first_name, middle_name)}"
    )
    if not name:
        raise FolderError("Не удалось построить имя папки наследственного дела")
    return name


def folder_path(base_directory: str | None, name: str) -> Path:
    """Полный путь будущей папки: каталог из настроек плюс имя дела.

    ``FolderError`` — базовый каталог не задан или его нет на диске: создавать
    папку «в никуда» нельзя, нотариус сначала выбирает папку в настройках.
    """
    text = (base_directory or "").strip()
    if not text:
        raise FolderError(
            "Папка для наследственных дел не выбрана: "
            "Настройки → Наследственные дела → «Выбор папки»"
        )
    base = Path(text)
    if not base.is_dir():
        raise FolderError(
            f"Папка из настроек не найдена: {base}. "
            "Проверьте путь в разделе «Настройки → Наследственные дела»"
        )
    return base / name


def create_folder(base_directory: str | None, name: str) -> Path:
    """Создаёт папку дела в каталоге из настроек и возвращает полный путь.

    Существующая папка ошибкой не считается (``exist_ok=True``): повторное
    нажатие «Создать» дописывает путь, а не падает.
    """
    target = folder_path(base_directory, name)
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise FolderError(
            f"Не удалось создать папку {target}: {exc.strerror or exc}"
        ) from None
    return target


def _start_file(path: str) -> None:
    """Открывает путь в проводнике Windows (отдельная функция — для тестов)."""
    os.startfile(path)  # noqa: S606 — так открывается проводник


def open_folder(path: str | None) -> None:
    """Открывает папку дела в проводнике компьютера портала.

    ``FolderError`` — путь не задан, папку убрали или переместили, портал
    запущен не на Windows.
    """
    text = (path or "").strip()
    if not text:
        raise FolderError("Папка наследственного дела не задана")
    if sys.platform != "win32":
        raise FolderError(
            "Проводник открывается только на компьютере портала (Windows)"
        )
    directory = Path(text)
    if not directory.is_dir():
        raise FolderError(
            f"Папка не найдена: {text}. Возможно, её переместили или удалили"
        )
    try:
        _start_file(str(directory))
    except OSError as exc:
        raise FolderError(
            f"Не удалось открыть папку {text}: {exc.strerror or exc}"
        ) from None
