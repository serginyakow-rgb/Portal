"""Перенос карточек «Базы знаний» и «Задач» из старой базы SQLite в PostgreSQL.

Прежние версии портала хранили данные в файле ``portal.db`` (SQLite). Основную
часть данных переносит ``scripts/migrate_sqlite_to_pg.py``, но он работает в
режиме «заменить всё»: база должна быть пустой. Этот скрипт дописывает в уже
рабочую базу только то, чего в ней ещё нет:

* «База знаний» — разделы, заготовки и теги перенесённых заготовок;
* «Задачи» — карточки доски (корзина старой базы — по флагу ``--trash``).

Правила переноса:

* SQLite читается только на чтение (``sqlite3``, ``mode=ro``): ``portal.db``
  остаётся архивом и не меняется;
* в PostgreSQL выполняется только INSERT, всё — одной транзакцией: ни одна
  существующая строка не удаляется и не перезаписывается;
* карточка, которая уже есть в портале, пропускается: заготовка сравнивается
  по разделу, заголовку и тексту, задача — по заголовку, контакту и сроку
  (пробелы и регистр значения не имеют). Заголовок совпал, а остальное нет —
  карточка переносится и попадает в отчёт как «похожая».

Порядок работы:

    python scripts/import_sqlite_cards.py                 # только отчёт (dry-run)
    python scripts/import_sqlite_cards.py --apply         # перенести
    python scripts/import_sqlite_cards.py --apply --trash # вместе с корзиной
"""
import argparse
import asyncio
import json
import sqlite3
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

# Корень проекта в sys.path, чтобы скрипт запускался из любой папки
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, insert, select  # noqa: E402

from app.core.database import async_session_maker, engine  # noqa: E402
from app.modules.auth.models import User  # noqa: E402
from app.modules.auth.schemas import name_key  # noqa: E402
from app.modules.settings.models import CardTemplate  # noqa: E402
from app.modules.tasks.models import Task  # noqa: E402
from app.modules.templates_db.models import (  # noqa: E402
    Section,
    Tag,
    TemplateBlock,
    block_tags,
)

# Имя файла базы прежних версий портала (рядом с проектом)
DEFAULT_SQLITE = "portal.db"

# Столбцы доски «Задач» в порядке показа; неизвестный статус считаем «На очереди»
TASK_STATUSES = ("queue", "in_progress", "review", "done")

# Соответствие типов карточек «Задач»: id шаблона старой базы → id шаблона
# действующей. Номера не совпадают: в портале шаблоны перенумерованы и часть
# названий изменена, поэтому пары заданы по смыслу шаблона — по названию и
# пунктам чек-листа:
#   1 «…с несовершеннолетними (ОНФ)»        → 1 (то же название)
#   2 «…купли-продажи доли (ОНФ)»           → 2 (то же название)
#   3 «Договор дарения (ОНФ)»               → 3 «Договор дарения»
#   4 «Свидетельство о праве на наследство» → 5 «Выдача свидетельства…»
#   5 «Согласие супруга»                    → 6 «Согласие»
#   6 «Соглашение об определении долей…»    → 4 «Соглашение о выделении долей…»
CARD_TYPE_MAP: dict[str, str] = {
    "1": "1",
    "2": "2",
    "3": "3",
    "4": "5",
    "5": "6",
    "6": "4",
}


class TransferError(RuntimeError):
    """Ошибка переноса: текст показывается в консоли как есть."""


# ── Значения для сравнения и разбора полей SQLite ────────────────────────────


