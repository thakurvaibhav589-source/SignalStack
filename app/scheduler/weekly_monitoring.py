"""Process-local weekly scheduler for approved-source intelligence collection."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from threading import RLock
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.db.session import SessionLocal
from app.models import (
    Company,
    IntelligenceMonitoringRun,
    IntelligenceMonitoringSourceResult,
    IntelligenceSource,
)
from app.services.intelligence_collection import collect_company_intelligence
from app.services.intelligence_analysis import analyze_company_intelligence
from app.services.brief_generation import generate_company_brief
from app.services.source_health_audit import audit_company_sources
from app.services.source_portfolio_audit import (
    audit_company_source_portfolio,
    record_failed_source_portfolio_audit,
)


logger = logging.getLogger(__name__)
JOB_ID = "weekly-intelligence-monitoring"
MONTHLY_JOB_ID = "monthly-source-health-audit"
_scheduler: BackgroundScheduler | None = None
_scheduler_lock = RLock()


def _schedule_configuration() -> dict[str, Any]:
    day = settings.WEEKLY_MONITORING_DAY
    hour = settings.WEEKLY_MONITORING_HOUR
    minute = settings.WEEKLY_MONITORING_MINUTE
    timezone_name = settings.WEEKLY_MONITORING_TIMEZONE
    if day not in {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}:
        raise ValueError("WEEKLY_MONITORING_DAY must be mon, tue, wed, thu, fri, sat, or sun.")
    if not 0 <= hour <= 23:
        raise ValueError("WEEKLY_MONITORING_HOUR must be between 0 and 23.")
    if not 0 <= minute <= 59:
        raise ValueError("WEEKLY_MONITORING_MINUTE must be between 0 and 59.")
    try:
        zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("WEEKLY_MONITORING_TIMEZONE must be a valid IANA timezone.") from exc
    return {"day": day, "hour": hour, "minute": minute, "timezone": zone}


def _monthly_schedule_configuration() -> dict[str, Any]:
    day = settings.MONTHLY_SOURCE_AUDIT_DAY
    hour = settings.MONTHLY_SOURCE_AUDIT_HOUR
    minute = settings.MONTHLY_SOURCE_AUDIT_MINUTE
    timezone_name = settings.MONTHLY_SOURCE_AUDIT_TIMEZONE
    if not 1 <= day <= 31:
        raise ValueError("MONTHLY_SOURCE_AUDIT_DAY must be between 1 and 31.")
    if not 0 <= hour <= 23:
        raise ValueError("MONTHLY_SOURCE_AUDIT_HOUR must be between 0 and 23.")
    if not 0 <= minute <= 59:
        raise ValueError("MONTHLY_SOURCE_AUDIT_MINUTE must be between 0 and 59.")
    try:
        zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(
            "MONTHLY_SOURCE_AUDIT_TIMEZONE must be a valid IANA timezone."
        ) from exc
    return {"day": day, "hour": hour, "minute": minute, "timezone": zone}


def _record_company_failure(company_id: int, error: Exception) -> None:
    """Persist a failed weekly run if the normal collection transaction failed."""
    session = SessionLocal()
    started_at = datetime.now(timezone.utc)
    try:
        company = session.get(Company, company_id)
        if company is None:
            return
        sources = list(session.scalars(
            select(IntelligenceSource).where(
                IntelligenceSource.company_id == company_id,
                IntelligenceSource.status == "approved",
                IntelligenceSource.is_active.is_(True),
            ).order_by(IntelligenceSource.id)
        ).all())
        detail = f"Company collection failed ({type(error).__name__}): {str(error)[:500]}"
        run = IntelligenceMonitoringRun(
            company_id=company_id,
            run_type="weekly",
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            status="failed",
            sources_checked=len(sources),
            failure_count=max(1, len(sources)),
        )
        session.add(run)
        session.flush()
        for source in sources:
            session.add(IntelligenceMonitoringSourceResult(
                monitoring_run_id=run.id,
                source_id=source.id,
                status="failed",
                pages_checked=0,
                new_records_created=0,
                details=[detail],
                checked_at=datetime.now(timezone.utc),
            ))
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("Could not persist failed weekly run for company %s", company_id)
    finally:
        session.close()


def run_weekly_monitoring() -> dict[str, Any]:
    """Collect each registered company independently and return batch totals.

    The existing collection service restricts work to approved, active sources,
    preserves historical snapshots, and records per-source outcomes.
    """
    lookup = SessionLocal()
    try:
        company_ids = list(lookup.scalars(select(Company.id).order_by(Company.id)).all())
    except SQLAlchemyError:
        lookup.rollback()
        logger.exception("Could not enumerate companies for weekly monitoring")
        return {
            "companies_checked": 0,
            "completed": 0,
            "partial": 0,
            "failed": 0,
            "analysis_completed": 0,
            "briefs_generated": 0,
            "post_collection_failures": 0,
        }
    finally:
        lookup.close()

    totals = {
        "companies_checked": len(company_ids),
        "completed": 0,
        "partial": 0,
        "failed": 0,
        "analysis_completed": 0,
        "briefs_generated": 0,
        "post_collection_failures": 0,
    }
    for company_id in company_ids:
        session = SessionLocal()
        try:
            summary = collect_company_intelligence(session, company_id, run_type="weekly")
            session.commit()
            totals[summary.run_status] += 1
            try:
                analysis = analyze_company_intelligence(session, company_id)
                brief = generate_company_brief(session, company_id)
                session.commit()
                totals["analysis_completed"] += 1
                totals["briefs_generated"] += 1
                logger.info(
                    "Weekly company workflow completed for company %s: "
                    "%s records analyzed; brief %s saved",
                    company_id,
                    analysis.records_analyzed,
                    brief.id,
                )
            except Exception:
                # Collection and its monitoring history have already committed.
                # A later stage failure must not erase collected evidence or
                # stop the scheduled workflow for other companies.
                session.rollback()
                totals["post_collection_failures"] += 1
                logger.exception(
                    "Weekly analysis or brief generation failed for company %s",
                    company_id,
                )
        except Exception as exc:
            session.rollback()
            logger.exception("Weekly monitoring failed for company %s", company_id)
            _record_company_failure(company_id, exc)
            totals["failed"] += 1
        finally:
            session.close()
    return totals


def run_monthly_source_health_audit() -> dict[str, Any]:
    """Audit active approved sources company by company without collecting pages."""
    lookup = SessionLocal()
    try:
        company_ids = list(lookup.scalars(select(Company.id).order_by(Company.id)).all())
    except SQLAlchemyError:
        lookup.rollback()
        logger.exception("Could not enumerate companies for monthly source health audit")
        return {"companies_checked": 0, "sources_checked": 0, "available": 0,
                "failed": 0, "company_failures": 0,
                "portfolio_reports_created": 0, "portfolio_failures": 0}
    finally:
        lookup.close()

    totals = {
        "companies_checked": len(company_ids),
        "sources_checked": 0,
        "available": 0,
        "failed": 0,
        "company_failures": 0,
        "portfolio_reports_created": 0,
        "portfolio_failures": 0,
    }
    for company_id in company_ids:
        session = SessionLocal()
        try:
            summary = audit_company_sources(session, company_id)
            session.commit()
            totals["sources_checked"] += summary.sources_checked
            totals["available"] += summary.available
            totals["failed"] += summary.failed + len(summary.errors)
            try:
                audit_company_source_portfolio(session, company_id)
                session.commit()
                totals["portfolio_reports_created"] += 1
            except Exception as exc:
                session.rollback()
                error = (
                    f"Scheduled source portfolio audit failed "
                    f"({type(exc).__name__}): {str(exc)[:500]}"
                )
                try:
                    record_failed_source_portfolio_audit(session, company_id, error)
                    session.commit()
                except Exception:
                    session.rollback()
                    logger.exception(
                        "Could not persist failed source portfolio audit for company %s",
                        company_id,
                    )
                totals["portfolio_failures"] += 1
                logger.exception(
                    "Monthly source portfolio audit failed for company %s", company_id
                )
        except Exception as exc:
            session.rollback()
            totals["company_failures"] += 1
            logger.exception("Monthly source health audit failed for company %s", company_id)
            try:
                record_failed_source_portfolio_audit(
                    session,
                    company_id,
                    f"Monthly health and source portfolio audit failed "
                    f"({type(exc).__name__}): {str(exc)[:500]}",
                )
                session.commit()
                totals["portfolio_failures"] += 1
            except Exception:
                session.rollback()
                logger.exception(
                    "Could not record monthly audit failure for company %s", company_id
                )
        finally:
            session.close()
    return totals


def start_weekly_monitoring_scheduler() -> BackgroundScheduler:
    """Start the one in-process scheduler; startup does not execute collection."""
    global _scheduler
    with _scheduler_lock:
        if _scheduler is not None and _scheduler.running:
            return _scheduler
        schedule = _schedule_configuration()
        monthly_schedule = _monthly_schedule_configuration()
        scheduler = BackgroundScheduler(timezone=schedule["timezone"])
        trigger = CronTrigger(
            day_of_week=schedule["day"],
            hour=schedule["hour"],
            minute=schedule["minute"],
            timezone=schedule["timezone"],
        )
        scheduler.add_job(
            run_weekly_monitoring,
            trigger=trigger,
            id=JOB_ID,
            name="Weekly intelligence monitoring",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        monthly_trigger = CronTrigger(
            day=monthly_schedule["day"],
            hour=monthly_schedule["hour"],
            minute=monthly_schedule["minute"],
            timezone=monthly_schedule["timezone"],
        )
        scheduler.add_job(
            run_monthly_source_health_audit,
            trigger=monthly_trigger,
            id=MONTHLY_JOB_ID,
            name="Monthly source health audit",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.start()
        _scheduler = scheduler
        logger.info(
            "Weekly intelligence monitoring scheduled for %s at %02d:%02d %s",
            schedule["day"], schedule["hour"], schedule["minute"],
            schedule["timezone"].key,
        )
        return scheduler


def stop_weekly_monitoring_scheduler() -> None:
    """Stop the scheduler safely; repeated shutdown calls are harmless."""
    global _scheduler
    with _scheduler_lock:
        scheduler, _scheduler = _scheduler, None
        if scheduler is not None and scheduler.running:
            scheduler.shutdown(wait=True)


def get_weekly_scheduler_status() -> dict[str, Any]:
    """Return weekly and monthly scheduler state without triggering either job."""
    with _scheduler_lock:
        scheduler = _scheduler
        running = bool(scheduler and scheduler.running)
        weekly_job = scheduler.get_job(JOB_ID) if running and scheduler else None
        monthly_job = scheduler.get_job(MONTHLY_JOB_ID) if running and scheduler else None
        weekly_next = weekly_job.next_run_time if weekly_job else None
        monthly_next = monthly_job.next_run_time if monthly_job else None
    schedule = _schedule_configuration()
    monthly_schedule = _monthly_schedule_configuration()
    return {
        "running": running,
        "job_id": JOB_ID,
        "next_run_time": weekly_next,
        "schedule": {
            "day": schedule["day"],
            "hour": schedule["hour"],
            "minute": schedule["minute"],
            "timezone": schedule["timezone"].key,
        },
        "monthly_source_health_audit": {
            "running": bool(running and monthly_job is not None),
            "job_id": MONTHLY_JOB_ID,
            "next_run_time": monthly_next,
            "schedule": {
                "day": monthly_schedule["day"],
                "hour": monthly_schedule["hour"],
                "minute": monthly_schedule["minute"],
                "timezone": monthly_schedule["timezone"].key,
            },
        },
    }
