"""Read-only APIs for company intelligence monitoring history."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import IntelligenceMonitoringRun
from app.schemas.monitoring import (
    MonitoringRunRead,
    MonitoringRunSummary,
    MonitoringSourceResultRead,
)
from app.services.monitoring_history import (
    MonitoringRunMissingError,
    get_monitoring_run,
    list_monitoring_runs,
)
from app.services.source_management import CompanyMissingError


router = APIRouter(prefix="/companies/{company_id}/monitoring/runs", tags=["monitoring history"])


def _run_summary(run: IntelligenceMonitoringRun) -> MonitoringRunSummary:
    return MonitoringRunSummary(
        id=run.id,
        company_id=run.company_id,
        run_type=run.run_type,
        started_at=run.started_at,
        completed_at=run.completed_at,
        status=run.status,
        sources_checked=run.sources_checked,
        pages_collected=run.pages_collected,
        new_records_created=run.new_records_created,
        duplicates_skipped=run.duplicates_skipped,
        failure_count=run.failure_count,
    )


@router.get("", response_model=list[MonitoringRunSummary])
def get_monitoring_runs(
    company_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db),
) -> list[MonitoringRunSummary]:
    try:
        return [_run_summary(run) for run in list_monitoring_runs(
            session, company_id, limit=limit, offset=offset
        )]
    except CompanyMissingError as exc:
        raise HTTPException(status_code=404, detail="Company not found.") from exc
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail="Could not load monitoring history.") from exc


@router.get("/{run_id}", response_model=MonitoringRunRead)
def get_monitoring_run_details(
    company_id: int,
    run_id: int,
    session: Session = Depends(get_db),
) -> MonitoringRunRead:
    try:
        run = get_monitoring_run(session, company_id, run_id)
        return MonitoringRunRead(
            **_run_summary(run).model_dump(),
            source_results=[
                MonitoringSourceResultRead(
                    id=result.id,
                    monitoring_run_id=result.monitoring_run_id,
                    source_id=result.source_id,
                    source_name=result.source.name,
                    status=result.status,
                    pages_checked=result.pages_checked,
                    new_records_created=result.new_records_created,
                    details=result.details,
                    checked_at=result.checked_at,
                )
                for result in run.source_results
            ],
        )
    except CompanyMissingError as exc:
        raise HTTPException(status_code=404, detail="Company not found.") from exc
    except MonitoringRunMissingError as exc:
        raise HTTPException(status_code=404, detail="Monitoring run not found for this company.") from exc
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail="Could not load monitoring run details.") from exc