def _utc_now() -> datetime:
    """Текущее время UTC без пояса: в том же виде, что даты в БД."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _norm(value: Any) -> str:
    """Текст для сравнения: пробелы схлопнуты, регистр не важен."""
    if value is None:
        return ""
    return name_key(str(value))


def _norm_body(value: Any) -> str:
    """Тело заготовки для сравнения: пробелы и переносы строк приведены к виду."""
    text = "" if value is None else str(value)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [" ".join(line.split()) for line in text.split("\n")]
    return "\n".join(lines).strip().casefold()


def _clean_line(value: Any) -> str | None:
    """Однострочный текст: пробелы схлопнуты, пустое значение — ``None``."""
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text or None


def _text(value: Any) -> str | None:
    """Многострочный текст: снимаются только пробелы по краям."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _dt(value: Any) -> datetime | None:
    """Дата и время из SQLite: строка ISO — с пробелом или ``T``, с долями секунд."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _date(value: Any) -> date | None:
    """Дата из SQLite: ``2026-11-26`` (время, если оно есть, отбрасывается)."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _checklist(value: Any) -> dict[str, bool]:
    """Чек-лист карточки из SQLite: текст JSON → словарь «пункт: отмечен»."""
    if value is None:
        return {}
    text = str(value).strip()
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(name): bool(flag) for name, flag in parsed.items()}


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
    """Строки таблицы SQLite как словари «колонка → значение» по порядку ``id``."""
    if not _table_exists(con, name):
        return []
    cursor = con.execute(f'SELECT * FROM "{name}" ORDER BY {order_by}')
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def read_sqlite(path: Path) -> dict[str, Any]:
    """Читает старую базу SQLite (только на чтение) в обычные словари."""
    if not path.is_file():
        raise TransferError(f"Файл SQLite не найден: {path}")
    # mode=ro: файл открывается только на чтение — испортить архив нечем
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        # Сотрудники: старый id → ФИО, по нему ищется сотрудник портала
        users = {
            int(row["id"]): (_clean_line(row.get("full_name")) or "", _norm(row.get("full_name")))
            for row in _rows(con, "users")
        }
        # Типы карточек старой базы: id шаблона строкой → название
        card_templates = {
            str(row["id"]): (_clean_line(row.get("title")) or "")
            for row in _rows(con, "card_templates")
        }
        sections = [
            {
                "id": int(row["id"]),
                "name": _clean_line(row.get("name")) or "",
                "description": _text(row.get("description")),
                "sort_order": int(row.get("sort_order") or 0),
                "created_at": _dt(row.get("created_at")),
            }
            for row in _rows(con, "sections")
        ]
        # Теги: старый id → имя в нижнем регистре (так теги хранит портал)
        tags = {
            int(row["id"]): _norm(row.get("name"))
            for row in _rows(con, "tags")
            if _norm(row.get("name"))
        }
        blocks = [
            {
                "id": int(row["id"]),
                "section_id": int(row["section_id"]),
                "title": _clean_line(row.get("title")) or "",
                "body": _text(row.get("body")) or "",
                "created_by": int(row["created_by"]) if row.get("created_by") else None,
                "created_at": _dt(row.get("created_at")),
                "updated_at": _dt(row.get("updated_at")),
            }
            for row in _rows(con, "template_blocks")
        ]
        # Связи «заготовка — тег»: старый id заготовки → список старых id тегов
        links: dict[int, list[int]] = {}
        for row in _rows(con, "block_tags", order_by="block_id, tag_id"):
            block_id = int(row["block_id"])
            links.setdefault(block_id, []).append(int(row["tag_id"]))
        tasks = [
            {
                "id": int(row["id"]),
                "title": _clean_line(row.get("title")) or "",
                "contact": _clean_line(row.get("contact")),
                "due_date": _date(row.get("due_date")),
                "description": _text(row.get("description")),
                "assignee_id": int(row["assignee_id"]) if row.get("assignee_id") else None,
                "card_type": _clean_line(row.get("card_type")) or "other",
                "status": _clean_line(row.get("status")) or "queue",
                "checklist": _checklist(row.get("checklist")),
                "created_by": int(row["created_by"]) if row.get("created_by") else None,
                "created_at": _dt(row.get("created_at")),
                "updated_at": _dt(row.get("updated_at")),
                "deleted_at": _dt(row.get("deleted_at")),
                "position": int(row.get("position") or 0),
            }
            for row in _rows(con, "tasks")
        ]
    finally:
        con.close()

    return {
        "users": users,
        "card_templates": card_templates,
        "sections": sections,
        "tags": tags,
        "blocks": blocks,
        "links": links,
        "tasks": tasks,
    }


# ── Перенос в PostgreSQL ──────────────────────────────────────────────────────


