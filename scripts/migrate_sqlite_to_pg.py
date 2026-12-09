"""Перенос данных портала из файловой базы SQLite в PostgreSQL.

Прежние версии портала хранили данные в ``portal.db`` (SQLite). Теперь база
одна — PostgreSQL, а данные переносятся этим скриптом:

* SQLite читается только на чтение (``sqlite3``), поэтому файл ``portal.db``
  остаётся на месте и годится как архив;
* запись в PostgreSQL идёт штатным восстановлением из резервной копии
  (``app/modules/backup/service.py``): разделы сохраняют ``id``, проверяют
  значения и поднимают счётчики последовательностей (``sync_sequences``),
  поэтому скрипт сам ни одной таблицы не знает;
* вся запись — одна транзакция: любая ошибка оставляет базу прежней.

Порядок работы:

    python scripts/migrate_sqlite_to_pg.py --dry-run   # только посчитать строки
    python scripts/migrate_sqlite_to_pg.py             # перенести (нужна пустая база)

Скрипт отказывается писать в базу, где уже есть данные: восстановление из
копии работает в режиме «заменить всё». Если данные в PostgreSQL не нужны —
флаг ``--force``.
"""
import argparse
import asyncio
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Корень проекта в sys.path, чтобы скрипт запускался из любой папки
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402

from app.core.database import (  # noqa: E402
    async_session_maker,
    engine,
    upgrade_postgres_schema,
)
from app.db.base import Base  # noqa: E402
from app.modules.backup import service as backup_service  # noqa: E402
from app.modules.backup.schemas import (  # noqa: E402
    FORMAT_NAME,
    SUPPORTED_FORMAT_VERSION,
)

# Модели импортируются, чтобы таблицы попали в Base.metadata: по метаданным
# считается заполненность базы и поднимаются последовательности
from app.models import case as case_models  # noqa: E402,F401
from app.modules.auth import models as auth_models  # noqa: E402,F401
from app.modules.auth.models import DEFAULT_MARKER_COLOR  # noqa: E402
from app.modules.settings import models as settings_models  # noqa: E402,F401
from app.modules.tasks import models as tasks_models  # noqa: E402,F401
from app.modules.templates_db import models as templates_db_models  # noqa: E402,F401

# Имя файла базы прежних версий портала (рядом с проектом)
DEFAULT_SQLITE = "portal.db"

# Разделы переноса в порядке зависимостей: сотрудники раньше карточек
SECTIONS_ORDER = (
    "users",
    "inheritance",
    "card_templates",
    "templates_db",
    "tasks",
    "contacts",
)


class MigrationError(RuntimeError):
    """Ошибка переноса: текст показывается в консоли как есть."""


# ── Разбор значений SQLite ────────────────────────────────────────────────────


def _utc_stamp() -> str:
    """Время сборки «копии» для огибающей: UTC без пояса, ISO, до секунд."""
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def _text(value: Any) -> str | None:
    """Текст из SQLite: пустая строка — это «значения нет» (``NULL``)."""
    if value is None:
        return None
    text = str(value)
    return text if text.strip() else None


