"""Company-scoped source management; this service does not discover or fetch URLs."""

from sqlalchemy import select
from sqlalchemy.orm import Session
from datetime import datetime

from app.models import Company, IntelligenceSource


class CompanyMissingError(Exception):
    """The requested company does not exist."""


class SourceMissingError(Exception):
    """The source does not exist for the requested company."""


def require_company(session: Session, company_id: int) -> Company:
    company = session.get(Company, company_id)
    if company is None:
        raise CompanyMissingError
    return company


def list_sources(session: Session, company_id: int) -> list[IntelligenceSource]:
    require_company(session, company_id)
    return list(
        session.scalars(
            select(IntelligenceSource)
            .where(IntelligenceSource.company_id == company_id)
            .order_by(IntelligenceSource.created_at.desc(), IntelligenceSource.id.desc())
        ).all()
    )


def get_source(
    session: Session, company_id: int, source_id: int
) -> IntelligenceSource:
    source = session.scalar(
        select(IntelligenceSource).where(
            IntelligenceSource.company_id == company_id,
            IntelligenceSource.id == source_id,
        )
    )
    if source is None:
        raise SourceMissingError
    return source


def create_source(
    session: Session,
    company_id: int,
    *,
    name: str,
    url: str,
    category: str,
    source_type: str = "unspecified",
    access_status: str = "unknown",
    access_checked_at: datetime | None = None,
    reason: str | None,
    credibility: float | None,
) -> IntelligenceSource:
    require_company(session, company_id)
    source = IntelligenceSource(
        company_id=company_id,
        name=name,
        url=url,
        category=category,
        source_type=source_type,
        access_status=access_status,
        access_checked_at=access_checked_at,
        reason=reason,
        credibility=credibility,
        status="pending_review",
        is_active=False,
    )
    session.add(source)
    return source


def update_source(
    session: Session,
    source: IntelligenceSource,
    updates: dict,
) -> IntelligenceSource:
    if updates.get("is_active") is True and source.status != "approved":
        raise ValueError("Only an approved source can be activated.")
    for field_name, value in updates.items():
        if field_name == "url" and value is not None:
            value = str(value)
        setattr(source, field_name, value)
    return source


def update_source_status(
    source: IntelligenceSource, status: str
) -> IntelligenceSource:
    source.status = status
    # Preserve the legacy flag while keeping it consistent for API-managed rows.
    source.is_active = status == "approved"
    return source