async def transfer(path: Path, *, apply: bool, with_trash: bool) -> dict[str, Any]:
    """Дописывает в PostgreSQL недостающие карточки; возвращает отчёт.

    Всё выполняется одной транзакцией: при ``apply`` она фиксируется, иначе
    откатывается (режим отчёта), поэтому база остаётся прежней.
    """
    source = read_sqlite(path)
    report: dict[str, Any] = {
        "sections_created": [],
        "sections_existing": [],
        "blocks_added": [],
        "blocks_duplicates": [],
        "blocks_similar": [],
        "blocks_repeated_titles": [],
        "blocks_orphans": [],
        "tags_created": [],
        "tags_existing": [],
        "links_added": 0,
        "tasks_added": [],
        "tasks_duplicates": [],
        "tasks_similar": [],
        "types_used": [],
        "types_unmapped": [],
        "users_unmapped": [],
        "trash_skipped": 0,
    }

    async with async_session_maker() as db:
        # ── Сотрудники: старый id → сотрудник портала с тем же ФИО ──
        pg_users = {
            name_key(user.full_name): user.id
            for user in (await db.execute(select(User))).scalars().all()
        }
        user_map: dict[int, int | None] = {}
        for old_id, (full_name, key) in source["users"].items():
            new_id = pg_users.get(key)
            user_map[old_id] = new_id
            if new_id is None:
                report["users_unmapped"].append(full_name or f"id={old_id}")

        # ── База знаний: разделы (дубль — по названию) ──
        pg_sections = {
            _norm(section.name): section
            for section in (await db.execute(select(Section))).scalars().all()
        }
        section_map: dict[int, Section] = {}
        for row in source["sections"]:
            key = _norm(row["name"])
            section = pg_sections.get(key)
            if section is None:
                section = Section(
                    name=row["name"],
                    description=row["description"],
                    sort_order=row["sort_order"],
                    created_at=row["created_at"] or _utc_now(),
                )
                db.add(section)
                await db.flush()
                pg_sections[key] = section
                report["sections_created"].append((section.id, section.name))
            else:
                report["sections_existing"].append(section.name)
            section_map[row["id"]] = section

        # ── База знаний: что уже лежит в портале ──
        section_names = {section.id: _norm(section.name) for section in pg_sections.values()}
        existing_keys: set[tuple[str, str, str]] = set()
        existing_titles: dict[tuple[str, str], list[int]] = {}
        for block in (await db.execute(select(TemplateBlock))).scalars().all():
            sec_key = section_names.get(block.section_id, "")
            title_key = _norm(block.title)
            existing_keys.add((sec_key, title_key, _norm_body(block.body)))
            existing_titles.setdefault((sec_key, title_key), []).append(block.id)

        # ── Заготовки: дубль — тот же раздел, заголовок и текст ──
        block_map: dict[int, TemplateBlock] = {}
        added_keys: set[tuple[str, str, str]] = set()
        used_tag_ids: set[int] = set()
        pending_blocks: list[tuple[TemplateBlock, str, str, list[int]]] = []
        for row in source["blocks"]:
            section = section_map.get(row["section_id"])
            if section is None:
                report["blocks_orphans"].append(row["title"])
                continue
            sec_key = _norm(section.name)
            title_key = _norm(row["title"])
            key = (sec_key, title_key, _norm_body(row["body"]))
            if key in existing_keys or key in added_keys:
                report["blocks_duplicates"].append((row["id"], section.name, row["title"]))
                continue
            block = TemplateBlock(
                section_id=section.id,
                title=row["title"],
                body=row["body"],
                created_by=user_map.get(row["created_by"]) if row["created_by"] else None,
                created_at=row["created_at"] or _utc_now(),
                updated_at=row["updated_at"] or row["created_at"] or _utc_now(),
            )
            db.add(block)
            added_keys.add(key)
            block_map[row["id"]] = block
            used_tag_ids.update(source["links"].get(row["id"], []))
            pending_blocks.append(
                (
                    block,
                    section.name,
                    title_key,
                    # копия списка: сам список ещё пополнится новым id
                    list(existing_titles.get((sec_key, title_key), [])),
                )
            )
        if pending_blocks:
            await db.flush()
        for block, section_name, title_key, same_title in pending_blocks:
            report["blocks_added"].append((block.id, section_name, block.title))
            if same_title:
                report["blocks_similar"].append((block.id, block.title, same_title))
            existing_titles.setdefault((_norm(section_name), title_key), []).append(block.id)

        # Заготовки старой базы с одинаковым заголовком: переносятся все,
        # в отчёт попадают их заголовки и судьба каждой
        by_title: dict[str, list[dict[str, Any]]] = {}
        for row in source["blocks"]:
            by_title.setdefault(_norm(row["title"]), []).append(row)
        new_ids = {old_id: block.id for old_id, block in block_map.items()}
        duplicate_ids = {item[0] for item in report["blocks_duplicates"]}
        for rows in by_title.values():
            if len(rows) < 2:
                continue
            marks: list[str] = []
            for row in rows:
                if row["id"] in new_ids:
                    marks.append(f"id={row['id']} -> id={new_ids[row['id']]}")
                elif row["id"] in duplicate_ids:
                    marks.append(f"id={row['id']} — дубль, пропущена")
                else:
                    marks.append(f"id={row['id']} — не переносилась")
            report["blocks_repeated_titles"].append((rows[0]["title"], marks))

        # ── Теги: только у перенесённых заготовок; неиспользуемые не берём ──
        pg_tags = {
            _norm(tag.name): tag
            for tag in (await db.execute(select(Tag))).scalars().all()
        }
        tag_map: dict[int, int] = {}
        new_tags: list[tuple[int, Tag]] = []
        for old_tag_id in sorted(used_tag_ids):
            name = source["tags"].get(old_tag_id)
            if not name:
                continue
            tag = pg_tags.get(name)
            if tag is None:
                tag = Tag(name=name)
                db.add(tag)
                pg_tags[name] = tag
                report["tags_created"].append(name)
                new_tags.append((old_tag_id, tag))
            else:
                tag_map[old_tag_id] = tag.id
                if name not in report["tags_existing"]:
                    report["tags_existing"].append(name)
        if new_tags:
            await db.flush()
            for old_tag_id, tag in new_tags:
                tag_map[old_tag_id] = tag.id

        # ── Связи «заготовка — тег» перенесённых заготовок ──
        link_rows: list[dict[str, int]] = []
        for old_block_id, block in block_map.items():
            for old_tag_id in source["links"].get(old_block_id, []):
                new_tag_id = tag_map.get(old_tag_id)
                if new_tag_id is not None:
                    link_rows.append({"block_id": block.id, "tag_id": new_tag_id})
        if link_rows:
            await db.execute(insert(block_tags), link_rows)
        report["links_added"] = len(link_rows)

        # ── Задачи: карточки доски (корзина старой базы — по флагу --trash) ──
        tasks: list[dict[str, Any]] = []
        for task in source["tasks"]:
            if task["deleted_at"] is not None and not with_trash:
                report["trash_skipped"] += 1
                continue
            tasks.append(task)
        tasks.sort(
            key=lambda task: (
                TASK_STATUSES.index(task["status"])
                if task["status"] in TASK_STATUSES
                else len(TASK_STATUSES),
                task["position"],
                task["id"],
            )
        )

        pg_template_ids = {
            str(template_id)
            for template_id in (await db.execute(select(CardTemplate.id))).scalars().all()
        }
        used_types: dict[str, str] = {}

        def _card_type(value: str) -> str:
            """Тип карточки портала: id шаблона старой базы переводится в новый."""
            mapped = CARD_TYPE_MAP.get(value)
            if mapped is None:
                return value
            if mapped not in pg_template_ids:
                report["types_unmapped"].append(value)
                return value
            used_types[value] = mapped
            return mapped

        # Дубль задачи — тот же заголовок, контакт и срок (статус и
        # исполнитель не важны); сверяем со всеми задачами портала, включая
        # корзину, чтобы не вернуть на доску удалённую карточку
        task_keys: dict[tuple[str, str, str], tuple[int, bool]] = {}
        pg_task_titles: dict[str, list[int]] = {}
        rows = (
            await db.execute(
                select(Task.id, Task.title, Task.contact, Task.due_date, Task.deleted_at)
            )
        ).all()
        for task_id, title, contact, due_date, deleted_at in rows:
            key = (_norm(title), _norm(contact), due_date.isoformat() if due_date else "")
            task_keys[key] = (task_id, deleted_at is not None)
            pg_task_titles.setdefault(_norm(title), []).append(task_id)

        # Новые карточки встают в конец столбца: порядок существующих не трогаем
        next_positions: dict[str, int] = {}
        for status, top in (
            await db.execute(
                select(Task.status, func.max(Task.position))
                .where(Task.deleted_at.is_(None))
                .group_by(Task.status)
            )
        ).all():
            next_positions[status] = int(top if top is not None else -1) + 1

        added_keys_tasks: set[tuple[str, str, str]] = set()
        pending_tasks: list[tuple[Task, dict[str, Any]]] = []
        for row in tasks:
            key = (
                _norm(row["title"]),
                _norm(row["contact"]),
                row["due_date"].isoformat() if row["due_date"] else "",
            )
            found = task_keys.get(key)
            if found is not None:
                pg_id, in_trash = found
                where = "в корзине портала" if in_trash else "на доске"
                report["tasks_duplicates"].append((row["id"], row["title"], pg_id, where))
                continue
            if key in added_keys_tasks:
                report["tasks_duplicates"].append((row["id"], row["title"], None, "в старой базе"))
                continue
            status = row["status"] if row["status"] in TASK_STATUSES else "queue"
            position = next_positions.get(status, 0)
            next_positions[status] = position + 1
            task = Task(
                title=row["title"],
                contact=row["contact"],
                due_date=row["due_date"],
                description=row["description"],
                assignee_id=user_map.get(row["assignee_id"]) if row["assignee_id"] else None,
                card_type=_card_type(row["card_type"]),
                status=status,
                checklist=row["checklist"],
                created_by=user_map.get(row["created_by"]) if row["created_by"] else None,
                created_at=row["created_at"] or _utc_now(),
                updated_at=row["updated_at"] or _utc_now(),
                deleted_at=row["deleted_at"],
                position=position,
            )
            db.add(task)
            added_keys_tasks.add(key)
            pending_tasks.append((task, row))
            same = pg_task_titles.get(key[0])
            if same:
                report["tasks_similar"].append((row["title"], same))
        if pending_tasks:
            await db.flush()
        for task, row in pending_tasks:
            report["tasks_added"].append(
                (task.id, task.title, task.status, task.card_type, task.deleted_at)
            )
        report["types_used"] = sorted(used_types.items())

        # Одна транзакция на весь перенос: без --apply всё откатывается
        if apply:
            await db.commit()
        else:
            await db.rollback()

    await engine.dispose()
    return report


