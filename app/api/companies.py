"""Company registration, retrieval, update, and research endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload
from urllib.parse import urlsplit

from app.collectors.website import DEFAULT_MAX_PAGES, CollectionError
from app.db.session import get_db
from app.models import Company, CompanyContextAssessment, CompanyProfileFact
from app.schemas.company import CompanyCreate, CompanyDetail, CompanyRead, CompanyUpdate
from app.schemas.context_assessment import CompanyContextAssessmentRead
from app.schemas.research import ResearchRequest, ResearchResponse
from app.services.company_research import research_company
from app.services.company_context_assessment import (
    list_context_assessments,
    reassess_company_context,
)
from app.services.source_management import CompanyMissingError


router = APIRouter(prefix="/companies", tags=["companies"])


@router.get("", response_model=list[CompanyRead])
def list_companies(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db),
) -> list[Company]:
    """List registered companies using stable ID ordering and pagination."""
    try:
        return list(session.scalars(
            select(Company)
            .order_by(Company.id)
            .limit(limit)
            .offset(offset)
        ).all())
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail="Could not load companies.") from exc


def _company_identity(name: str, website: str) -> tuple[str, str]:
    normalized_name = " ".join(name.casefold().split())
    hostname = (urlsplit(website).hostname or "").casefold().removeprefix("www.")
    return normalized_name, hostname


@router.post("", response_model=CompanyRead, status_code=status.HTTP_201_CREATED)
def register_company(
    payload: CompanyCreate, session: Session = Depends(get_db)
) -> Company:
    """Register a company without making an outbound website request."""
    company = Company(
        name=payload.name.strip(),
        website=str(payload.website),
        industry=payload.industry,
        description=payload.description,
        products_and_services=payload.products_and_services,
        target_customers=payload.target_customers,
        geographic_presence=payload.geographic_presence,
    )
    if not company.name:
        raise HTTPException(status_code=422, detail="Company name cannot be blank.")
    try:
        requested_name, requested_host = _company_identity(
            company.name, company.website or ""
        )
        registered = session.scalars(select(Company)).all()
        if any(
            existing_name == requested_name
            or (requested_host and existing_host == requested_host)
            for existing_name, existing_host in (
                _company_identity(item.name, item.website or "")
                for item in registered
            )
        ):
            raise HTTPException(
                status_code=409,
                detail="A company with the same normalized name or website is already registered.",
            )
        session.add(company)
        session.commit()
        session.refresh(company)
        return company
    except HTTPException:
        session.rollback()
        raise
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not save the company.") from exc


@router.get("/{company_id}", response_model=CompanyDetail)
def get_company(company_id: int, session: Session = Depends(get_db)) -> Company:
    statement = (
        select(Company)
        .options(
            selectinload(Company.profile_facts).selectinload(
                CompanyProfileFact.supporting_evidence
            ),
            selectinload(Company.profile_facts).selectinload(CompanyProfileFact.history),
        )
        .where(Company.id == company_id)
    )
    company = session.scalar(statement)
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found.")
    return company


@router.patch("/{company_id}", response_model=CompanyRead)
def update_company(
    company_id: int,
    payload: CompanyUpdate,
    session: Session = Depends(get_db),
) -> Company:
    company = session.get(Company, company_id)
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found.")

    previous_context = {
        field: getattr(company, field)
        for field in (
            "industry", "description", "business_context", "products_and_services",
            "target_customers", "geographic_presence",
        )
    }
    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates:
        if updates["name"] is None or not updates["name"].strip():
            raise HTTPException(status_code=422, detail="Company name cannot be blank.")
        updates["name"] = updates["name"].strip()
    if "website" in updates and updates["website"] is not None:
        updates["website"] = str(updates["website"])
    if "website" in updates and updates["website"] != company.website:
        prior_facts = session.scalars(
            select(CompanyProfileFact).where(CompanyProfileFact.company_id == company.id)
        ).all()
        for fact in prior_facts:
            if fact.status == "verified":
                fact.status = "unverified"
            if fact.field_name == "description" and company.description == fact.value:
                company.description = None
            if fact.field_name == "industry" and company.industry == fact.value:
                company.industry = None
    for field_name, value in updates.items():
        setattr(company, field_name, value)

    try:
        changed_context = any(
            field in updates and updates[field] != previous_context.get(field)
            for field in previous_context
        )
        if changed_context:
            reassess_company_context(
                session, company_id, previous_context, trigger="profile_update"
            )
        session.commit()
        session.refresh(company)
        return company
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not update the company.") from exc


@router.post("/{company_id}/context/reassess", response_model=CompanyContextAssessmentRead)
def reassess_company(
    company_id: int, session: Session = Depends(get_db)
) -> CompanyContextAssessment:
    company = session.get(Company, company_id)
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found.")
    latest = session.scalar(
        select(CompanyContextAssessment)
        .where(CompanyContextAssessment.company_id == company_id)
        .order_by(CompanyContextAssessment.assessed_at.desc(), CompanyContextAssessment.id.desc())
        .limit(1)
    )
    prior = latest.current_context if latest else {
        field: getattr(company, field)
        for field in (
            "industry", "description", "business_context", "products_and_services",
            "target_customers", "geographic_presence",
        )
    }
    try:
        assessment = reassess_company_context(
            session, company_id, prior, trigger="manual"
        )
        session.commit()
        session.refresh(assessment)
        return assessment
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not reassess company context.") from exc


@router.get("/{company_id}/context/assessments", response_model=list[CompanyContextAssessmentRead])
def get_context_assessments(
    company_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db),
):
    try:
        return list_context_assessments(session, company_id, limit, offset)
    except CompanyMissingError as exc:
        raise HTTPException(status_code=404, detail="Company not found.") from exc
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail="Could not load context assessments.") from exc


@router.post("/{company_id}/research", response_model=ResearchResponse)
def research_registered_company(
    company_id: int,
    payload: ResearchRequest | None = None,
    session: Session = Depends(get_db),
) -> ResearchResponse:
    company = session.get(Company, company_id)
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found.")
    max_pages = payload.max_pages if payload else DEFAULT_MAX_PAGES
    try:
        result, facts = research_company(session, company, max_pages=max_pages)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except CollectionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not save research results.") from exc

    return ResearchResponse(
        company_id=company.id,
        pages_researched=len(result.pages),
        pages=[
            {
                "url": page.url,
                "title": page.title,
                "text": page.text,
                "internal_links": list(page.internal_links),
            }
            for page in result.pages
        ],
        profile_facts=facts,
        warnings=list(result.warnings),
    )
