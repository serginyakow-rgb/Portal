"""Автоматическая проверка почты Росреестра по расписанию (APScheduler).

Интервал берётся из MAIL_POLL_INTERVAL_MINUTES (mail.env), ящик — из настроек
портала: сохранённый основной ящик раздела «Ответы из Росреестра» или, пока
его нет, значения MAIL_* из mail.env. Планировщик запускается в lifespan
портала и останавливается при остановке. Если почта не настроена или интервал
равен нулю, задача не создаётся: портал работает как обычно, а проверить
почту можно кнопкой в разделе.

APScheduler импортируется лениво: без установленного пакета портал
запускается, автоматическая проверка просто выключается с предупреждением
в журнале.
"""
from __future__ import annotations

import logging
from typing import Any

from app.core.config import get_settings
from app.core.database import async_session_maker
from app.services import mail_settings

logger = logging.getLogger(__name__)


async def run_mail_sync() -> None:
    """Одна фоновая проверка почты: импорт вложений и строка итога в журнале.

    Если почту уже проверяет другой проход (кнопка раздела или планировщик
    второго экземпляра портала на той же базе), проверка не начинается:
    ``sync_mailbox`` возвращает ``busy=True``, и в журнал идёт строка INFO.
    """
    from app.services import rosreestr_response_service

    async with async_session_maker() as db:
        result = await rosreestr_response_service.sync_mailbox(db)
    if result.busy:
        logger.info(
            "Почта Росреестра: проверка уже идёт в другом проходе — пропущено"
        )
        return
    logger.info(
        "Почта Росреестра: писем %s, добавлено %s, пропущено %s, "
        "связано %s, ошибок %s",
        result.scanned,
        result.added,
        result.skipped,
        result.linked,
        len(result.errors),
    )
    for error in result.errors:
        logger.warning("Почта Росреестра: %s", error)


def start_scheduler() -> Any | None:
    """Запускает планировщик проверки почты; None — автоматика выключена.

    Интервал берётся из mail.env, а ящик — из настроек портала: сохранённый
    основной ящик или, пока его нет, значения MAIL_* из mail.env.
    """
    settings = get_settings()
    if settings.MAIL_POLL_INTERVAL_MINUTES <= 0:
        return None
    if not mail_settings.is_configured():
        logger.info("Почта Росреестра не настроена: автопроверка выключена")
        return None
    try:
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
    except ImportError:
        logger.warning(
            "APScheduler не установлен: автопроверка почты Росреестра выключена"
        )
        return None

    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        run_mail_sync,
        "interval",
        minutes=settings.MAIL_POLL_INTERVAL_MINUTES,
        id="rosreestr_mail",
        replace_existing=True,
        # Одна проверка за раз: медленный IMAP не копит параллельные задачи
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    logger.info(
        "Автопроверка почты Росреестра: каждые %s мин",
        settings.MAIL_POLL_INTERVAL_MINUTES,
    )
    return scheduler


def stop_scheduler(scheduler: Any | None) -> None:
    """Останавливает планировщик, если он был запущен."""
    if scheduler is None:
        return
    scheduler.shutdown(wait=False)
