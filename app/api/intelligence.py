"""Company-scoped intelligence collection endpoints."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import asc, desc, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.intelligence import (
    IntelligenceAnalysisResponse,
    IntelligenceCollectionResponse,
    IntelligenceRecordRead,
)
from app.models import Company, IntelligenceRecord
from app.services.intelligence_collection import collect_company_intelligence
from app.services.intelligence_analysis import analyze_company_intelligence
from app.services.source_management import CompanyMissingError


router = APIRouter(prefix="/companies/{company_id}/intelligence", tags=["intelligence"])


@router.get("/records", response_model=list[IntelligenceRecordRead])
def get_intelligence_records(
    company_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    category: str | None = Query(default=None, min_length=1, max_length=64),
    classification: str | None = Query(default=None, min_length=1, max_length=32),
    verification_status: str | None = Query(default=None, min_length=1, max_length=64),
    information_type: str | None = Query(default=None, min_length=1, max_length=32),
    business_impact_level: str | None = Query(default=None, min_length=1, max_length=16),
    urgency_level: str | None = Query(default=None, min_length=1, max_length=16),
    minimum_relevance: int | None = Query(default=None, ge=0, le=100),
    maximum_relevance: int | None = Query(default=None, ge=0, le=100),
    discovered_after: datetime | None = None,
    discovered_before: datetime | None = None,
    sort_by: str = Query(default="discovered_at", pattern="^(discovered_at|published_at|relevance|recency)$"),
    sort_order: str = Query(default="desc", pattern="^(asc|desc)$"),
    session: Session = Depends(get_db),
) -> list[IntelligenceRecord]:
    """Return persisted evidence records for this company without mutation."""
    try:
        if session.get(Company, company_id) is None:
            raise HTTPException(status_code=404, detail="Company not found.")
        statement = select(IntelligenceRecord).where(
            IntelligenceRecord.company_id == company_id
        )
        if category is not None:
            statement = statement.where(IntelligenceRecord.category == category)
        if classification is not None:
            statement = statement.where(
                IntelligenceRecord.intelligence_classification == classification
            )
        if verification_status is not None:
            statement = statement.where(
                IntelligenceRecord.verification_status == verification_status
            )
        if information_type is not None:
            statement = statement.where(
                IntelligenceRecord.information_type == information_type
            )
        if business_impact_level is not None:
            statement = statement.where(IntelligenceRecord.business_impact_level == business_impact_level)
        if urgency_level is not None:
            statement = statement.where(IntelligenceRecord.urgency_level == urgency_level)
        if minimum_relevance is not None:
            statement = statement.where(IntelligenceRecord.strategic_relevance_score >= minimum_relevance)
        if maximum_relevance is not None:
            statement = statement.where(IntelligenceRecord.strategic_relevance_score <= maximum_relevance)
        if discovered_after is not None:
            statement = statement.where(IntelligenceRecord.discovered_at >= discovered_after)
        if discovered_before is not None:
            statement = statement.where(IntelligenceRecord.discovered_at <= discovered_before)
        if minimum_relevance is not None and maximum_relevance is not None and minimum_relevance > maximum_relevance:
            raise HTTPException(status_code=422, detail="minimum_relevance cannot exceed maximum_relevance.")
        if discovered_after is not None and discovered_before is not None and discovered_after > discovered_before:
            raise HTTPException(status_code=422, detail="discovered_after must be before discovered_before.")
        order_fields = {
            "discovered_at": IntelligenceRecord.discovered_at,
            "published_at": IntelligenceRecord.published_at,
            "relevance": IntelligenceRecord.strategic_relevance_score,
            "recency": IntelligenceRecord.recency_score,
        }
        order_column = order_fields[sort_by]
        ordered = asc(order_column) if sort_order == "asc" else desc(order_column)
        return list(session.scalars(
            statement
            .order_by(ordered, IntelligenceRecord.id.desc())
            .limit(limit)
            .offset(offset)
        ).all())
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=500, detail="Could not load intelligence records."
        ) from exc


@router.post("/collect", response_model=IntelligenceCollectionResponse)
def collect_intelligence(
    company_id: int,
    session: Session = Depends(get_db),
) -> IntelligenceCollectionResponse:
    """Collect unique evidence snapshots from approved, active company sources."""
    try:
        summary = collect_company_intelligence(session, company_id)
        session.commit()
        return IntelligenceCollectionResponse(
            company_id=summary.company_id,
            sources_checked=summary.sources_checked,
            pages_collected=summary.pages_collected,
            records_created=summary.records_created,
            duplicates_skipped=summary.duplicates_skipped,
            monitoring_run_id=summary.monitoring_run_id,
            run_status=summary.run_status,
            failure_count=summary.failure_count,
            records=summary.records,
            errors=list(summary.errors),
        )
    except CompanyMissingError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail="Company not found.") from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not save collected intelligence.") from exc


@router.post("/analyze", response_model=IntelligenceAnalysisResponse)
def analyze_intelligence(
    company_id: int,
    session: Session = Depends(get_db),
) -> IntelligenceAnalysisResponse:
    """Analyze or re-analyze evidence without changing collected content or verification."""
    try:
        summary = analyze_company_intelligence(session, company_id)
        session.commit()
        return IntelligenceAnalysisResponse(
            company_id=summary.company_id,
            records_analyzed=summary.records_analyzed,
            records=summary.records,
        )
    except CompanyMissingError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail="Company not found.") from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not save intelligence analysis.") from exc
