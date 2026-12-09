"""REST API for registering and reviewing company intelligence sources."""

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import IntelligenceSource, SourceHealthAudit
from app.schemas.source import SourceCreate, SourceRead, SourceStatusUpdate, SourceUpdate
from app.schemas.source_discovery import SourceDiscoveryResponse
from app.schemas.source_portfolio_audit import SourcePortfolioAuditRead
from app.schemas.source_health import (
    SourceHealthAuditResponse,
    SourceHealthAuditResultRead,
    SourceHealthHistoryRead,
    SourceHealthRead,
)
from app.services.source_health_audit import (
    audit_company_sources,
    list_current_source_health,
    list_source_health_history,
)
from app.services.source_management import (
    CompanyMissingError,
    SourceMissingError,
    create_source,
    get_source,
    list_sources,
    update_source,
    update_source_status,
)
from app.services.source_discovery import discover_company_sources
from app.services.source_portfolio_audit import list_company_source_portfolio_audits


router = APIRouter(prefix="/companies/{company_id}/sources", tags=["company sources"])


def _not_found(exc: CompanyMissingError | SourceMissingError) -> HTTPException:
    if isinstance(exc, CompanyMissingError):
        return HTTPException(status_code=404, detail="Company not found.")
    return HTTPException(status_code=404, detail="Source not found for this company.")


@router.post("/discover", response_model=SourceDiscoveryResponse)
def discover_sources(
    company_id: int,
    session: Session = Depends(get_db),
) -> SourceDiscoveryResponse:
    try:
        summary = discover_company_sources(session, company_id)
        session.commit()
        return SourceDiscoveryResponse(
            company_id=summary.company_id,
            raw_provider_results=summary.raw_provider_results,
            rejected_for_relevance=summary.rejected_for_relevance,
            candidates_discovered=summary.candidates_discovered,
            rejected_for_access=summary.rejected_for_access,
            new_candidates_saved=summary.new_candidates_saved,
            duplicates_skipped=summary.duplicates_skipped,
            sources=summary.sources,
            errors=list(summary.errors),
        )
    except CompanyMissingError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail="Company not found.") from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not save discovered sources.") from exc


@router.post("", response_model=SourceRead, status_code=status.HTTP_201_CREATED)
def add_source(
    company_id: int,
    payload: SourceCreate,
    session: Session = Depends(get_db),
) -> IntelligenceSource:
    try:
        source = create_source(
            session,
            company_id,
            name=payload.name,
            url=str(payload.url),
            category=payload.category,
            source_type=payload.source_type,
            reason=payload.reason,
            credibility=payload.credibility,
        )
        session.commit()
        session.refresh(source)
        return source
    except (CompanyMissingError, SourceMissingError) as exc:
        session.rollback()
        raise _not_found(exc) from exc
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not save the source.") from exc


@router.get("", response_model=list[SourceRead])
def get_sources(
    company_id: int, session: Session = Depends(get_db)
) -> list[IntelligenceSource]:
    try:
        return list_sources(session, company_id)
    except CompanyMissingError as exc:
        raise _not_found(exc) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail="Could not load company sources.") from exc


@router.get("/health", response_model=list[SourceHealthRead])
def get_company_source_health(
    company_id: int,
    session: Session = Depends(get_db),
) -> list[SourceHealthRead]:
    """Return the latest known audit state for currently eligible sources."""
    try:
        results = list_current_source_health(session, company_id)
        return [
            SourceHealthRead(
                source_id=source.id,
                source_name=source.name,
                url=source.url,
                source_status=source.status,
                audited_at=audit.audited_at if audit else None,
                availability_status=audit.availability_status if audit else None,
                http_status_code=audit.http_status_code if audit else None,
                robots_access_status=audit.robots_access_status if audit else None,
                error_details=audit.error_details if audit else None,
                consecutive_failure_count=audit.consecutive_failure_count if audit else None,
                last_successful_check_at=audit.last_successful_check_at if audit else None,
            )
            for source, audit in results
        ]
    except CompanyMissingError as exc:
        raise _not_found(exc) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail="Could not load source health.") from exc


