"""Opt-in daily refresh using APScheduler and the normal verified workflow."""

import logging
from datetime import date

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.schedulers.base import BaseScheduler
from apscheduler.schedulers.blocking import BlockingScheduler

from monsoon.agents.graph import WeatherGraph
from monsoon.agents.settings import AgentSettings
from monsoon.agents.state import Intent, RunResult, WeatherRequest

LOG = logging.getLogger(__name__)


def refresh(runtime: WeatherGraph, states: list[str], issue: date | None = None) -> list[RunResult]:
    results = []
    for state in states:
        result = runtime.run(WeatherRequest(region=state, issue_date=issue, intent=Intent.FORECAST))
        LOG.info("Refresh %s: %s (%s)", state, result.outcome, result.run_id)
        results.append(result)
    return results


def scheduler(
    runtime: WeatherGraph, states: list[str], settings: AgentSettings, *, background: bool = False
) -> BaseScheduler:
    scheduler_class = BackgroundScheduler if background else BlockingScheduler
    job = scheduler_class(timezone=runtime.zone)
    job.add_job(
        refresh,
        "cron",
        hour=settings.schedule_hour,
        minute=settings.schedule_minute,
        kwargs={"runtime": runtime, "states": states},
        id="pilot-daily-refresh",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    return job
