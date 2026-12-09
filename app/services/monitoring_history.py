"""Company-scoped queries for collection monitoring history."""

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    Company,
    IntelligenceMonitoringRun,
    IntelligenceMonitoringSourceResult,
)
from app.services.source_management import CompanyMissingError


class MonitoringRunMissingError(Exception):
    """A monitoring run does not exist for the requested company."""


def _require_company(session: Session, company_id: int) -> None:
    if session.get(Company, company_id) is None:
        raise CompanyMissingError


def list_monitoring_runs(
    session: Session,
    company_id: int,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[IntelligenceMonitoringRun]:
    _require_company(session, company_id)
    return list(
        session.scalars(
            select(IntelligenceMonitoringRun)
            .where(IntelligenceMonitoringRun.company_id == company_id)
            .order_by(IntelligenceMonitoringRun.started_at.desc(), IntelligenceMonitoringRun.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )


def get_monitoring_run(
    session: Session,
    company_id: int,
    run_id: int,
) -> IntelligenceMonitoringRun:
    _require_company(session, company_id)
    run = session.scalar(
        select(IntelligenceMonitoringRun)
        .options(
            selectinload(IntelligenceMonitoringRun.source_results).joinedload(
                IntelligenceMonitoringSourceResult.source
            )
        )
        .where(
            IntelligenceMonitoringRun.company_id == company_id,
            IntelligenceMonitoringRun.id == run_id,
        )
    )
    if run is None:
        raise MonitoringRunMissingError
    return run
