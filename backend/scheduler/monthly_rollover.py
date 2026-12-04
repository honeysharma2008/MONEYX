"""APScheduler configuration for automatic first-of-month budget rollover."""

from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from config import get_settings
from database import get_session_factory
from services.rollover_service import run_monthly_rollover_job

logger = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None


def execute_rollover_tick() -> None:
    session_factory = get_session_factory()
    processed = run_monthly_rollover_job(session_factory)
    if processed:
        logger.info("Processed %d monthly rollover(s).", len(processed))


def start_scheduler() -> BackgroundScheduler | None:
    global _scheduler
    settings = get_settings()
    if not settings.scheduler_enabled:
        logger.info("Scheduler disabled by configuration.")
        return None
    if _scheduler is not None and _scheduler.running:
        return _scheduler

    tz = settings.get_rollover_tz()
    scheduler = BackgroundScheduler(timezone=tz)
    scheduler.add_job(
        execute_rollover_tick,
        trigger=CronTrigger(day=1, hour=0, minute=5, timezone=tz),
        id="moneyx_monthly_rollover",
        name="MoneyX Automatic Monthly Budget Rollover",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    _scheduler = scheduler

    # Catch up any missed rollovers from downtime on startup without blocking startup on DB errors.
    try:
        execute_rollover_tick()
    except Exception:
        logger.exception("Initial rollover catch-up check encountered an error.")

    return scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        if _scheduler.running:
            _scheduler.shutdown(wait=False)
        _scheduler = None
