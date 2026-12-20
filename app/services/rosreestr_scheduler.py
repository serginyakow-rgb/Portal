"""Автоматическая проверка почты Росреестра по расписанию (APScheduler).

Галка «Проверять почту автоматически» и интервал в минутах — общие настройки
раздела «Ответы из Росреестра» (config/rosreestr/mail.json, раздел settings;
пока его нет — MAIL_POLL_INTERVAL_MINUTES из mail.env). Ящик — из настроек
портала: сохранённый основной ящик раздела или, пока его нет, значения MAIL_*
из mail.env. Планировщик запускается в lifespan портала и останавливается при
остановке; после сохранения блока «Обработка ответов» его перезапускает
маршрут настроек (``reload_scheduler``), поэтому новая галка и новый интервал
действуют сразу, без перезапуска портала.
Если автопроверка выключена, почта не настроена или интервал нулевой, задача
не создаётся: портал работает как обычно, а проверить почту можно кнопкой
в разделе.

APScheduler импортируется лениво: без установленного пакета портал
запускается, автоматическая проверка просто выключается с предупреждением
в журнале.
"""
from __future__ import annotations

import logging
from typing import Any

from app.core.database import async_session_maker
from app.services import mail_settings

logger = logging.getLogger(__name__)

# Запущенный планировщик: его останавливает stop_scheduler() и заменяет
# reload_scheduler() после сохранения настроек обработки ответов.
_scheduler: Any | None = None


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

    Галка «Проверять почту автоматически» и интервал — из общих настроек
    раздела «Ответы из Росреестра» (mail_settings.processing_settings), а
    ящик — сохранённый основной или, пока его нет, значения MAIL_* из mail.env.
    Прежний планировщик этого модуля останавливается: работает только новый.
    """
    global _scheduler
    stop_scheduler()
    processing = mail_settings.processing_settings()
    if not processing.auto_check:
        logger.info("Автопроверка почты Росреестра выключена в настройках портала")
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

    minutes = processing.auto_check_minutes
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        run_mail_sync,
        "interval",
        minutes=minutes,
        id="rosreestr_mail",
        replace_existing=True,
        # Одна проверка за раз: медленный IMAP не копит параллельные задачи
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    _scheduler = scheduler
    logger.info("Автопроверка почты Росреестра: каждые %s мин", minutes)
    return scheduler


def stop_scheduler(scheduler: Any | None = None) -> None:
    """Останавливает планировщик: переданный или запущенный этим модулем."""
    global _scheduler
    target = scheduler if scheduler is not None else _scheduler
    if target is None:
        return
    if target is _scheduler:
        _scheduler = None
    # Планировщик, уже заменённый reload_scheduler, остановлен — не ошибка
    if getattr(target, "running", False):
        try:
            target.shutdown(wait=False)
        except RuntimeError:
            # Событийный цикл планировщика уже закрыт (остановка приложения,
            # прогон тестов): задачи всё равно не работают, ошибку не поднимаем
            logger.debug("Планировщик почты Росреестра: событийный цикл закрыт")


def reload_scheduler() -> Any | None:
    """Перезапускает автопроверку по сохранённым настройкам раздела.

    Вызывается маршрутом настроек после сохранения блока «Обработка ответов»:
    галка «Проверять почту автоматически» и интервал вступают в силу сразу,
    без перезапуска портала. Новый планировщик или None — автоматика выключена.
    """
    return start_scheduler()