@router.get("/health/history", response_model=list[SourceHealthHistoryRead])
def get_company_source_health_history(
    company_id: int,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db),
) -> list[SourceHealthHistoryRead]:
    """Return historical audit outcomes, including sources no longer eligible."""
    try:
        return list_source_health_history(
            session, company_id, limit=limit, offset=offset
        )
    except CompanyMissingError as exc:
        raise _not_found(exc) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=500, detail="Could not load source health history."
        ) from exc


@router.post("/health/audit", response_model=SourceHealthAuditResponse)
def audit_company_source_health(
    company_id: int,
    session: Session = Depends(get_db),
) -> SourceHealthAuditResponse:
    """Run and persist a health audit for this company's eligible sources only."""
    try:
        summary = audit_company_sources(session, company_id)
        audits = (
            session.scalars(
                select(SourceHealthAudit)
                .where(SourceHealthAudit.id.in_(summary.audit_ids))
                .order_by(SourceHealthAudit.source_id)
            ).all()
            if summary.audit_ids
            else []
        )
        response = SourceHealthAuditResponse(
            company_id=summary.company_id,
            sources_checked=summary.sources_checked,
            available=summary.available,
            failed=summary.failed,
            results=[
                SourceHealthAuditResultRead(
                    audit_id=audit.id,
                    source_id=audit.source_id,
                    source_name=audit.source.name,
                    audited_at=audit.audited_at,
                    availability_status=audit.availability_status,
                    http_status_code=audit.http_status_code,
                    robots_access_status=audit.robots_access_status,
                    error_details=audit.error_details,
                    consecutive_failure_count=audit.consecutive_failure_count,
                    last_successful_check_at=audit.last_successful_check_at,
                )
                for audit in audits
            ],
            errors=list(summary.errors),
        )
        session.commit()
        return response
    except CompanyMissingError as exc:
        session.rollback()
        raise _not_found(exc) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not save source health audit.") from exc
    except Exception as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Source health audit failed unexpectedly.") from exc


@router.get("/portfolio-audits", response_model=list[SourcePortfolioAuditRead])
def get_source_portfolio_audits(
    company_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db),
) -> list[SourcePortfolioAuditRead]:
    """Return the company's append-only monthly source portfolio reports."""
    try:
        return list_company_source_portfolio_audits(
            session, company_id, limit=limit, offset=offset
        )
    except CompanyMissingError as exc:
        raise _not_found(exc) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=500, detail="Could not load source portfolio audit history."
        ) from exc


@router.get("/{source_id}", response_model=SourceRead)
def get_source_details(
    company_id: int, source_id: int, session: Session = Depends(get_db)
) -> IntelligenceSource:
    try:
        return get_source(session, company_id, source_id)
    except (CompanyMissingError, SourceMissingError) as exc:
        raise _not_found(exc) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail="Could not load the source.") from exc


@router.patch("/{source_id}", response_model=SourceRead)
def patch_source(
    company_id: int,
    source_id: int,
    payload: SourceUpdate,
    session: Session = Depends(get_db),
) -> IntelligenceSource:
    try:
        source = get_source(session, company_id, source_id)
        update_source(session, source, payload.model_dump(exclude_unset=True))
        session.commit()
        session.refresh(source)
        return source
    except (CompanyMissingError, SourceMissingError) as exc:
        session.rollback()
        raise _not_found(exc) from exc
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not update the source.") from exc


@router.patch("/{source_id}/status", response_model=SourceRead)
def patch_source_status(
    company_id: int,
    source_id: int,
    payload: SourceStatusUpdate = Body(...),
    session: Session = Depends(get_db),
) -> IntelligenceSource:
    try:
        source = get_source(session, company_id, source_id)
        update_source_status(source, payload.status)
        session.commit()
        session.refresh(source)
        return source
    except (CompanyMissingError, SourceMissingError) as exc:
        session.rollback()
        raise _not_found(exc) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not update source status.") from exc
