"""Content-free, append-only health audits for approved company sources."""

from dataclasses import dataclass
from datetime import datetime, timezone
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collectors.website import WebsiteHealthProbe, probe_website_health
from app.models import Company, IntelligenceSource, SourceHealthAudit
from app.services.source_management import CompanyMissingError


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SourceHealthAuditSummary:
    company_id: int
    sources_checked: int
    available: int
    failed: int
    audit_ids: tuple[int, ...]
    errors: tuple[str, ...]


def _latest_health_result(session: Session, source_id: int) -> SourceHealthAudit | None:
    return session.scalar(
        select(SourceHealthAudit)
        .where(SourceHealthAudit.source_id == source_id)
        .order_by(SourceHealthAudit.audited_at.desc(), SourceHealthAudit.id.desc())
        .limit(1)
    )


def audit_company_sources(
    session: Session,
    company_id: int,
    *,
    source_ids: tuple[int, ...] | None = None,
) -> SourceHealthAuditSummary:
    """Audit eligible sources without collecting or storing their page content.

    The caller owns the outer transaction. Each source is handled in a
    savepoint so an unexpected outcome for one source does not prevent the
    remaining sources from being checked.
    """
    if session.get(Company, company_id) is None:
        raise CompanyMissingError
    source_query = select(IntelligenceSource).where(
        IntelligenceSource.company_id == company_id,
        IntelligenceSource.status == "approved",
        IntelligenceSource.is_active.is_(True),
    )
    if source_ids is not None:
        if not source_ids or any(source_id <= 0 for source_id in source_ids):
            raise ValueError("source_ids must contain one or more positive IDs.")
        source_query = source_query.where(IntelligenceSource.id.in_(source_ids))
    sources = list(session.scalars(source_query.order_by(IntelligenceSource.id)).all())

    audited_ids: list[int] = []
    errors: list[str] = []
    available_count = 0
    failure_count = 0
    for source in sources:
        try:
            with session.begin_nested():
                previous = _latest_health_result(session, source.id)
                try:
                    probe: WebsiteHealthProbe = probe_website_health(source.url)
                    availability = probe.availability_status
                    http_status = probe.http_status_code
                    robots_status = probe.robots_access_status
                    error_details = probe.error_details
                except Exception as exc:
                    availability = "error"
                    http_status = None
                    robots_status = "not_checked"
                    error_details = (
                        f"Health check failed unexpectedly ({type(exc).__name__})."
                    )
                    logger.exception("Unexpected source health check failure for source %s", source.id)

                audited_at = datetime.now(timezone.utc)
                succeeded = availability == "available"
                audit = SourceHealthAudit(
                    company_id=company_id,
                    source_id=source.id,
                    audited_at=audited_at,
                    availability_status=availability,
                    http_status_code=http_status,
                    robots_access_status=robots_status,
                    error_details=error_details,
                    consecutive_failure_count=(
                        0 if succeeded else (
                            previous.consecutive_failure_count + 1 if previous else 1
                        )
                    ),
                    last_successful_check_at=(
                        audited_at if succeeded
                        else previous.last_successful_check_at if previous
                        else None
                    ),
                )
                session.add(audit)
                session.flush()
                audited_ids.append(audit.id)
                if succeeded:
                    available_count += 1
                else:
                    failure_count += 1
        except Exception as exc:
            errors.append(
                f"Source {source.id}: health result could not be persisted ({type(exc).__name__})."
            )
            logger.exception("Could not persist health result for source %s", source.id)

    return SourceHealthAuditSummary(
        company_id=company_id,
        sources_checked=len(sources),
        available=available_count,
        failed=failure_count,
        audit_ids=tuple(audited_ids),
        errors=tuple(errors),
    )


def list_current_source_health(
    session: Session, company_id: int
) -> list[tuple[IntelligenceSource, SourceHealthAudit | None]]:
    """Return the latest known audit for each currently eligible source."""
    if session.get(Company, company_id) is None:
        raise CompanyMissingError
    sources = session.scalars(
        select(IntelligenceSource)
        .where(
            IntelligenceSource.company_id == company_id,
            IntelligenceSource.status == "approved",
            IntelligenceSource.is_active.is_(True),
        )
        .order_by(IntelligenceSource.id)
    ).all()
    return [(source, _latest_health_result(session, source.id)) for source in sources]


def list_source_health_history(
    session: Session,
    company_id: int,
    *,
    limit: int = 100,
    offset: int = 0,
) -> list[SourceHealthAudit]:
    """Return append-only health history for every source owned by the company."""
    if session.get(Company, company_id) is None:
        raise CompanyMissingError
    return list(session.scalars(
        select(SourceHealthAudit)
        .where(SourceHealthAudit.company_id == company_id)
        .order_by(SourceHealthAudit.audited_at.desc(), SourceHealthAudit.id.desc())
        .limit(limit)
        .offset(offset)
    ).all())
