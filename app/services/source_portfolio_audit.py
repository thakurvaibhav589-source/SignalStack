"""Append-only, rules-based monthly review of source portfolio coverage and health."""

from datetime import datetime, timezone
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Company,
    CompanyProfileFact,
    IntelligenceSource,
    SourceHealthAudit,
    SourcePortfolioAudit,
)
from app.services.source_discovery import normalize_source_url
from app.services.source_management import CompanyMissingError


STOP_WORDS = {
    "about", "after", "also", "among", "and", "are", "business", "from",
    "into", "more", "most", "only", "that", "their", "these", "this",
    "through", "with", "your", "company", "official", "source", "public",
    "relevant", "monitor", "monitoring", "page", "information", "services",
}
CATEGORIES = ("customers", "competitors", "market", "internal")


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _tokens(value: str | None) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]{4,}", (value or "").casefold())
        if token not in STOP_WORDS
    }


def _latest_health_by_source(session: Session, company_id: int) -> dict[int, SourceHealthAudit]:
    results = session.scalars(
        select(SourceHealthAudit)
        .where(SourceHealthAudit.company_id == company_id)
        .order_by(SourceHealthAudit.audited_at.desc(), SourceHealthAudit.id.desc())
    ).all()
    latest: dict[int, SourceHealthAudit] = {}
    for result in results:
        latest.setdefault(result.source_id, result)
    return latest


