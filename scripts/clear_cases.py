"""Удаление всех дел из реестра перед повторным переносом из базы Access.

Нужен, когда реестр заполнен данными, которые надо получить заново: например,
после исправления чтения базы, смены файла `.mdb` или ошибочного переноса.
Перед удалением все записи сохраняются в JSON в папке ``backups``, поэтому
очистку можно отменить вручную.

Запуск из корня проекта:

    python scripts/clear_cases.py            # только показать (dry-run)
    python scripts/clear_cases.py --delete   # удалить все дела (с резервной копией)

После очистки откройте портал и нажмите «Экспорт» за нужный год: дела будут
перенесены заново, уже с исправленным чтением кодировки.
"""
import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

# Корень проекта в sys.path, чтобы скрипт запускался из любой папки
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import delete, select  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402

from app.core.database import (  # noqa: E402
    async_session_maker,
    engine,
    upgrade_postgres_schema,
)
from app.models.case import Case  # noqa: E402

# Куда складывается резервная копия удаляемых дел
BACKUP_DIR = Path("backups")


def _case_row(case: Case) -> dict[str, Any]:
    """Все поля дела одной строкой — для резервной копии перед удалением."""
    return {
        column.name: getattr(case, column.name) for column in Case.__table__.columns
    }


def save_backup(rows: list[dict[str, Any]]) -> Path:
    """Сохраняет удаляемые дела в JSON; возвращает путь к резервной копии."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = BACKUP_DIR / f"cases-all-{stamp}.json"
    path.write_text(
        json.dumps(
            {
                "reason": "очистка реестра перед повторным экспортом из базы Access",
                "created_at": datetime.now().replace(microsecond=0).isoformat(),
                "cases": rows,
            },
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    return path


async def clear(delete_rows: bool) -> int:
    """Показывает число дел в реестре и (по флагу) удаляет их все."""
    # Схема могла отставать от моделей: без upgrade выборка упала бы на столбцах
    await run_in_threadpool(upgrade_postgres_schema)

    async with async_session_maker() as session:
        cases = list(await session.scalars(select(Case).order_by(Case.case_number)))
        print(f"Всего дел в реестре: {len(cases)}")

        if not cases:
            print("Реестр уже пуст — удалять нечего.")
            await engine.dispose()
            return 0

        if not delete_rows:
            print("Режим проверки: ничего не удалено (для удаления — --delete).")
            await engine.dispose()
            return 0

        backup = save_backup([_case_row(case) for case in cases])
        print(f"Резервная копия: {backup}")

    async with async_session_maker() as session:
        result = await session.execute(delete(Case))
        await session.commit()
        removed = result.rowcount or 0

    print(f"Удалено дел: {removed}. Нажмите «Экспорт» за нужный год.")
    await engine.dispose()
    return 0


def main() -> int:
    """Разбирает аргументы командной строки и запускает проверку или удаление."""
    parser = argparse.ArgumentParser(
        description="Очистка реестра наследственных дел перед повторным экспортом",
    )
    parser.add_argument(
        "--delete",
        action="store_true",
        help="удалить все дела (по умолчанию только показать)",
    )
    args = parser.parse_args()
    print("Очистка реестра наследственных дел:")
    return asyncio.run(clear(args.delete))


if __name__ == "__main__":
    raise SystemExit(main())
