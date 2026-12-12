"""Проверка страниц портала: код ответа, размер и время.

Скрипт входит в портал от имени первого активного администратора (токен
подписывается тем же SECRET_KEY из .env, что у сервера) и по очереди
запрашивает адреса разделов. Сеть, шаблоны и база при этом настоящие,
поэтому замеры совпадают с тем, что видит сотрудник.

Запуск из корня проекта (сервер должен быть запущен, база — та, что в .env):
    python scripts/check_pages.py
    python scripts/check_pages.py --url http://127.0.0.1:8010
    python scripts/check_pages.py --repeat 7 --json

Код возврата 1 — хотя бы одна страница ответила ошибкой или вместо раздела
открылась страница входа (сессия не принята). Скрипт только читает: все
запросы — GET, ничего в базе не меняется.
"""
import argparse
import asyncio
import gzip
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# Корень проекта: скрипт запускают и из папки scripts, и из корня
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.core.database import async_session_maker  # noqa: E402
from app.core.security import TOKEN_COOKIE_NAME, create_access_token  # noqa: E402
from app.modules.auth.models import User  # noqa: E402

# Адреса проверки: страницы с меню и без, фрагменты синхронизации доски
PAGES: tuple[str, ...] = (
    "/dashboard",
    "/tasks/",
    "/tasks/state",
    "/tasks/board",
    "/tasks/trash",
    "/tasks/contacts",
    "/templates-db/",
    "/calculators/",
    "/cases/",
    "/cases/export",
    "/settings/inheritance-cases",
    "/settings/rosreestr-mail",
    "/auth/profile",
)

# Сколько раз запрашивать адрес: берётся медиана, чтобы разовый промах
# планировщика Windows не портил число
DEFAULT_REPEAT = 5


async def _admin_token() -> tuple[str, str]:
    """Токен первого активного администратора и его имя — для отчёта."""
    async with async_session_maker() as db:
        result = await db.execute(
            select(User)
            .where(User.role == "admin", User.is_active.is_(True))
            .order_by(User.id)
        )
        user = result.scalars().first()
    if user is None:
        raise SystemExit(
            "В базе нет активного администратора: запустите scripts/create_admin.py"
        )
    token = create_access_token(subject=str(user.id), role=user.role)
    return token, user.full_name


def _measure(url: str, token: str) -> dict[str, object]:
    """Один GET: код ответа, размеры (по сети и после распаковки) и время."""
    request = urllib.request.Request(
        url,
        headers={
            "Cookie": f"{TOKEN_COOKIE_NAME}={token}",
            # Как у браузера: ответ приходит сжатым, размер по сети — это он
            "Accept-Encoding": "gzip",
        },
    )
    started = time.perf_counter()
    with urllib.request.urlopen(request, timeout=30) as response:
        body = response.read()
        elapsed = (time.perf_counter() - started) * 1000
        code = response.status
        final_url = response.geturl()
        encoding = response.headers.get("Content-Encoding", "")
    if encoding == "gzip":
        try:
            plain = gzip.decompress(body)
        except OSError:
            plain = body
    else:
        plain = body
    return {
        "code": code,
        "raw": len(body),
        "plain": len(plain),
        "ms": elapsed,
        "final_url": final_url,
    }


def _print_table(rows: list[dict[str, object]]) -> None:
    """Печатает отчёт таблицей: адрес, код, размеры и медиана времени."""
    header = (
        f"{'Адрес':<22} {'Код':>4} {'Ответ, КБ':>10} "
        f"{'По сети, КБ':>12} {'Медиана, мс':>12}"
    )
    print(header)
    print("-" * len(header))
    for row in rows:
        print(
            f"{row['path']:<22} {row['code']:>4} "
            f"{row['plain'] / 1024:>10.1f} {row['raw'] / 1024:>12.1f} "
            f"{row['ms']:>12.1f}"
        )


def main() -> int:
    """Обходит адреса из PAGES: 0 — всё ответило, 1 — были ошибки."""
    parser = argparse.ArgumentParser(description="Проверка страниц портала")
    parser.add_argument(
        "--url",
        default="http://127.0.0.1:8000",
        help="адрес портала (по умолчанию http://127.0.0.1:8000)",
    )
    parser.add_argument(
        "--repeat",
        type=int,
        default=DEFAULT_REPEAT,
        help=f"сколько раз запрашивать каждый адрес (по умолчанию {DEFAULT_REPEAT})",
    )
    parser.add_argument("--json", action="store_true", help="вывести отчёт в JSON")
    args = parser.parse_args()

    token, admin_name = asyncio.run(_admin_token())
    base = args.url.rstrip("/")
    print(f"Портал: {base} · вход от имени «{admin_name}» · повторов: {args.repeat}")
    print("SQL не считается: скрипт смотрит на ответы снаружи, как сотрудник")
    print()

    rows: list[dict[str, object]] = []
    failed = False
    for path in PAGES:
        url = base + path
        samples: list[dict[str, object]] = []
        try:
            for _ in range(max(1, args.repeat)):
                samples.append(_measure(url, token))
        except urllib.error.HTTPError as exc:
            print(f"{path:<22} HTTP {exc.code}")
            failed = True
            continue
        except urllib.error.URLError as exc:
            print(f"{path:<22} ОШИБКА СВЯЗИ: {exc.reason}")
            failed = True
            continue

        last = samples[-1]
        if str(last["final_url"]).endswith("/auth/login"):
            print(f"{path:<22} сессия не принята: открылась страница входа")
            failed = True
            continue
        row = {
            "path": path,
            "code": last["code"],
            "raw": int(statistics.median([int(s["raw"]) for s in samples])),
            "plain": int(statistics.median([int(s["plain"]) for s in samples])),
            "ms": statistics.median([float(s["ms"]) for s in samples]),
        }
        rows.append(row)
        if int(row["code"]) >= 400:
            failed = True

    print()
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        _print_table(rows)
    if failed:
        print()
        print("Есть ошибки: смотрите строки выше.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