# ── Отчёт ─────────────────────────────────────────────────────────────────────


def _print_report(
    path: Path, report: dict[str, Any], *, apply: bool, with_trash: bool
) -> None:
    """Печатает отчёт о переносе: что добавлено, что пропущено и почему."""
    print(f"Источник: {path}")
    if apply:
        print("Режим: запись в PostgreSQL")
    else:
        print("Режим: только отчёт, в PostgreSQL ничего не записано (--dry-run)")
    print()

    created_sections = report["sections_created"]
    print("База знаний:")
    print(
        f"  разделы: создано {len(created_sections)}, "
        f"уже были {len(report['sections_existing'])}"
    )
    for new_id, name in created_sections:
        print(f"    + id={new_id} «{name}»")
    tags_created = report["tags_created"]
    print(f"  теги: создано {len(tags_created)}, уже были {len(report['tags_existing'])}")
    if tags_created:
        print("    новые: " + ", ".join(tags_created))
    blocks_added = report["blocks_added"]
    print(
        f"  заготовки: перенесено {len(blocks_added)}, "
        f"пропущено дублей {len(report['blocks_duplicates'])}"
    )
    for new_id, section_name, title in blocks_added:
        print(f"    + id={new_id} [{section_name}] «{title}»")
    if report["blocks_duplicates"]:
        print("  Пропущены — уже есть в портале:")
        for old_id, section_name, title in report["blocks_duplicates"]:
            print(f"    = id={old_id} [{section_name}] «{title}»")
    if report["blocks_similar"]:
        print("  Заголовок совпал с существующей заготовкой, текст другой (перенесены):")
        for new_id, title, ids in report["blocks_similar"]:
            others = ", ".join(str(item) for item in ids)
            print(f"    ~ id={new_id} «{title}» (похожие в портале: {others})")
    if report["blocks_repeated_titles"]:
        print("  Заготовки старой базы с одинаковым заголовком:")
        for title, marks in report["blocks_repeated_titles"]:
            print(f"    * «{title}»: " + "; ".join(marks))
    if report["blocks_orphans"]:
        orphans = ", ".join(f"«{title}»" for title in report["blocks_orphans"])
        print(f"  Без раздела (не перенесены): {orphans}")
    print(f"  связи «заготовка — тег»: добавлено {report['links_added']}")
    print()

    print("Задачи:")
    if with_trash:
        print("  корзина старой базы: переносится (--trash)")
    else:
        print(f"  корзина старой базы: пропущено {report['trash_skipped']} (не переносится)")
    tasks_added = report["tasks_added"]
    print(
        f"  карточки: перенесено {len(tasks_added)}, "
        f"пропущено дублей {len(report['tasks_duplicates'])}"
    )
    for new_id, title, status, card_type, deleted_at in tasks_added:
        trash = ", корзина" if deleted_at else ""
        print(f"    + id={new_id} [{status}, тип {card_type}{trash}] «{title}»")
    if report["tasks_duplicates"]:
        print("  Пропущены — дубли:")
        for old_id, title, pg_id, where in report["tasks_duplicates"]:
            target = f"id={pg_id}" if pg_id is not None else "—"
            print(f"    = id={old_id} «{title}» -> {target} ({where})")
    if report["tasks_similar"]:
        print("  Заголовок совпал, контакт или срок другой (перенесены):")
        for title, ids in report["tasks_similar"]:
            others = ", ".join(str(item) for item in ids)
            print(f"    ~ «{title}» (похожие в портале: {others})")
    if report["types_used"]:
        pairs = ", ".join(f"{old} -> {new}" for old, new in report["types_used"])
        print(f"  Типы карточек: {pairs}")
    if report["types_unmapped"]:
        print("  Шаблоны не найдены (тип оставлен как есть): " + ", ".join(report["types_unmapped"]))
    if report["users_unmapped"]:
        print("  Сотрудники не найдены в портале: " + ", ".join(report["users_unmapped"]))
    print()
    print("Готово." if apply else "Отчёт готов, изменений в базе нет.")


# ── Запуск из командной строки ───────────────────────────────────────────────


def _sqlite_arg(value: str) -> Path:
    """Путь к файлу SQLite из аргументов командной строки."""
    return Path(value).expanduser().resolve()


def main() -> int:
    """Разбирает аргументы командной строки и запускает перенос."""
    parser = argparse.ArgumentParser(
        description=(
            "Перенос карточек «Базы знаний» и «Задач» "
            "из старой базы SQLite (portal.db) в PostgreSQL"
        ),
    )
    parser.add_argument(
        "--sqlite",
        type=_sqlite_arg,
        default=Path(DEFAULT_SQLITE).resolve(),
        help=f"файл базы SQLite (по умолчанию: {DEFAULT_SQLITE} в папке проекта)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="записать карточки в PostgreSQL (без флага — только отчёт)",
    )
    parser.add_argument(
        "--trash",
        action="store_true",
        help="перенести и карточки «Задач» из корзины старой базы",
    )
    args = parser.parse_args()
    try:
        report = asyncio.run(transfer(args.sqlite, apply=args.apply, with_trash=args.trash))
    except TransferError as exc:
        print(f"Ошибка: {exc}")
        return 1
    _print_report(args.sqlite, report, apply=args.apply, with_trash=args.trash)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
