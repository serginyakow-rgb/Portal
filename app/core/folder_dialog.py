"""Стандартное окно Windows для выбора папки и файла.

Браузер не отдаёт полный путь выбранной папки: File System Access API
возвращает только дескриптор каталога, а путь из `<input type="file">`
ограничен именем файла. Портал запускается на компьютере нотариуса (там же,
где `Portal.exe`), поэтому окно показывает серверная часть: Windows PowerShell
в отдельном процессе. Цикл событий uvicorn при этом не блокируется, а новых
зависимостей не нужно — PowerShell и .NET Framework входят в Windows.

Оба окна — современный проводниковый диалог Windows (``IFileOpenDialog``):
выбор файла — ``System.Windows.Forms.OpenFileDialog``, выбор папки — тот же
COM-интерфейс с режимом ``FOS_PICKFOLDERS``, собранный в C# через ``Add-Type``
(``FolderBrowserDialog`` в .NET Framework рисует старое дерево каталогов, и
окна двух кнопок выглядели по-разному).

Оба окна открываются с владельцем — окном переднего плана (как правило,
браузером): ``IFileOpenDialog.Show(hwndOwner)`` у папки и
``OpenFileDialog.ShowDialog(owner)`` у файла. Сервер — фоновый процесс без
прав переднего плана, и диалог без владельца Windows показывает под окном
браузера: его не видно. Окно с владельцем система держит над владельцем.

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
# Фильтр файлов окна выбора файла: «База Access (*.mdb)|*.mdb»
FILE_FILTER_ENV = "PORTAL_FILE_FILTER"

# Скрипт окна выбора папки. Окно — то же современное проводниковое окно, что у
# выбора файла: COM-интерфейс IFileOpenDialog с режимом FOS_PICKFOLDERS
# (WinForms FolderBrowserDialog в .NET Framework рисует старое дерево каталогов).
# Отмена и закрытие окна крестиком дают пустой вывод — это «папка не выбрана»,
# а не ошибка. Класс C# собирается Add-Type при каждом запуске (около секунды).
_SCRIPT = """
$ProgressPreference = 'SilentlyContinue'
$code = @'
using System;
using System.Runtime.InteropServices;

public static class PortalFolderPicker
{
    private const uint FOS_PICKFOLDERS = 0x00000020;
    private const uint FOS_FORCEFILESYSTEM = 0x00000040;
    private const uint FOS_PATHMUSTEXIST = 0x00000800;
    private const uint FOS_FILEMUSTEXIST = 0x00001000;
    private const uint SIGDN_FILESYSPATH = 0x80058000;
    private const int CANCELLED = unchecked((int)0x800704C7);

    [ComImport]
    [Guid("DC1C5A9C-E88A-4dde-A5A1-60F82A20AEF7")]
    private class FileOpenDialog
    {
    }