def _int(value: Any, default: int | None = None) -> int | None:
    """Целое из SQLite: пустая строка и ``NULL`` дают значение по умолчанию."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    return int(value)


def _bool(value: Any, default: bool = False) -> bool:
    """Логическое из SQLite: там это 0/1, реже строка «1» или «true»."""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "да"}
    return bool(value)


def _iso(value: Any) -> str | None:
    """Дата и время строкой ISO: ``datetime.fromisoformat`` понимает формат SQLite.

    SQLite пишет время как «2026-10-31 14:05:00» (пробел вместо ``T``) —
    обе формы читаются при восстановлении, поэтому строка не переписывается.
    """
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _json(value: Any, expected: type, default: Any, where: str) -> Any:
    """JSON-колонка SQLite: текст JSON → список или словарь Python.

    В SQLite JSON лежит текстом, в PostgreSQL это тип JSON: восстановление
    ждёт уже разобранный объект (см. ``app/modules/backup/sections.py``).
    """
    if value is None:
        return default
    text = str(value).strip()
    if not text:
        return default
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise MigrationError(f"{where}: поле JSON повреждено — {exc}") from exc
    if not isinstance(parsed, expected):
        raise MigrationError(
            f"{where}: поле JSON не того вида — ожидался {expected.__name__}"
        )
    return parsed


# ── Чтение SQLite ─────────────────────────────────────────────────────────────


def _table_exists(con: sqlite3.Connection, name: str) -> bool:
    """Есть ли таблица в файле SQLite (старые базы могли её не иметь)."""
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone()
    return row is not None


def _rows(
    con: sqlite3.Connection, name: str, *, order_by: str = "id"
) -> list[dict[str, Any]]:
    """Строки таблицы SQLite как словари «колонка → значение».

    Порядок — по ``id``, чтобы файл копии был одинаковым при повторном
    прогоне. У ассоциативной таблицы ``block_tags`` колонки ``id`` нет,
    поэтому порядок задаётся её собственными колонками.
    """
    if not _table_exists(con, name):
        return []
    cursor = con.execute(f'SELECT * FROM "{name}" ORDER BY {order_by}')
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _users(con: sqlite3.Connection) -> list[dict[str, Any]]:
    """Сотрудники: хеш и открытый пароль переносятся как есть (вход не меняется)."""
    rows: list[dict[str, Any]] = []
    for row in _rows(con, "users"):
        rows.append(
            {
                "id": _int(row.get("id")),
                "full_name": row.get("full_name"),
                "name_key": _text(row.get("name_key")),
                "hashed_password": _text(row.get("hashed_password")),
                "password_plain": _text(row.get("password_plain")),
                "marker_color": _text(row.get("marker_color")) or DEFAULT_MARKER_COLOR,
                "role": _text(row.get("role")) or "user",
                "is_active": _bool(row.get("is_active"), default=True),
                "created_at": _iso(row.get("created_at")),
            }
        )
    return rows


def _inheritance(con: sqlite3.Connection) -> list[dict[str, Any]]:
    """Справочник «вид имущества — региональный тариф»."""
    return [
        {
            "id": _int(row.get("id")),
            "asset_type": row.get("asset_type"),
            "rate": _int(row.get("rate"), default=0),
        }
        for row in _rows(con, "inheritance_tariffs")
    ]


def _card_templates(con: sqlite3.Connection) -> list[dict[str, Any]]:
    """Шаблоны карточек «Задачи»: название и пункты проверки по порядку."""
    return [
        {
            "id": _int(row.get("id")),
            "title": row.get("title"),
            "checks": _json(
                row.get("checks"),
                list,
                [],
                f"card_templates.id={row.get('id')}",
            ),
            "created_at": _iso(row.get("created_at")),
        }
        for row in _rows(con, "card_templates")
    ]


def _templates_db(con: sqlite3.Connection) -> dict[str, Any]:
    """База знаний: разделы, теги, заготовки и связи «заготовка — тег»."""
    sections = [
        {
            "id": _int(row.get("id")),
            "name": row.get("name"),
            "description": _text(row.get("description")),
            "sort_order": _int(row.get("sort_order"), default=0),
            "created_at": _iso(row.get("created_at")),
        }
        for row in _rows(con, "sections")
    ]
    tags = [
        {"id": _int(row.get("id")), "name": row.get("name")}
        for row in _rows(con, "tags")
    ]
    blocks = [
        {
            "id": _int(row.get("id")),
            "section_id": _int(row.get("section_id")),
            "title": row.get("title"),
            "body": _text(row.get("body")) or "",
            "created_by": _int(row.get("created_by")),
            "created_at": _iso(row.get("created_at")),
            "updated_at": _iso(row.get("updated_at")),
        }
        for row in _rows(con, "template_blocks")
    ]
    links = [
        {"block_id": _int(row.get("block_id")), "tag_id": _int(row.get("tag_id"))}
        for row in _rows(con, "block_tags", order_by="block_id, tag_id")
    ]
    return {
        "sections": sections,
        "tags": tags,
        "blocks": blocks,
        "block_tags": links,
    }


def _tasks(con: sqlite3.Connection) -> list[dict[str, Any]]:
    """Карточки доски вместе с корзиной и местом в столбце."""
    rows: list[dict[str, Any]] = []
    for row in _rows(con, "tasks"):
        rows.append(
            {
                "id": _int(row.get("id")),
                "title": row.get("title"),
                "contact": _text(row.get("contact")),
                "due_date": _iso(row.get("due_date")),
                "description": _text(row.get("description")),
                "assignee_id": _int(row.get("assignee_id")),
                "card_type": _text(row.get("card_type")) or "other",
                "status": _text(row.get("status")) or "queue",
                "checklist": _json(
                    row.get("checklist"),
                    dict,
                    {},
                    f"tasks.id={row.get('id')}",
                ),
                "created_by": _int(row.get("created_by")),
                "created_at": _iso(row.get("created_at")),
                "updated_at": _iso(row.get("updated_at")),
                "deleted_at": _iso(row.get("deleted_at")),
                "position": _int(row.get("position"), default=0),
            }
        )
    return rows


def _contacts(con: sqlite3.Connection) -> list[dict[str, Any]]:
    """Справочник контактов конторы."""
    return [
        {
            "id": _int(row.get("id")),
            "name": row.get("name"),
            "phone": _text(row.get("phone")),
            "email": _text(row.get("email")),
        }
        for row in _rows(con, "contacts")
    ]


def _count_records(payload: Any) -> int:
    """Число записей раздела: у плоского — строки, у составного — сумма списков."""
    if not isinstance(payload, dict):
        return 0
    if isinstance(payload.get("rows"), list):
        return len(payload["rows"])
    return sum(len(value) for value in payload.values() if isinstance(value, list))


def read_sqlite(path: Path) -> dict[str, Any]:
    """Собирает файл «резервной копии» из данных SQLite (в памяти, без записи)."""
    if not path.is_file():
        raise MigrationError(f"Файл SQLite не найден: {path}")
    # mode=ro: файл открывается только на чтение — испортить архив нечем
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        sections: dict[str, Any] = {
            "users": {"rows": _users(con)},
            "inheritance": {"rows": _inheritance(con)},
            "card_templates": {"rows": _card_templates(con)},
            "templates_db": _templates_db(con),
            "tasks": {"rows": _tasks(con)},
            "contacts": {"rows": _contacts(con)},
        }
    finally:
        con.close()

    return {
        "format": FORMAT_NAME,
        "format_version": SUPPORTED_FORMAT_VERSION,
        "created_at": _utc_stamp(),
        "app_commit": None,
        "counts": {key: _count_records(sections[key]) for key in SECTIONS_ORDER},
        "sections": sections,
    }


# ── Запись в PostgreSQL ───────────────────────────────────────────────────────


async def _target_counts() -> dict[str, int]:
    """Сколько строк уже лежит в таблицах портала (по метаданным моделей)."""
    counts: dict[str, int] = {}
    async with async_session_maker() as session:
        for table in Base.metadata.sorted_tables:
            total = await session.scalar(select(func.count()).select_from(table))
            counts[table.fullname] = int(total or 0)
    return counts


async def migrate(sqlite_path: Path, *, force: bool) -> int:
    """Переносит данные SQLite в PostgreSQL; возвращает код выхода процесса."""
    backup = read_sqlite(sqlite_path)

    print(f"Источник: {sqlite_path}")
    for key in SECTIONS_ORDER:
        print(f"  {key}: {backup['counts'][key]}")

    # Схему создают миграции — так же, как при старте портала
    await run_in_threadpool(upgrade_postgres_schema)

    filled = {name: total for name, total in (await _target_counts()).items() if total}
    if filled and not force:
        details = ", ".join(f"{name}={total}" for name, total in filled.items())
        print(
            "В PostgreSQL уже есть данные — перенос отменён, база не тронута.\n"
            f"  {details}\n"
            "Восстановление работает в режиме «заменить всё»: данные будут "
            "перезаписаны. Если это и нужно — запустите с флагом --force."
        )
        await engine.dispose()
        return 1

    # Проверка формата и состава разделов — та же, что у файла копии
    checked = backup_service.load(backup_service.dumps(backup))

    async with async_session_maker() as session:
        report = await backup_service.restore_backup(session, checked)

    await engine.dispose()

    print("Перенесено в PostgreSQL:")
    for key, total in report.counts.items():
        print(f"  {key}: {total}")
    for warning in report.warnings:
        print(f"  внимание: {warning}")
    print("Готово. Вход в портал — теми же именами и паролями, что и раньше.")
    return 0


def _sqlite_arg(value: str) -> Path:
    """Путь к файлу SQLite из аргументов командной строки."""
    return Path(value).expanduser().resolve()


def main() -> int:
    """Разбирает аргументы командной строки и запускает перенос."""
    parser = argparse.ArgumentParser(
        description="Перенос данных портала из SQLite (portal.db) в PostgreSQL",
    )
    parser.add_argument(
        "--sqlite",
        type=_sqlite_arg,
        default=Path(DEFAULT_SQLITE).resolve(),
        help=f"файл базы SQLite (по умолчанию: {DEFAULT_SQLITE} в папке проекта)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="только посчитать строки в SQLite, в PostgreSQL ничего не писать",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="переносить, даже если в PostgreSQL уже есть данные (они будут заменены)",
    )
    args = parser.parse_args()

    try:
        if args.dry_run:
            backup = read_sqlite(args.sqlite)
            print(f"Источник: {args.sqlite}")
            for key in SECTIONS_ORDER:
                print(f"  {key}: {backup['counts'][key]}")
            print("Проверка выполнена, перенос не запускался (--dry-run).")
            return 0
        return asyncio.run(migrate(args.sqlite, force=args.force))
    except MigrationError as exc:
        print(f"Ошибка: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
