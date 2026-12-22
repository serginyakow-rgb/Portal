"""Сборка установщика портала: значок, Portal.exe (PyInstaller) и Setup.exe (Inno Setup).

Запуск из корня проекта:

    venv\\Scripts\\python.exe desktop\\build.py

Что делает скрипт:

1. проверяет и при необходимости доустанавливает пакеты из
   ``desktop/requirements-desktop.txt`` (PyInstaller, pystray, Pillow);
2. собирает ``desktop/portal.ico`` из ``logo.jpg``;
3. упаковывает ``desktop/launcher.py`` в ``desktop/dist/Portal/Portal.exe``;
4. кладёт рядом с exe шаблоны, статику, ``alembic.ini`` с папкой миграций
   ``alembic/`` и ``scripts/create_admin.py`` (приложение подключает их
   относительными путями, а Alembic ищет миграции от рабочей папки);
5. находит портативный PostgreSQL 17 (``bin``, ``lib``, ``share``) — его
   установщик кладёт в ``%LOCALAPPDATA%\\PortalPostgreSQL\\pgsql`` и при
   установке создаёт кластер БД (см. ``desktop/portal.iss``, секция ``[Code]``);
6. собирает библиотеки Visual C++ для PostgreSQL (``vcruntime140.dll``,
   ``msvcp140.dll`` и другие) из ``C:\\Windows\\System32`` — установщик кладёт
   их в ``pgsql\\bin``: в дистрибутиве PostgreSQL их нет, а на чистой Windows
   (без пакета VC++ 2015-2022) нет и в System32, и ``initdb`` падал с кодом
   0xC0000135 (нет DLL);
7. собирает установщик Inno Setup в ``desktop/output/Portal-Setup-<версия>.exe``.

Ключи:

* ``--version 1.4.5`` — версия установщика (по умолчанию ``1.4.5``);
* ``--skip-exe`` — не пересобирать Portal.exe, взять готовый из ``dist``;
* ``--skip-installer`` — остановиться на папке ``dist/Portal``;
* ``--pg-dir PATH`` — папка PostgreSQL 17 (по умолчанию ищется в
  ``desktop/pgsql``, ``%LOCALAPPDATA%\\PortalPostgreSQL\\pgsql``,
  ``C:\\Program Files\\PostgreSQL\\17``);
* ``--install-inno`` — скачать и тихо установить Inno Setup, если его нет.
"""
import argparse
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

DESKTOP_DIR = Path(__file__).resolve().parent
ROOT = DESKTOP_DIR.parent
DIST_DIR = DESKTOP_DIR / "dist"
WORK_DIR = DESKTOP_DIR / "build"
OUTPUT_DIR = DESKTOP_DIR / "output"
APP_DIR = DIST_DIR / "Portal"
REQUIREMENTS = DESKTOP_DIR / "requirements-desktop.txt"
SPEC_FILE = DESKTOP_DIR / "portal.spec"
ISS_FILE = DESKTOP_DIR / "portal.iss"

# Откуда берётся Inno Setup, если его нет на компьютере
INNO_URL = (
    "https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe"
)
INNO_SEARCH_PATHS = (
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
    Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
    Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
)

# Портативный PostgreSQL для установщика: из дистрибутива нужны только
# bin, lib и share (doc, include, pgAdmin 4 и StackBuilder не берутся).
# Эти же файлы проверяются, чтобы в установщик не попал обрезанный каталог.
PG_REQUIRED_ITEMS = (
    "bin/initdb.exe",
    "bin/pg_ctl.exe",
    "bin/postgres.exe",
    "bin/psql.exe",
    "bin/libpq.dll",
    "lib/plpgsql.dll",
    "share/postgres.bki",
)
PG_DIR_CANDIDATES = (
    DESKTOP_DIR / "pgsql",
    Path(os.environ.get("LOCALAPPDATA", "")) / "PortalPostgreSQL" / "pgsql",
    Path(r"C:\Program Files\PostgreSQL\17"),
)

