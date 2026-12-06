"""Перенос данных портала из SQLite (portal.db) в PostgreSQL.

Порядок работы:

1. Схему PostgreSQL создаёт Alembic: ``python -m alembic upgrade head``.
2. Исходник читается синхронным движком SQLite (встроенный ``sqlite3``,
   новых зависимостей не нужно); приёмник — PostgreSQL из ``DATABASE_URL``.
3. Строки вставляются ``INSERT … ON CONFLICT DO NOTHING``: повторный запуск
   ничего не дублирует и дописывает только недостающие строки.
4. После вставки ``sync_sequences`` поднимает последовательности до MAX(id):
   строки пришли с явными id, а счётчики сами не растут.

Запуск::

    python -m alembic upgrade head
    python scripts/migrate_sqlite_to_pg.py --dry-run
    python scripts/migrate_sqlite_to_pg.py
"""
import argparse
import asyncio
import sys
from pathlib import Path

# Корень проекта в sys.path, чтобы скрипт запускался из любой папки
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, func, select  # noqa: E402
from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402
from sqlalchemy.exc import ProgrammingError  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from app.core.database import async_session_maker, engine, sync_sequences  # noqa: E402
from app.db.base import Base  # noqa: E402

# Модели импортируются ради регистрации таблиц в Base.metadata
from app.modules.auth import models as auth_models  # noqa: E402,F401
from app.modules.settings import models as settings_models  # noqa: E402,F401
from app.modules.tasks import models as tasks_models  # noqa: E402,F401
from app.modules.templates_db import models as templates_db_models  # noqa: E402,F401

# Порядок вставки: родители раньше детей, иначе PostgreSQL отвергнет внешние ключи
TABLE_ORDER = (
    "users",
    "inheritance_tariffs",
    "card_templates",
    "sections",
    "tags",
    "template_blocks",
    "block_tags",
    "tasks",
    "contacts",
)
BATCH_SIZE = 500


def _read_table(source_conn, table) -> list[dict]:
    """Читает таблицу SQLite в список словарей (JSON и даты уже разобраны)."""
    result = source_conn.execute(select(table))
    return [dict(row._mapping) for row in result]


async def _insert_rows(session: AsyncSession, table, rows: list[dict]) -> None:
    """Вставляет строки порциями; уже занятые ключи пропускает."""
    key_columns = [column.name for column in table.primary_key.columns]
    for start in range(0, len(rows), BATCH_SIZE):
        chunk = rows[start : start + BATCH_SIZE]
        await session.execute(
            pg_insert(table).on_conflict_do_nothing(index_elements=key_columns),
            chunk,
        )


async def _count(session: AsyncSession, table) -> int:
    """Число строк таблицы в приёмнике."""
    return int(await session.scalar(select(func.count()).select_from(table)) or 0)


async def migrate(source_path: Path, *, dry_run: bool) -> int:
    """Переносит все таблицы портала; возвращает код выхода процесса."""
    if engine.url.get_backend_name() != "postgresql":
        print("Ошибка: DATABASE_URL в .env не указывает на PostgreSQL.")
        print("Перенос нужен только серверной базе; desktop работает на SQLite.")
        return 1
    if not source_path.is_file():
        print(f"Ошибка: файл SQLite не найден: {source_path}")
        return 1

    # Синхронный движок только для чтения исходного файла: глобальным он не
    # становится, поэтому правило «один движок в приложении» не нарушено
    source = create_engine(f"sqlite:///{source_path.as_posix()}")
    try:
        with source.connect() as source_conn:
            data = {
                name: _read_table(source_conn, Base.metadata.tables[name])
                for name in TABLE_ORDER
            }
    finally:
        source.dispose()

    async with async_session_maker() as session:
        for name in TABLE_ORDER:
            table = Base.metadata.tables[name]
            rows = data[name]
            # Счёт и вставка — в одной транзакции на таблицу: SELECT сам
            # открывает транзакцию в AsyncSession, и отдельный begin() упал бы
            # на «A transaction is already begun on this Session»
            try:
                async with session.begin():
                    before = await _count(session, table)
                    if not dry_run:
                        await _insert_rows(session, table, rows)
            except ProgrammingError:
                print(
                    f"Ошибка: таблицы {name} в PostgreSQL нет — "
                    "сначала выполните: python -m alembic upgrade head"
                )
                return 1
            if dry_run:
                print(f"{name}: в SQLite {len(rows)}, в PostgreSQL уже {before}")
                continue
            async with session.begin():
                after = await _count(session, table)
            print(
                f"{name}: в SQLite {len(rows)}, было {before}, стало {after} "
                f"(добавлено {after - before})"
            )
        if not dry_run:
            async with session.begin():
                await sync_sequences(session)
            print("Последовательности PostgreSQL подняты до MAX(id).")
    return 0


def main() -> int:
    """Разбирает аргументы командной строки и запускает перенос."""
    parser = argparse.ArgumentParser(
        description="Перенос данных портала из SQLite в PostgreSQL",
    )
    parser.add_argument(
        "--source",
        default="portal.db",
        help="файл SQLite-базы портала (по умолчанию portal.db)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="только показать, сколько строк перенесётся",
    )
    args = parser.parse_args()
    return asyncio.run(migrate(Path(args.source), dry_run=args.dry_run))


if __name__ == "__main__":
    raise SystemExit(main())
