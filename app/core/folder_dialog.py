"""Стандартное окно Windows для выбора папки.

Браузер не отдаёт полный путь выбранной папки: File System Access API
возвращает только дескриптор каталога, а путь из `<input type="file">`
ограничен именем файла. Портал запускается на компьютере нотариуса (там же,
где `Portal.exe`), поэтому окно показывает серверная часть: Windows PowerShell
рисует штатный диалог ``System.Windows.Forms.FolderBrowserDialog`` в отдельном
процессе. Цикл событий uvicorn при этом не блокируется, а новых зависимостей
не нужно — PowerShell и .NET Framework входят в Windows.

Путь возвращается из дочернего процесса в base64: так кириллица в пути не
зависит от кодовой страницы консоли, а стартовая папка передаётся через
переменную окружения — экранировать её в тексте скрипта не нужно.
"""
from __future__ import annotations

import base64
import os
import subprocess
import sys

# Сколько ждём выбора: окно открыто, пока нотариус сам его не закроет
TIMEOUT_SECONDS = 600
# Консоль PowerShell не должна мелькать поверх окна портала (CREATE_NO_WINDOW)
CREATE_NO_WINDOW = 0x08000000
# Переменные окружения дочернего процесса: описание окна и стартовая папка
DESCRIPTION_ENV = "PORTAL_FOLDER_DESCRIPTION"
START_ENV = "PORTAL_FOLDER_START"

# Скрипт диалога. Отмена и закрытие окна крестиком дают пустой вывод — это
# «папка не выбрана», а не ошибка.
_SCRIPT = """
$ProgressPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Windows.Forms
$dialog = New-Object System.Windows.Forms.FolderBrowserDialog
$dialog.ShowNewFolderButton = $true
if ($env:PORTAL_FOLDER_DESCRIPTION) {
    $dialog.Description = $env:PORTAL_FOLDER_DESCRIPTION
}
if ($env:PORTAL_FOLDER_START -and (Test-Path -LiteralPath $env:PORTAL_FOLDER_START)) {
    $dialog.SelectedPath = $env:PORTAL_FOLDER_START
}
if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { exit 0 }
[Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($dialog.SelectedPath))
"""


class FolderDialogError(Exception):
    """Окно выбора папки не открылось: текст исключения — для настроек портала."""


def decode_result(raw: str) -> str | None:
    """Путь из ответа дочернего процесса; ``None`` — окно закрыли без выбора.

    PowerShell печатает base64 от UTF-8: так путь с кириллицей читается
    одинаково при любой кодовой странице консоли.
    """
    text = (raw or "").strip()
    if not text:
        return None
    try:
        return base64.b64decode(text).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        raise FolderDialogError("Не удалось прочитать выбранную папку") from None


def _error_tail(stderr: str) -> str:
    """Последняя содержательная строка ошибки PowerShell (для журнала)."""
    lines = [line.strip() for line in (stderr or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


def pick_folder(
    *,
    description: str = "Выберите папку",
    start_dir: str | None = None,
) -> str | None:
    """Открывает стандартное окно Windows и возвращает полный путь папки.

    ``None`` — нотариус закрыл окно, ничего не выбрав. ``FolderDialogError`` —
    окно не удалось открыть: портал работает не на Windows, не нашёлся
    PowerShell или процесс завершился с ошибкой.
    """
    if sys.platform != "win32":
        raise FolderDialogError(
            "Окно выбора папки открывается только на компьютере портала (Windows)"
        )

    env = dict(os.environ)
    env[DESCRIPTION_ENV] = description
    env[START_ENV] = start_dir or ""
    # UTF-16LE + base64: кириллица в описании окна не зависит от кодовой страницы
    encoded = base64.b64encode(_SCRIPT.encode("utf-16-le")).decode("ascii")

    try:
        result = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-STA",
                "-WindowStyle",
                "Hidden",
                "-EncodedCommand",
                encoded,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_SECONDS,
            creationflags=CREATE_NO_WINDOW,
            env=env,
            check=False,
        )
    except FileNotFoundError:
        raise FolderDialogError(
            "Не удалось открыть окно выбора папки: PowerShell не найден"
        ) from None
    except subprocess.TimeoutExpired:
        raise FolderDialogError(
            "Окно выбора папки было открыто слишком долго и закрыто"
        ) from None
    except OSError as exc:
        raise FolderDialogError(f"Не удалось открыть окно выбора папки: {exc}") from None

    if result.returncode != 0:
        detail = _error_tail(result.stderr)
        raise FolderDialogError(
            "Не удалось открыть окно выбора папки"
            + (f": {detail}" if detail else "")
        )
    return decode_result(result.stdout)