# Библиотеки среды Visual C++ (x64) для PostgreSQL: их требуют initdb.exe,
# pg_ctl.exe, postgres.exe, psql.exe и icuuc67.dll. В дистрибутиве PostgreSQL
# этих DLL нет (они лежат только в pgAdmin 4\python), а на чистой Windows без
# пакета «Visual C++ Redistributable 2015-2022» нет и в System32 — initdb
# падал с кодом 0xC0000135 (STATUS_DLL_NOT_FOUND) и кластер не создавался.
# Установщик кладёт файлы в pgsql\bin: Windows ищет DLL сначала рядом с exe.
VC_RUNTIME_DIR_NAME = "vcredist"
VC_RUNTIME_DLLS = (
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "vcruntime140_threads.dll",
    "msvcp140.dll",
    "msvcp140_1.dll",
    "msvcp140_2.dll",
    "msvcp140_atomic_wait.dll",
    "msvcp140_codecvt_ids.dll",
    "concrt140.dll",
    "vcomp140.dll",
)
# Без этих трёх библиотек программы PostgreSQL не запустятся — сборка падает
VC_RUNTIME_REQUIRED = ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll")
# Источник библиотек — System32 машины сборки (64-битная Windows)
SYSTEM32_DIR = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
# Разрядка PE-файла x64 в заголовке COFF (0x014c — x86, не подходит)
PE_MACHINE_X64 = 0x8664

# Файлы приложения, которые должны лежать рядом с Portal.exe, а не в _internal
COMPANION_ITEMS = (
    ("app/templates", "app/templates"),
    ("app/static", "app/static"),
    # Схему базы создают миграции: alembic.ini и alembic/ читаются с диска
    # (script_location = alembic — путь от рабочей папки программы)
    ("alembic.ini", "alembic.ini"),
    ("alembic", "alembic"),
    ("scripts/create_admin.py", "scripts/create_admin.py"),
)


def run(command: list[str], *, cwd: Path = ROOT) -> None:
    """Запускает внешнюю команду и падает с понятным текстом при ошибке."""
    print("+ " + " ".join(str(part) for part in command))
    result = subprocess.run(command, cwd=str(cwd))
    if result.returncode != 0:
        raise SystemExit(f"Команда завершилась с кодом {result.returncode}")


def ensure_requirements() -> None:
    """Ставит пакеты настольной сборки, если их нет в текущем окружении."""
    missing = []
    for module, package in (
        ("PyInstaller", "pyinstaller"),
        ("pystray", "pystray"),
        ("PIL", "pillow"),
    ):
        try:
            __import__(module)
        except ImportError:
            missing.append(package)
    if missing:
        print(f"Не хватает пакетов: {', '.join(missing)} — устанавливаю")
        run([sys.executable, "-m", "pip", "install", "-r", str(REQUIREMENTS)])
    else:
        print("Пакеты настольной сборки на месте")


def build_icon() -> None:
    """Собирает portal.ico из logo.jpg."""
    sys.path.insert(0, str(DESKTOP_DIR))
    import make_icon  # noqa: PLC0415 — модуль сборки лежит рядом

    print(f"Значок: {make_icon.build_icon()}")


def build_exe() -> None:
    """Упаковывает приложение PyInstaller'ом в desktop/dist/Portal."""
    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--distpath",
            str(DIST_DIR),
            "--workpath",
            str(WORK_DIR),
            str(SPEC_FILE),
        ]
    )


