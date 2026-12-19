"""Очистка раздела «Ответы из Росреестра» перед повторной проверкой почты.

Удаляет все ответы Росреестра (таблица ``notary_probate.rosreestr_responses``)
вместе с отпечатками содержимого (``rosreestr_response_hashes``: снимаются
каскадом по внешнему ключу), сохранёнными ZIP-архивами в ``config/rosreestr``
и историей проверки почты (``recent_links.json``, ``recent_files.json``):
без неё письма, уже обработанные прежней версией раздела, при новой проверке
считались бы дублями. После очистки ответы принимаются заново — кнопками
«Проверить почту» или «Загрузить ZIP».

Режим ``--hashes-only`` чистит только список уникальности импорта почты —
отпечатки содержимого (``rosreestr_response_hashes``) и историю проверки
почты (``recent_links.json``, ``recent_files.json``), — не трогая ответы,
их архивы, наследственные дела и объекты недвижимости: нужные документы
можно принять заново (письмо для этого должно снова стать непрочитанным,
либо файл загружается кнопкой «Загрузить ZIP»). Удаляемые отпечатки
сохраняются в ``backups/rosreestr-hashes-<дата>-<время>.json``.

Наследственные дела и объекты недвижимости остаются: у объектов, созданных
ответами, очищается только ссылка на ответ (``source_response_id``,
ON DELETE SET NULL). Сотрудники, задачи, контакты, тарифы, шаблоны карточек
и база знаний не затрагиваются.

Перед удалением записи сохраняются в JSON в папке ``backups``
(``rosreestr-all-<дата>-<время>.json``): по копии видно, какие ответы были
в разделе и на какие дела они ссылались. Сами архивы в копию не входят;
если они нужны на диске, запускайте скрипт с ключом ``--keep-files``.

Запуск из корня проекта:

    python scripts/clear_rosreestr.py                        # только показать
    python scripts/clear_rosreestr.py --delete               # удалить всё
    python scripts/clear_rosreestr.py --delete --keep-files  # файлы оставить
    python scripts/clear_rosreestr.py --delete --hashes-only # только список уникальности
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

from sqlalchemy import delete, func, select  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402

from app.core.database import (  # noqa: E402
    async_session_maker,
    engine,
    upgrade_postgres_schema,
)
from app.models.rosreestr import (  # noqa: E402
    Property,
    RosreestrResponse,
    RosreestrResponseHash,
)
from app.services import mail_settings, rosreestr_files  # noqa: E402

# Куда складывается резервная копия удаляемых ответов
BACKUP_DIR = Path("backups")


def _response_row(response: RosreestrResponse) -> dict[str, Any]:
    """Все поля ответа одной строкой — для резервной копии перед удалением."""
    return {
        column.name: getattr(response, column.name)
        for column in RosreestrResponse.__table__.columns
    }


def save_backup(
    rows: list[dict[str, Any]], hashes: list[dict[str, Any]]
) -> Path:
    """Сохраняет удаляемые ответы и их отпечатки в JSON; путь к копии."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = BACKUP_DIR / f"rosreestr-all-{stamp}.json"
    path.write_text(
        json.dumps(
            {
                "reason": (
                    "очистка раздела «Ответы из Росреестра» перед повторной "
                    "проверкой почты"
                ),
                "created_at": datetime.now().replace(microsecond=0).isoformat(),
                "responses": rows,
                "hashes": hashes,
            },
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    return path


def save_hash_backup(hashes: list[dict[str, Any]]) -> Path:
    """Сохраняет удаляемые отпечатки в JSON; путь к копии.

    Копия нужна, чтобы после очистки списка уникальности было видно, какие
    документы уже импортировались и к каким ответам они относились.
    """
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = BACKUP_DIR / f"rosreestr-hashes-{stamp}.json"
    path.write_text(
        json.dumps(
            {
                "reason": (
                    "очистка списка уникальности импорта почты: отпечатки "
                    "содержимого и история проверки (ответы не удалялись)"
                ),
                "created_at": datetime.now().replace(microsecond=0).isoformat(),
                "hashes": hashes,
            },
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    return path


def clear_mail_history() -> list[Path]:
    """Удаляет историю проверки почты; возвращает пути удалённых файлов.

    ``recent_links.json`` и ``recent_files.json`` лежат рядом с настройками
    почты (``config/rosreestr``) и помнят последние ссылки и отпечатки
    скачанных файлов: пока они на месте, письма из почты пропускаются как
    дубли. Отсутствие файла ошибкой не считается.
    """
    removed: list[Path] = []
    for path in (mail_settings.links_path(), mail_settings.files_path()):
        existed = path.exists()
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            print(f"Не удалось удалить историю проверки почты {path}: {exc}")
            continue
        if existed:
            removed.append(path)
    return removed


def remove_archives(stored_paths: list[str]) -> int:
    """Удаляет архивы ответов внутри STORAGE_DIR; возвращает число удалённых.

    Путь проверяет ``rosreestr_files.remove_file``: значение из базы не
    должно позволить стереть файл вне каталога архивов.
    """
    return sum(1 for path in stored_paths if rosreestr_files.remove_file(path))


async def clear(delete_rows: bool, keep_files: bool) -> int:
    """Показывает число ответов в разделе и (по флагу) удаляет их все."""
    # Схема могла отставать от моделей: без upgrade выборка упала бы на столбцах
    await run_in_threadpool(upgrade_postgres_schema)

    async with async_session_maker() as session:
        responses = list(
            await session.scalars(
                select(RosreestrResponse).order_by(RosreestrResponse.id)
            )
        )
        hash_rows = list(
            (
                await session.execute(
                    select(
                        RosreestrResponseHash.sha256,
                        RosreestrResponseHash.response_id,
                    ).order_by(RosreestrResponseHash.response_id)
                )
            ).all()
        )
        linked_properties = int(
            await session.scalar(
                select(func.count())
                .select_from(Property)
                .where(Property.source_response_id.is_not(None))
            )
            or 0
        )
        archives = sum(
            1
            for item in responses
            if rosreestr_files.resolve_path(item.stored_path)
        )

        print(f"Всего ответов в разделе: {len(responses)}")
        print(f"Отпечатков содержимого: {len(hash_rows)}")
        print(f"Сохранённых архивов на диске: {archives}")
        print(
            f"Объектов недвижимости из ответов: {linked_properties} "
            "(останутся в делах, ссылка на ответ очистится)"
        )

        if not responses:
            print("Раздел уже пуст — удалять нечего.")
            await engine.dispose()
            return 0

        if not delete_rows:
            print("Режим проверки: ничего не удалено (для удаления — --delete).")
            await engine.dispose()
            return 0

        backup = save_backup(
            [_response_row(item) for item in responses],
            [
                {"sha256": row.sha256, "response_id": row.response_id}
                for row in hash_rows
            ],
        )
        print(f"Резервная копия: {backup}")
        stored_paths = [item.stored_path for item in responses if item.stored_path]

    async with async_session_maker() as session:
        # Отпечатки снимаются каскадом (ON DELETE CASCADE), у объектов дел
        # очищается source_response_id (ON DELETE SET NULL): дела и их
        # объекты остаются на месте
        result = await session.execute(delete(RosreestrResponse))
        await session.commit()
        removed = result.rowcount or 0

    print(f"Удалено ответов: {removed}.")
    if keep_files:
        print("Сохранённые архивы оставлены на диске (--keep-files).")
    else:
        # Файлы удаляются после коммита: если запись уже удалена, осиротевший
        # файл безопаснее оставить, чем получить строку без архива
        deleted = await run_in_threadpool(remove_archives, stored_paths)
        print(f"Удалено архивов с диска: {deleted}.")

    for path in await run_in_threadpool(clear_mail_history):
        print(f"Очищена история проверки почты: {path}")

    print(
        "Теперь ответы можно принять заново: «Проверить почту» или "
        "«Загрузить ZIP» в разделе."
    )
    await engine.dispose()
    return 0


async def clear_hashes(delete_rows: bool) -> int:
    """Показывает и (по флагу) очищает список уникальности импорта почты.

    Удаляются отпечатки содержимого ответов (``rosreestr_response_hashes``)
    и история проверки почты (``recent_links.json``, ``recent_files.json``):
    после очистки документы снова принимаются письмом (письмо должно быть
    непрочитанным) или кнопкой «Загрузить ZIP». Сами ответы, их архивы,
    наследственные дела и объекты недвижимости остаются на месте.
    """
    # Схема могла отставать от моделей: без upgrade выборка упала бы на столбцах
    await run_in_threadpool(upgrade_postgres_schema)

    async with async_session_maker() as session:
        hash_rows = list(
            (
                await session.execute(
                    select(
                        RosreestrResponseHash.sha256,
                        RosreestrResponseHash.response_id,
                        RosreestrResponseHash.created_at,
                    ).order_by(
                        RosreestrResponseHash.response_id,
                        RosreestrResponseHash.sha256,
                    )
                )
            ).all()
        )
        responses = int(
            await session.scalar(
                select(func.count()).select_from(RosreestrResponse)
            )
            or 0
        )
        links = await run_in_threadpool(mail_settings.recent_links)
        files = await run_in_threadpool(mail_settings.recent_files)

        print(f"Ответов в разделе (останутся): {responses}")
        print(f"Отпечатков содержимого: {len(hash_rows)}")
        print(f"История ссылок: {len(links)}")
        print(f"История файлов: {len(files)}")

        if not hash_rows and not links and not files:
            print("Список уникальности уже пуст — очищать нечего.")
            await engine.dispose()
            return 0

        if not delete_rows:
            print(
                "Режим проверки: ничего не удалено "
                "(для удаления — --delete --hashes-only)."
            )
            await engine.dispose()
            return 0

        backup = save_hash_backup(
            [
                {
                    "sha256": row.sha256,
                    "response_id": row.response_id,
                    "created_at": row.created_at,
                }
                for row in hash_rows
            ]
        )
        print(f"Резервная копия: {backup}")

    async with async_session_maker() as session:
        # Удаляются только отпечатки: ответы, архивы, дела и объекты
        # недвижимости не затрагиваются
        result = await session.execute(delete(RosreestrResponseHash))
        await session.commit()
        removed = result.rowcount or 0

    print(f"Удалено отпечатков: {removed}.")
    for path in await run_in_threadpool(clear_mail_history):
        print(f"Очищена история проверки почты: {path}")

    print(
        "Теперь документы снова можно принять заново: «Проверить почту» "
        "(письма должны быть непрочитанными) или «Загрузить ZIP»."
    )
    await engine.dispose()
    return 0


def main() -> int:
    """Разбирает аргументы командной строки и запускает проверку или удаление."""
    parser = argparse.ArgumentParser(
        description="Очистка раздела «Ответы из Росреестра»",
    )
    parser.add_argument(
        "--delete",
        action="store_true",
        help="удалить все ответы (по умолчанию только показать)",
    )
    parser.add_argument(
        "--keep-files",
        action="store_true",
        help="не удалять сохранённые ZIP-архивы с диска (только записи в базе)",
    )
    parser.add_argument(
        "--hashes-only",
        action="store_true",
        help=(
            "очистить только список уникальности импорта почты (отпечатки "
            "rosreestr_response_hashes и историю recent_links/recent_files), "
            "ответы и архивы оставить"
        ),
    )
    args = parser.parse_args()
    if args.hashes_only:
        print("Очистка списка уникальности импорта почты:")
        return asyncio.run(clear_hashes(args.delete))
    print("Очистка раздела «Ответы из Росреестра»:")
    return asyncio.run(clear(args.delete, args.keep_files))


if __name__ == "__main__":
    raise SystemExit(main())
