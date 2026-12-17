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
(``os.startfile``). Сервер — фоновый процесс без прав переднего плана, поэтому
Windows открывает проводник под окном браузера; после запуска окно проводника
поднимается поверх остальных окон (``_bring_explorer_to_front``).
"""
from __future__ import annotations

import ctypes
import os
import re
import sys
import time
from pathlib import Path

# Обязательное начало имени папки: «НД 2026-171 Фамилия И.О.»
FOLDER_PREFIX = "НД "
# Символы, запрещённые в именах файлов и папок Windows
FORBIDDEN_CHARS = '<>:"/\\|?*'
# Замена запрещённого символа: дефис не ломает чтение фамилии
FORBIDDEN_REPLACEMENT = "-"
# Предел длины полного пути: колонка case_folder — varchar(500)
MAX_FOLDER_PATH = 500

# Классы окон проводника: обычное окно папки и старое окно «Проводник»
EXPLORER_WINDOW_CLASSES = ("CabinetWClass", "ExploreWClass")
# Как часто проверять появление окна проводника, секунды
WINDOW_POLL_INTERVAL = 0.15
# Сколько ждём появления нового окна проводника, секунды
WINDOW_WAIT_SECONDS = 3.0
# Константы Win32 для подъёма окна поверх остальных окон
SW_RESTORE = 9
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_SHOWWINDOW = 0x0040
VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x0002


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


def _explorer_windows() -> dict[int, str]:
    """Открытые окна проводника: hwnd → заголовок окна.

    Нужны, чтобы отличить окно, которое появится после нажатия «Открыть»,
    от уже открытых папок. Вне Windows и при сбое Win32 — пустой словарь.
    """
    if sys.platform != "win32":
        return {}
    windows: dict[int, str] = {}

    def collect(hwnd: int, _lparam: int) -> bool:
        class_name = ctypes.create_unicode_buffer(64)
        ctypes.windll.user32.GetClassNameW(hwnd, class_name, 64)
        if class_name.value in EXPLORER_WINDOW_CLASSES:
            title = ctypes.create_unicode_buffer(260)
            ctypes.windll.user32.GetWindowTextW(hwnd, title, 260)
            windows[int(hwnd)] = title.value
        return True

    callback = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(
        collect
    )
    try:
        ctypes.windll.user32.EnumWindows(callback, 0)
    except (OSError, AttributeError):
        return {}
    return windows


def _match_new_explorer_window(
    before: dict[int, str], after: dict[int, str], title: str
) -> int | None:
    """Новое окно проводника после «Открыть»: hwnd или None.

    Сначала ищется окно с именем папки дела: проводник называет окно
    «<имя папки> — Проводник». Затем — любое новое окно проводника:
    заголовок мог ещё не обновиться.
    """
    new_windows = {hwnd: name for hwnd, name in after.items() if hwnd not in before}
    for hwnd, name in new_windows.items():
        if name == title or name.startswith(title):
            return hwnd
    return next(iter(new_windows), None)


def _raise_window(hwnd: int) -> None:
    """Поднимает окно проводника поверх остальных и отдаёт ему фокус.

    Сервер запущен фоновым процессом и прав на передний план у него нет,
    поэтому окно сначала ставится самым верхним (HWND_TOPMOST), а затем
    возвращается в обычный порядок: оно остаётся выше других окон.
    """
    user32 = ctypes.windll.user32
    user32.ShowWindow(hwnd, SW_RESTORE)
    flags = SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
    user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
    # Нажатие и отпускание Alt снимает запрет Windows на смену переднего окна
    user32.keybd_event(VK_MENU, 0, 0, 0)
    user32.SetForegroundWindow(hwnd)
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)


def _bring_explorer_to_front(
    title: str, before: dict[int, str], timeout: float = WINDOW_WAIT_SECONDS
) -> None:
    """Ждёт новое окно проводника и поднимает его поверх остальных окон.

    Проводник стартует отдельным процессом и появляется не сразу. Если окно
    так и не появилось или Win32 не ответил, папка уже открыта — тихо
    выходим: подъём окна не должен заканчиваться ошибкой.
    """
    if sys.platform != "win32":
        return
    try:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            hwnd = _match_new_explorer_window(before, _explorer_windows(), title)
            if hwnd is not None:
                _raise_window(hwnd)
                return
            time.sleep(WINDOW_POLL_INTERVAL)
    except (OSError, AttributeError, ctypes.ArgumentError):
        return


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
        before = _explorer_windows()
        _start_file(str(directory))
    except OSError as exc:
        raise FolderError(
            f"Не удалось открыть папку {text}: {exc.strerror or exc}"
        ) from None
    # Окно проводника поднимается поверх браузера: сервер — фоновый процесс
    _bring_explorer_to_front(directory.name, before)