def copy_companions() -> None:
    """Кладёт шаблоны, статику и служебные файлы рядом с Portal.exe."""
    exe = APP_DIR / "Portal.exe"
    if not exe.exists():
        raise SystemExit(f"Нет собранного приложения: {exe}")
    for source_rel, target_rel in COMPANION_ITEMS:
        source = ROOT / source_rel
        target = APP_DIR / target_rel
        if source.is_dir():
            shutil.copytree(source, target, dirs_exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    # Значок нужен значку в трее, логотип — странице входа в браузере
    for source in (DESKTOP_DIR / "portal.ico", ROOT / "logo.jpg"):
        if source.exists():
            shutil.copy2(source, APP_DIR / source.name)
    print(f"Файлы приложения готовы: {APP_DIR}")


def find_pg_dir(explicit: str | None = None) -> Path:
    """Ищет PostgreSQL 17 для упаковки: ``--pg-dir``, затем обычные папки.

    Проверяет, что в каталоге есть всё, что нужно установщику (``initdb``,
    ``pg_ctl``, ``psql``, библиотеки и ``share``), иначе ``initdb`` на
    машине пользователя упадёт уже после установки.
    """
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser().resolve())
    candidates.extend(PG_DIR_CANDIDATES)
    checked: list[str] = []
    for candidate in candidates:
        if not candidate.is_dir():
            checked.append(f"{candidate} — папки нет")
            continue
        missing = [rel for rel in PG_REQUIRED_ITEMS if not (candidate / rel).exists()]
        if not missing:
            print(f"PostgreSQL для установщика: {candidate}")
            return candidate
        checked.append(f"{candidate} — нет {', '.join(missing)}")
    details = "\n".join(f"  - {line}" for line in checked)
    raise SystemExit(
        "Не найден PostgreSQL 17 (bin, lib, share) для установщика.\n"
        f"Проверены:\n{details}\n"
        "Укажите папку ключом --pg-dir или положите дистрибутив в "
        "desktop\\pgsql (см. README, раздел PostgreSQL)."
    )


def verify_bundle() -> None:
    """Проверяет, что в сборку попали бинарные модули asyncpg.

    asyncpg общается с PostgreSQL по протоколу сам, libpq приложению не
    нужна; но без скомпилированных ``protocol``/``pgproto`` приложение
    упадёт при первом подключении к базе уже у пользователя.
    """
    internal = APP_DIR / "_internal" / "asyncpg"
    found = [
        *internal.glob("protocol/protocol*.pyd"),
        *internal.glob("pgproto/pgproto*.pyd"),
    ]
    if len(found) < 2:
        raise SystemExit(
            "В сборке нет бинарных модулей asyncpg "
            f"({internal}\\protocol, {internal}\\pgproto) — проверьте "
            "hiddenimports в desktop/portal.spec"
        )
    print(f"Бинарные модули asyncpg на месте: {len(found)}")


def find_inno() -> Path | None:
    """Ищет компилятор Inno Setup: PATH, затем обычные папки установки."""
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return Path(found)
    for candidate in INNO_SEARCH_PATHS:
        if candidate.exists():
            return candidate
    return None


def install_inno() -> Path | None:
    """Скачивает установщик Inno Setup и ставит его тихо в профиль пользователя."""
    target = Path(os.environ.get("TEMP", ".")) / "innosetup-portal.exe"
    print(f"Скачиваю Inno Setup: {INNO_URL}")
    urllib.request.urlretrieve(INNO_URL, target)
    run(
        [
            str(target),
            "/VERYSILENT",
            "/SUPPRESSMSGBOXES",
            "/NORESTART",
            "/CURRENTUSER",
            "/SP-",
        ]
    )
    return find_inno()


def _pe_machine(path: Path) -> int:
    """Разрядка PE-файла по заголовку COFF (0x8664 — x64, 0x014c — x86, 0 — не PE)."""
    data = path.read_bytes()
    if data[:2] != b"MZ":
        return 0
    offset = int.from_bytes(data[0x3C:0x40], "little")
    if offset + 6 > len(data) or data[offset : offset + 4] != b"PE\0\0":
        return 0
    return int.from_bytes(data[offset + 4 : offset + 6], "little")


