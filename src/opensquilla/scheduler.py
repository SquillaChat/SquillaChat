"""Scheduled zero-cost health polling via APScheduler."""

from __future__ import annotations

import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from .config import SETTINGS
from .probe_service import ProbeService

log = logging.getLogger("squillachat.scheduler")

scheduler = AsyncIOScheduler(timezone="UTC")


def setup_scheduler(probe_service: ProbeService) -> AsyncIOScheduler:
    scheduler.remove_all_jobs()

    async def _poll_enabled_channels() -> None:
        try:
            await probe_service.run_scheduled_poll()
        except Exception:  # pragma: no cover
            log.exception("scheduled poll failed")

    # Global sweep every 5 min: poll only channels whose own interval elapsed.
    scheduler.add_job(
        _poll_enabled_channels,
        IntervalTrigger(seconds=min(300, max(60, SETTINGS.default_poll_interval_sec))),
        id="poll_sweep",
        max_instances=1,
        coalesce=True,
    )

    # Retention cleanup once a day.
    async def _cleanup() -> None:
        await probe_service.cleanup_history()

    scheduler.add_job(_cleanup, IntervalTrigger(hours=24), id="cleanup", max_instances=1, coalesce=True)
    return scheduler


def start_scheduler() -> AsyncIOScheduler:
    scheduler.start()
    log.info("scheduler started")
    return scheduler
