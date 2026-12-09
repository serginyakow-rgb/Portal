"""Удаление дел, перенесённых из базы Access с испорченной кодировкой.

До исправления ``reader.py`` экспорт читал текст базы windows-1251 как latin-1:
ФИО, орган акта, место рождения и адрес наследодателя попадали в реестр в виде
«×îïîâäà Âèòàëèé Ìèõàéëîâè÷». Такие дела нужно удалить и перенести заново —
уже с правильным текстом.

Признак испорченной строки: в ней нет символов вне latin-1, но обратное
преобразование latin-1 → cp1251 даёт кириллицу. Обычный русский текст
(UTF-8) и латиница с цифрами этому признаку не отвечают.

Перед удалением записи сохраняются в JSON в папке ``backups``: ошибочный
перенос можно посмотреть или вернуть вручную.

Запуск из корня проекта:

    python scripts/drop_mojibake_cases.py            # только показать (dry-run)
    python scripts/drop_mojibake_cases.py --delete   # удалить (с резервной копией)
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

# Кодировки текста базы Access — те же, что в modules/inheritance_export/reader.py
ACCESS_CHARSET = "cp1251"
PARSER_FALLBACK_CHARSET = "latin-1"

# Куда складывается резервная копия удаляемых дел
BACKUP_DIR = Path("backups")

# Текстовые поля дела: любое испорченное поле — повод перенести дело заново
TEXT_FIELDS: tuple[str, ...] = (
    "case_number",
    "deceased_last_name",
    "deceased_first_name",
    "deceased_middle_name",
    "deceased_birth_place",
    "death_act_number",
    "death_act_authority",
    "deceased_last_address",
    "note",
)

# Диапазон букв кириллицы: по ним видно, что строка была русским текстом
CYRILLIC_START = "\u0400"
CYRILLIC_END = "\u04ff"


def _has_cyrillic(text: str) -> bool:
    """Есть ли в строке хотя бы одна буква кириллицы."""
    return any(CYRILLIC_START <= char <= CYRILLIC_END for char in text)


def is_mojibake(value: str | None) -> bool:
    """Похожа ли строка на cp1251, прочитанный как latin-1.

    ``None``, пустая строка, чистая латиница и нормальная кириллица дают
    ``False``: первое и второе не перекодируются, последнее не кодируется
    в latin-1 вовсе.
    """
    if not value or value.isascii():
        return False
    try:
        raw = value.encode(PARSER_FALLBACK_CHARSET)
    except UnicodeEncodeError:
        return False
    try:
        fixed = raw.decode(ACCESS_CHARSET)
    except UnicodeDecodeError:
        return False
    return _has_cyrillic(fixed)


def broken_fields(case: Case) -> list[str]:
    """Поля дела с испорченной кодировкой (пустой список — дело в порядке)."""
    return [name for name in TEXT_FIELDS if is_mojibake(getattr(case, name, None))]


def _case_row(case: Case) -> dict[str, Any]:
    """Все поля дела одной строкой — для резервной копии перед удалением."""
    return {
        column.name: getattr(case, column.name) for column in Case.__table__.columns
    }


def save_backup(rows: list[dict[str, Any]]) -> Path:
    """Сохраняет удаляемые дела в JSON; возвращает путь к резервной копии."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = BACKUP_DIR / f"cases-mojibake-{stamp}.json"
    path.write_text(
        json.dumps(
            {
                "reason": "экспорт из базы Access: cp1251 прочитан как latin-1",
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


async def drop(delete_rows: bool) -> int:
    """Находит и (по флагу) удаляет дела с испорченной кодировкой."""
    # Схема могла отставать от моделей: без upgrade выборка упала бы на столбцах
    await run_in_threadpool(upgrade_postgres_schema)

    async with async_session_maker() as session:
        cases = list(await session.scalars(select(Case).order_by(Case.case_number)))
        print(f"Всего дел в реестре: {len(cases)}")

        broken: list[tuple[Case, list[str]]] = []
        for case in cases:
            fields = broken_fields(case)
            if fields:
                broken.append((case, fields))

        print(f"Дела с испорченной кодировкой: {len(broken)}")
        for case, fields in broken:
            # Номер дела — латиница и цифры, печатается без искажений
            print(f"  {case.case_number}: {', '.join(fields)}")

        if not broken or not delete_rows:
            if broken:
                print("Режим проверки: ничего не удалено (для удаления — --delete).")
            await engine.dispose()
            return 0

        backup = save_backup([_case_row(case) for case, _ in broken])
        print(f"Резервная копия: {backup}")

        ids = [case.id for case, _ in broken]
        await session.execute(delete(Case).where(Case.id.in_(ids)))
        await session.commit()

    print(f"Удалено дел: {len(ids)}. Перенесите их заново кнопкой «Импорт».")
    await engine.dispose()
    return 0


def main() -> int:
    """Разбирает аргументы командной строки и запускает поиск или удаление."""
    parser = argparse.ArgumentParser(
        description="Дела, перенесённые из базы Access с испорченной кодировкой",
    )
    parser.add_argument(
        "--delete",
        action="store_true",
        help="удалить найденные дела (по умолчанию только показать)",
    )
    args = parser.parse_args()
    print("Проверка кодировки перенесённых дел:")
    return asyncio.run(drop(args.delete))


if __name__ == "__main__":
    raise SystemExit(main())