    [ComImport]
    [Guid("d57c7288-d4ad-4768-be02-9d969532d960")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IFileOpenDialog
    {
        [PreserveSig]
        int Show(IntPtr hwndOwner);
        void SetFileTypes(uint cFileTypes, IntPtr rgFilterSpec);
        void SetFileTypeIndex(uint iFileType);
        void GetFileTypeIndex(out uint piFileType);
        void Advise(IntPtr pfde, out uint pdwCookie);
        void Unadvise(uint dwCookie);
        void SetOptions(uint fos);
        void GetOptions(out uint pfos);
        void SetDefaultFolder(IShellItem psi);
        void SetFolder(IShellItem psi);
        void GetFolder(out IShellItem ppsi);
        void GetCurrentSelection(out IShellItem ppsi);
        void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string pszName);
        void GetFileName([MarshalAs(UnmanagedType.LPWStr)] out string pszName);
        void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string pszTitle);
        void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string pszText);
        void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string pszLabel);
        void GetResult(out IShellItem ppsi);
        void AddPlace(IShellItem psi, int fdap);
        void SetDefaultExtension([MarshalAs(UnmanagedType.LPWStr)] string pszDefaultExtension);
        void Close(int hr);
        void SetClientGuid(ref Guid guid);
        void ClearClientData();
        void SetFilter(IntPtr pFilter);
        void GetResults(out IntPtr ppenum);
        void GetSelectedItems(out IntPtr ppsai);
    }

    [ComImport]
    [Guid("43826d1e-e718-42ee-bc55-a1e261c37bfe")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IShellItem
    {
        void BindToHandler(IntPtr pbc, ref Guid bhid, ref Guid riid, out IntPtr ppv);
        void GetParent(out IShellItem ppsi);
        void GetDisplayName(uint sigdnName, out IntPtr ppszName);
        void GetAttributes(uint sfgaoMask, out uint psfgaoAttribs);
        void Compare(IShellItem psi, uint hint, out int piOrder);
    }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    private static extern int SHCreateItemFromParsingName(
        [MarshalAs(UnmanagedType.LPWStr)] string pszPath,
        IntPtr pbc,
        ref Guid riid,
        out IShellItem ppv);

    [DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();

    public static string Pick(string title, string startDir)
    {
        IFileOpenDialog dialog = (IFileOpenDialog)(new FileOpenDialog());
        try
        {
            uint options;
            dialog.GetOptions(out options);
            dialog.SetOptions((options & ~FOS_FILEMUSTEXIST) | FOS_PICKFOLDERS
                | FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST);
            if (!string.IsNullOrEmpty(title))
            {
                dialog.SetTitle(title);
            }
            if (!string.IsNullOrEmpty(startDir) && System.IO.Directory.Exists(startDir))
            {
                Guid iid = typeof(IShellItem).GUID;
                IShellItem folder;
                SHCreateItemFromParsingName(startDir, IntPtr.Zero, ref iid, out folder);
                dialog.SetFolder(folder);
            }
            int hr = dialog.Show(GetForegroundWindow());
            if (hr == CANCELLED)
            {
                return "";
            }
            if (hr != 0)
            {
                Marshal.ThrowExceptionForHR(hr);
            }
            IShellItem result;
            dialog.GetResult(out result);
            IntPtr name;
            result.GetDisplayName(SIGDN_FILESYSPATH, out name);
            try
            {
                return Marshal.PtrToStringUni(name);
            }
            finally
            {
                Marshal.FreeCoTaskMem(name);
            }
        }
        finally
        {
            Marshal.ReleaseComObject(dialog);
        }
    }
}
'@
Add-Type -TypeDefinition $code -Language CSharp
$picked = [PortalFolderPicker]::Pick($env:PORTAL_FOLDER_DESCRIPTION, $env:PORTAL_FOLDER_START)
if (-not $picked) { exit 0 }
[Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($picked))
"""

# Скрипт окна выбора файла. Отмена и крестик, как и у папки, дают пустой вывод.
# Владелец окна — окно переднего плана (браузер): без владельца фоновый процесс
# Windows показывает диалог под окном браузера, и его не видно (как и у папки,
# где hwndOwner передаётся в IFileOpenDialog.Show). NativeWindow — простейший
# IWin32Window для уже существующего hwnd.
_FILE_SCRIPT = """
$ProgressPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -Namespace Portal -Name Native -MemberDefinition @'
[DllImport("user32.dll")]
public static extern IntPtr GetForegroundWindow();
'@
$dialog = New-Object System.Windows.Forms.OpenFileDialog
$dialog.CheckFileExists = $true
if ($env:PORTAL_FOLDER_DESCRIPTION) {
    $dialog.Title = $env:PORTAL_FOLDER_DESCRIPTION
}
if ($env:PORTAL_FILE_FILTER) {
    $dialog.Filter = $env:PORTAL_FILE_FILTER
}
if ($env:PORTAL_FOLDER_START -and (Test-Path -LiteralPath $env:PORTAL_FOLDER_START)) {
    $dialog.InitialDirectory = $env:PORTAL_FOLDER_START
}
$hwnd = [Portal.Native]::GetForegroundWindow()
if ($hwnd -ne [IntPtr]::Zero) {
    $owner = New-Object System.Windows.Forms.NativeWindow
    $owner.AssignHandle($hwnd)
    try {
        $result = $dialog.ShowDialog($owner)
    }
    finally {
        $owner.ReleaseHandle()
    }
}
else {
    $result = $dialog.ShowDialog()
}
if ($result -ne [System.Windows.Forms.DialogResult]::OK) { exit 0 }
[Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($dialog.FileName))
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


def _run_script(script: str, env: dict[str, str], *, subject: str) -> str | None:
    """Запускает скрипт диалога в PowerShell и читает выбранный путь.

    ``subject`` — слова для текста ошибки («окно выбора папки», «окно выбора
    файла»): текст исключения попадает в журнал портала и в подсказку раздела.
    """
    # UTF-16LE + base64: кириллица в описании окна не зависит от кодовой страницы
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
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
            f"Не удалось открыть {subject}: PowerShell не найден"
        ) from None
    except subprocess.TimeoutExpired:
        raise FolderDialogError(
            f"{subject.capitalize()} было открыто слишком долго и закрыто"
        ) from None
    except OSError as exc:
        raise FolderDialogError(f"Не удалось открыть {subject}: {exc}") from None

    if result.returncode != 0:
        detail = _error_tail(result.stderr)
        raise FolderDialogError(
            f"Не удалось открыть {subject}" + (f": {detail}" if detail else "")
        )
    return decode_result(result.stdout)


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
    return _run_script(_SCRIPT, env, subject="окно выбора папки")


def pick_file(
    *,
    description: str = "Выберите файл",
    start_dir: str | None = None,
    file_filter: str = "Все файлы (*.*)|*.*",
) -> str | None:
    """Открывает стандартное окно Windows и возвращает полный путь файла.

    ``None`` — нотариус закрыл окно, ничего не выбрав. ``FolderDialogError`` —
    окно не удалось открыть: портал работает не на Windows, не нашёлся
    PowerShell или процесс завершился с ошибкой.
    """
    if sys.platform != "win32":
        raise FolderDialogError(
            "Окно выбора файла открывается только на компьютере портала (Windows)"
        )

    env = dict(os.environ)
    env[DESCRIPTION_ENV] = description
    env[START_ENV] = start_dir or ""
    env[FILE_FILTER_ENV] = file_filter
    return _run_script(_FILE_SCRIPT, env, subject="окно выбора файла")