def stage_vc_runtime() -> Path:
    """Собирает библиотеки Visual C++ для PostgreSQL в отдельную папку.

    Установщик кладёт их в ``pgsql\\bin`` (см. ``desktop/portal.iss``): без них
    ``initdb.exe`` на чистой Windows не запускается (0xC0000135 — не найдена
    DLL) и кластер базы не создаётся. Библиотеки берутся из System32 машины
    сборки, поэтому сборка проверяет разрядку: 32-битный Python подставил бы
    x86-версии, которые рядом с 64-битными exe не загрузятся.
    """
    target = WORK_DIR / VC_RUNTIME_DIR_NAME
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    copied: list[str] = []
    missing_required: list[str] = []
    for name in VC_RUNTIME_DLLS:
        source = SYSTEM32_DIR / name
        if not source.exists():
            if name in VC_RUNTIME_REQUIRED:
                missing_required.append(name)
            continue
        if _pe_machine(source) != PE_MACHINE_X64:
            raise SystemExit(
                f"Библиотека {source} не 64-битная — сборка идёт 32-битным "
                "Python? Нужен 64-битный интерпретатор из venv"
            )
        shutil.copy2(source, target / name)
        copied.append(name)
    if missing_required:
        raise SystemExit(
            "В System32 нет библиотек Visual C++ для PostgreSQL: "
            f"{', '.join(missing_required)}.\n"
            "Установите пакет «Visual C++ Redistributable 2015-2022 (x64)» "
            "(vc_redist.x64.exe) и повторите сборку."
        )
    print(
        f"Библиотеки Visual C++ для PostgreSQL ({len(copied)}): "
        + ", ".join(copied)
    )
    return target


def build_installer(version: str, pg_dir: Path, vc_dir: Path) -> Path:
    """Собирает установщик Inno Setup из desktop/portal.iss.

    ``/DPgDir`` указывает скрипту, откуда брать ``bin``, ``lib`` и ``share``
    PostgreSQL (в установщик они попадают в ``{localappdata}\\PortalPostgreSQL``),
    ``/DVcDir`` — папку с библиотеками Visual C++ для ``pgsql\\bin``.
    """
    compiler = find_inno()
    if compiler is None:
        raise SystemExit(
            "Не найден компилятор Inno Setup (ISCC.exe).\n"
            "Установите Inno Setup 6 или запустите сборку с ключом --install-inno."
        )
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    run(
        [
            str(compiler),
            f"/DAppVersion={version}",
            f"/DPgDir={pg_dir}",
            f"/DVcDir={vc_dir}",
            str(ISS_FILE),
        ],
        cwd=DESKTOP_DIR,
    )
    setup = OUTPUT_DIR / f"Portal-Setup-{version}.exe"
    if not setup.exists():
        raise SystemExit(f"Установщик не создан: {setup}")
    return setup


def main(argv: list[str] | None = None) -> int:
    """Выполняет шаги сборки по порядку и печатает путь к готовому установщику."""
    parser = argparse.ArgumentParser(description="Сборка установщика портала")
    parser.add_argument("--version", default="1.4.5", help="версия установщика")
    parser.add_argument("--skip-exe", action="store_true", help="не пересобирать Portal.exe")
    parser.add_argument(
        "--skip-installer", action="store_true", help="только папка dist/Portal"
    )
    parser.add_argument(
        "--pg-dir", help="папка PostgreSQL 17 (bin, lib, share) для установщика"
    )
    parser.add_argument(
        "--install-inno", action="store_true", help="установить Inno Setup, если его нет"
    )
    args = parser.parse_args(argv)

    ensure_requirements()
    build_icon()
    if args.skip_exe:
        print("Portal.exe не пересобирается (--skip-exe)")
    else:
        build_exe()
    copy_companions()
    verify_bundle()

    if args.skip_installer:
        print(f"Готово: {APP_DIR}")
        return 0

    if args.install_inno and find_inno() is None:
        install_inno()
    pg_dir = find_pg_dir(args.pg_dir)
    vc_dir = stage_vc_runtime()
    setup = build_installer(args.version, pg_dir, vc_dir)
    print(f"Установщик готов: {setup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