def audit_company_source_portfolio(
    session: Session, company_id: int, *, audited_at: datetime | None = None
) -> SourcePortfolioAudit:
    """Review stored source metadata and health without fetching or changing sources.

    The relevance comparison is lexical and explainable. It flags items for
    human review; it never approves, rejects, deactivates, or deletes sources.
    """
    company = session.get(Company, company_id)
    if company is None:
        raise CompanyMissingError
    audited_at = audited_at or datetime.now(timezone.utc)
    if audited_at.tzinfo is None:
        audited_at = audited_at.replace(tzinfo=timezone.utc)

    previous = session.scalar(
        select(SourcePortfolioAudit)
        .where(SourcePortfolioAudit.company_id == company_id)
        .order_by(SourcePortfolioAudit.audited_at.desc(), SourcePortfolioAudit.id.desc())
        .limit(1)
    )
    previous_items = {
        int(item["source_id"]): item
        for item in (previous.report.get("sources", []) if previous else [])
        if item.get("source_id") is not None
    }
    facts = session.scalars(
        select(CompanyProfileFact).where(
            CompanyProfileFact.company_id == company_id,
            CompanyProfileFact.status == "verified",
        )
    ).all()
    context = " ".join(
        filter(
            None,
            (
                company.name,
                company.industry,
                company.description,
                company.business_context,
                company.products_and_services,
                company.target_customers,
                company.geographic_presence,
                *(fact.value for fact in facts),
            ),
        )
    )
    context_terms = _tokens(context)
    sources = list(
        session.scalars(
            select(IntelligenceSource)
            .where(IntelligenceSource.company_id == company_id)
            .order_by(IntelligenceSource.id)
        ).all()
    )
    health_by_source = _latest_health_by_source(session, company_id)
    url_owner: dict[str, int] = {}
    source_reports: list[dict] = []
    recommendations: list[dict] = []
    duplicate_count = 0
    inactive_count = 0
    unhealthy_count = 0
    relevance_count = 0
    new_count = 0
    active_categories: set[str] = set()

    for source in sources:
        normalized_url = normalize_source_url(source.url)
        duplicate_of = url_owner.get(normalized_url)
        if duplicate_of is None:
            url_owner[normalized_url] = source.id
        else:
            duplicate_count += 1
            recommendations.append({
                "type": "duplicate_review",
                "source_id": source.id,
                "related_source_id": duplicate_of,
                "reason": "This company has another source with the same normalized URL. Review which entry to retain; no source was removed.",
            })

        if source.status != "approved" or not source.is_active:
            inactive_count += 1
        elif source.category in CATEGORIES:
            active_categories.add(source.category)

        if previous is None or _as_utc(source.created_at) > _as_utc(previous.audited_at):
            new_count += 1

        source_terms = _tokens(" ".join((source.name, source.reason or "")))
        overlap = sorted(source_terms & context_terms)
        relevance_score = (
            round(100 * len(overlap) / len(source_terms)) if source_terms else None
        )
        relevance_review = bool(source_terms and context_terms and not overlap)
        previous_item = previous_items.get(source.id)
        declining = bool(
            relevance_score is not None
            and previous_item
            and previous_item.get("relevance_score") is not None
            and relevance_score + 10 < previous_item["relevance_score"]
        )
        if relevance_review or declining:
            relevance_count += 1
            recommendations.append({
                "type": "relevance_review" if relevance_review else "declining_relevance",
                "source_id": source.id,
                "reason": (
                    "The source name/reason has no meaningful lexical overlap with current company context. "
                    "This is a review flag, not a relevance verdict."
                    if relevance_review
                    else "The explainable lexical overlap score declined by more than 10 points since the previous audit; review the source against current business context."
                ),
            })

        health = health_by_source.get(source.id)
        availability = health.availability_status if health else "not_checked"
        if health and health.availability_status != "available":
            unhealthy_count += 1
            recommendations.append({
                "type": "health_review",
                "source_id": source.id,
                "reason": f"Latest health result is {health.availability_status}; review whether this source is still safely accessible.",
            })
            if health.consecutive_failure_count >= 2 or health.robots_access_status == "disallowed":
                recommendations.append({
                    "type": "removal_review",
                    "source_id": source.id,
                    "reason": "This approved source has repeated access failures or is disallowed by robots.txt. Consider deactivating it after human review; the audit does not change source status.",
                })

        source_reports.append({
            "source_id": source.id,
            "name": source.name,
            "url": source.url,
            "category": source.category,
            "status": source.status,
            "is_active": source.is_active,
            "duplicate_of_source_id": duplicate_of,
            "health_status": availability,
            "http_status_code": health.http_status_code if health else None,
            "robots_access_status": health.robots_access_status if health else "not_checked",
            "last_checked_at": health.audited_at.isoformat() if health else None,
            "relevance_score": relevance_score,
            "relevance_terms": overlap,
            "relevance_review_recommended": relevance_review,
            "declining_relevance": declining,
            "new_since_previous_audit": (
                _as_utc(source.created_at) > _as_utc(previous.audited_at)
                if previous else True
            ),
        })

    for category in CATEGORIES:
        if category not in active_categories:
            recommendations.append({
                "type": "coverage_gap",
                "category": category,
                "reason": f"No approved active {category} sources are configured. Discover and review candidates before adding them.",
            })

    errors: list[str] = []
    status = "completed"
    report = {
        "method": "rules-based URL/status checks and lexical relevance review",
        "relevance_limit": "Lexical overlap is a human-review signal only; it is not semantic relevance or source credibility.",
        "sources": source_reports,
        "recommendations": recommendations,
        "category_coverage": {
            category: sum(
                item["category"] == category
                and item["status"] == "approved"
                and item["is_active"]
                for item in source_reports
            )
            for category in CATEGORIES
        },
        "new_source_ids": [
            item["source_id"] for item in source_reports if item["new_since_previous_audit"]
        ],
    }
    run = SourcePortfolioAudit(
        company_id=company_id,
        audited_at=audited_at,
        status=status,
        sources_reviewed=len(sources),
        duplicates_found=duplicate_count,
        inactive_sources=inactive_count,
        unhealthy_sources=unhealthy_count,
        relevance_review_count=relevance_count,
        new_sources_since_previous=new_count,
        report=report,
        errors=errors,
    )
    session.add(run)
    session.flush()
    return run


def record_failed_source_portfolio_audit(
    session: Session, company_id: int, error: str
) -> SourcePortfolioAudit:
    """Persist a failed scheduled portfolio audit without discarding its history."""
    run = SourcePortfolioAudit(
        company_id=company_id,
        audited_at=datetime.now(timezone.utc),
        status="failed",
        report={"sources": [], "recommendations": []},
        errors=[error[:1000]],
    )
    session.add(run)
    session.flush()
    return run


def list_company_source_portfolio_audits(
    session: Session, company_id: int, *, limit: int = 50, offset: int = 0
) -> list[SourcePortfolioAudit]:
    if session.get(Company, company_id) is None:
        raise CompanyMissingError
    return list(
        session.scalars(
            select(SourcePortfolioAudit)
            .where(SourcePortfolioAudit.company_id == company_id)
            .order_by(SourcePortfolioAudit.audited_at.desc(), SourcePortfolioAudit.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
