"""Демонстрационные наследственные дела для проверки реестра /cases/.

Скрипт идемпотентен: дело с уже занятым номером пропускается, поэтому его
можно запускать повторно — реестр не засорится дублями. --dry-run только
показывает, что было бы создано.

Данные вымышленные: они повторяют набор из макета реестра, чтобы панель
фильтров и сортировка проверялись на живых строках (есть открытые дела,
оконченное и переданное).

Запуск из корня проекта: python scripts/seed_cases.py [--dry-run]
"""
import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any

# Корень проекта в sys.path, чтобы скрипт запускался из любой папки
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from starlette.concurrency import run_in_threadpool  # noqa: E402

from app.core.database import (  # noqa: E402
    async_session_maker,
    engine,
    upgrade_postgres_schema,
)
from app.repositories import case_repository  # noqa: E402
from app.schemas.case import CaseCreate  # noqa: E402
from app.services import case_service  # noqa: E402

# Набор демонстрационных дел: номер, наследодатель, даты и статусы.
# Последние два дела показывают остальные состояния реестра: оконченное
# (opened_flag=False + дата окончания) и переданное (is_transferred=True).
DEMO_CASES: tuple[dict[str, Any], ...] = (
    {
        "case_number": "44140397-241/2026",
        "deceased_last_name": "Романова",
        "deceased_first_name": "Надежда",
        "deceased_middle_name": "Михайловна",
        "deceased_birth_date": "1952-03-17",
        "deceased_death_date": "2026-09-03",
        "case_start_date": "2026-12-08",
    },
    {
        "case_number": "44138252-240/2026",
        "deceased_last_name": "Васильев",
        "deceased_first_name": "Владимир",
        "deceased_middle_name": "Вячеславович",
        "deceased_birth_date": "1960-02-12",
        "deceased_death_date": "2026-12-01",
        "case_start_date": "2026-12-08",
    },
    {
        "case_number": "44120090-239/2026",
        "deceased_last_name": "Миронова",
        "deceased_first_name": "Тамара",
        "deceased_middle_name": "Ивановна",
        "deceased_birth_date": "1937-12-26",
        "deceased_death_date": "2026-12-02",
        "case_start_date": "2026-12-04",
    },
    {
        "case_number": "44118702-238/2026",
        "deceased_last_name": "Кузьмина",
        "deceased_first_name": "Раиса",
        "deceased_middle_name": "Александровна",
        "deceased_birth_date": "1953-08-10",
        "deceased_death_date": "2026-12-02",
        "case_start_date": "2026-12-04",
    },
    {
        "case_number": "44092162-237/2026",
        "deceased_last_name": "Билалов",
        "deceased_first_name": "Артур",
        "deceased_middle_name": "Радикович",
        "deceased_birth_date": "1986-06-08",
        "deceased_death_date": "2025-03-03",
        "case_start_date": "2026-12-01",
    },
    {
        "case_number": "44091831-236/2026",
        "deceased_last_name": "Билалова",
        "deceased_first_name": "Альмира",
        "deceased_middle_name": "Тимурбулатовна",
        "deceased_birth_date": "1985-07-04",
        "deceased_death_date": "2025-02-03",
        "case_start_date": "2026-12-01",
    },
    {
        "case_number": "44090870-235/2026",
        "deceased_last_name": "Комлев",
        "deceased_first_name": "Александр",
        "deceased_middle_name": "Викторович",
        "deceased_birth_date": "1992-10-21",
        "deceased_death_date": "2025-12-21",
        "case_start_date": "2026-12-01",
        "is_transferred": True,
    },
    {
        "case_number": "44085020-234/2026",
        "deceased_last_name": "Иванов",
        "deceased_first_name": "Юрий",
        "deceased_middle_name": "Николаевич",
        "deceased_birth_date": "1954-08-02",
        "deceased_death_date": "2026-10-17",
        "case_start_date": "2026-12-01",
        "case_end_date": "2026-12-05",
        "opened_flag": False,
    },
)


async def seed(dry_run: bool) -> int:
    """Добавляет демонстрационные дела; возвращает код выхода процесса."""
    # Новые колонки (дата окончания, передача) появляются миграцией 0003:
    # без upgrade head выборка по делу упала бы на отсутствующем столбце
    await run_in_threadpool(upgrade_postgres_schema)

    created = skipped = 0
    async with async_session_maker() as session:
        for raw in DEMO_CASES:
            data = CaseCreate(**raw)
            existing = await case_repository.get_case_by_number(
                session, data.case_number
            )
            if existing is not None:
                skipped += 1
                print(f"  = {data.case_number}: уже есть (id={existing.id}) — пропуск")
                continue
            if dry_run:
                created += 1
                print(f"  + {data.case_number}: будет создано (dry-run)")
                continue
            case = await case_service.create_case(session, data)
            created += 1
            print(f"  + {data.case_number}: создано (id={case.id})")

    await engine.dispose()
    action = "к созданию" if dry_run else "создано"
    print(f"Итого: {action} — {created}, пропущено — {skipped}.")
    return 0


def main() -> int:
    """Разбирает аргументы командной строки и запускает наполнение реестра."""
    parser = argparse.ArgumentParser(
        description="Демонстрационные наследственные дела для реестра /cases/",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="только показать, какие дела были бы созданы",
    )
    args = parser.parse_args()
    print("Демонстрационные дела реестра:")
    return asyncio.run(seed(args.dry_run))


if __name__ == "__main__":
    raise SystemExit(main())
