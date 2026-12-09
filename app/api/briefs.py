"""Generate and retrieve persisted Monday Morning Briefs."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import ExecutiveBrief
from app.schemas.brief import (
    BriefContent,
    BriefGenerateRequest,
    ExecutiveBriefRead,
    ExecutiveBriefSummary,
)
from app.services.brief_generation import (
    brief_record_ids,
    generate_company_brief,
    get_company_brief,
    list_company_briefs,
)
from app.services.source_management import CompanyMissingError


router = APIRouter(prefix="/companies/{company_id}/briefs", tags=["executive briefs"])


def _brief_read(brief: ExecutiveBrief) -> ExecutiveBriefRead:
    return ExecutiveBriefRead(
        id=brief.id,
        company_id=brief.company_id,
        generated_at=brief.generated_at,
        reporting_period_start=brief.reporting_period_start,
        reporting_period_end=brief.reporting_period_end,
        content=BriefContent.model_validate(brief.content),
        record_ids=brief_record_ids(brief),
    )


@router.post("/generate", response_model=ExecutiveBriefRead, status_code=201)
def generate_brief(
    company_id: int,
    payload: BriefGenerateRequest | None = None,
    session: Session = Depends(get_db),
) -> ExecutiveBriefRead:
    """Generate a local evidence-linked brief from records already in the database."""
    payload = payload or BriefGenerateRequest()
    try:
        brief = generate_company_brief(
            session,
            company_id,
            reporting_period_start=payload.reporting_period_start,
            reporting_period_end=payload.reporting_period_end,
        )
        session.commit()
        return _brief_read(brief)
    except CompanyMissingError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail="Company not found.") from exc
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not save the generated brief.") from exc


@router.get("", response_model=list[ExecutiveBriefSummary])
def get_brief_history(
    company_id: int,
    session: Session = Depends(get_db),
) -> list[ExecutiveBriefSummary]:
    """List previously generated briefs for a company."""
    try:
        briefs = list_company_briefs(session, company_id)
        return [
            ExecutiveBriefSummary(
                id=brief.id,
                company_id=brief.company_id,
                generated_at=brief.generated_at,
                reporting_period_start=brief.reporting_period_start,
                reporting_period_end=brief.reporting_period_end,
                record_count=len(brief.record_references),
            )
            for brief in briefs
        ]
    except CompanyMissingError as exc:
        raise HTTPException(status_code=404, detail="Company not found.") from exc
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail="Could not load brief history.") from exc


@router.get("/{brief_id}", response_model=ExecutiveBriefRead)
def get_brief(
    company_id: int,
    brief_id: int,
    session: Session = Depends(get_db),
) -> ExecutiveBriefRead:
    """Retrieve one prior brief, scoped to its company."""
    try:
        brief = get_company_brief(session, company_id, brief_id)
        if brief is None:
            raise HTTPException(status_code=404, detail="Brief not found for this company.")
        return _brief_read(brief)
    except CompanyMissingError as exc:
        raise HTTPException(status_code=404, detail="Company not found.") from exc
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail="Could not load the requested brief.") from exc
