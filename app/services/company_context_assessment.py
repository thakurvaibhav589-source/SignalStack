"""Append-only, company-specific reassessment after company context edits."""

from datetime import datetime, timezone
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Company, CompanyContextAssessment, CompetitorProfile, IntelligenceRecord,
    IntelligenceSource,
)
from app.services.source_discovery import normalize_source_url
from app.services.source_management import CompanyMissingError


CONTEXT_FIELDS = (
    "industry", "description", "business_context", "products_and_services",
    "target_customers", "geographic_presence",
)
CATEGORIES = ("customers", "competitors", "market", "internal")
STOP = {"about", "from", "with", "that", "this", "your", "their", "business", "company", "services", "products"}


def _terms(value: str | None) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{4,}", (value or "").casefold()) if w not in STOP}


def _context(company: Company) -> dict[str, str | None]:
    return {field: getattr(company, field) for field in CONTEXT_FIELDS}


def _changed(before: dict, after: dict) -> dict:
    return {
        key: {"before": before.get(key), "after": after.get(key)}
        for key in CONTEXT_FIELDS if before.get(key) != after.get(key)
    }


def reassess_company_context(
    session: Session,
    company_id: int,
    previous_context: dict[str, str | None],
    *,
    trigger: str = "profile_update",
) -> CompanyContextAssessment:
    company = session.get(Company, company_id)
    if company is None:
        raise CompanyMissingError
    current = _context(company)
    changed_fields = _changed(previous_context, current)
    old_terms = _terms(" ".join(filter(None, previous_context.values())))
    new_terms = _terms(" ".join(filter(None, current.values())))
    sources = list(session.scalars(select(IntelligenceSource).where(
        IntelligenceSource.company_id == company_id
    ).order_by(IntelligenceSource.id)).all())
    previous_report = session.scalar(select(CompanyContextAssessment).where(
        CompanyContextAssessment.company_id == company_id,
        CompanyContextAssessment.status == "completed",
    ).order_by(CompanyContextAssessment.assessed_at.desc(), CompanyContextAssessment.id.desc()).limit(1))
    previous_scores = {
        int(item["source_id"]): item.get("context_overlap")
        for item in (previous_report.report.get("sources", []) if previous_report else [])
    }

    source_reviews = []
    for source in sources:
        terms = _terms(" ".join((source.name, source.reason or "")))
        before_overlap = round(100 * len(terms & old_terms) / len(terms)) if terms and old_terms else 0
        after_overlap = round(100 * len(terms & new_terms) / len(terms)) if terms and new_terms else 0
        score_declined = before_overlap > after_overlap and before_overlap - after_overlap >= 20
        no_overlap = bool(terms and new_terms and not (terms & new_terms))
        review = score_declined or no_overlap
        source_reviews.append({
            "source_id": source.id,
            "name": source.name,
            "category": source.category,
            "status": source.status,
            "is_active": source.is_active,
            "previous_context_overlap": before_overlap,
            "context_overlap": after_overlap,
            "prior_assessment_overlap": previous_scores.get(source.id),
            "review_recommended": review,
            "assessment": "potentially_obsolete_review" if review else "still_contextually_related",
            "reason": (
                "The source metadata has less lexical overlap with the updated context. This is a human review flag, not an automated relevance verdict."
                if review else "The source metadata still overlaps with current company context; this heuristic does not establish full relevance."
            ),
        })

    competitors = list(session.scalars(select(CompetitorProfile).where(
        CompetitorProfile.company_id == company_id,
        CompetitorProfile.review_status != "inactive",
    ).order_by(CompetitorProfile.id)).all())
    competitor_reviews = []
    for competitor in competitors:
        terms = _terms(" ".join(filter(None, (
            competitor.name, competitor.business_area, competitor.products_and_services,
            competitor.target_customers, competitor.relevance_reason,
        ))))
        overlap = sorted(terms & new_terms)
        competitor_reviews.append({
            "competitor_id": competitor.id,
            "name": competitor.name,
            "review_recommended": bool(terms and new_terms and not overlap),
            "context_overlap_terms": overlap,
            "reason": "Review the relationship against the changed company context; no competitor profile was changed automatically.",
        })

    records = list(session.scalars(select(IntelligenceRecord).where(
        IntelligenceRecord.company_id == company_id,
        IntelligenceRecord.information_type == "development",
    ).order_by(IntelligenceRecord.id)).all())
    record_reviews = []
    for record in records:
        terms = _terms(record.title + " " + record.content[:3000])
        overlap = sorted(terms & new_terms)
        if new_terms and not overlap:
            record_reviews.append({
                "record_id": record.id,
                "review_recommended": True,
                "reason": "Existing analysis has no lexical overlap with the updated context. Evidence and analysis remain unchanged for human review.",
            })

    active_categories = {
        source.category for source in sources
        if source.status == "approved" and source.is_active
    }
    topic_terms = sorted(new_terms)[:8]
    query_recommendations = [
        {
            "category": category,
            "query_terms": " ".join(topic_terms),
            "reason": f"The company context changed; review this {category} research angle using current verified/user-provided context. This is a query suggestion, not a discovered source.",
            "coverage_gap": category not in active_categories,
        }
        for category in CATEGORIES
        if category not in active_categories or changed_fields
    ]
    report = {
        "changed_fields": changed_fields,
        "source_review_count": sum(item["review_recommended"] for item in source_reviews),
        "sources": source_reviews,
        "competitor_review_count": sum(item["review_recommended"] for item in competitor_reviews),
        "competitors": competitor_reviews,
        "intelligence_record_review_count": len(record_reviews),
        "intelligence_records": record_reviews,
        "source_recommendations": query_recommendations,
        "safety": "This assessment does not change source status, competitor profiles, intelligence evidence, or historical analysis.",
        "method": "Explainable lexical overlap review; human confirmation is required.",
    }
    assessment = CompanyContextAssessment(
        company_id=company_id,
        assessed_at=datetime.now(timezone.utc),
        trigger=trigger,
        status="completed",
        previous_context=previous_context,
        current_context=current,
        report=report,
    )
    session.add(assessment)
    session.flush()
    return assessment


def list_context_assessments(session: Session, company_id: int, limit: int = 50, offset: int = 0):
    if session.get(Company, company_id) is None:
        raise CompanyMissingError
    return list(session.scalars(select(CompanyContextAssessment).where(
        CompanyContextAssessment.company_id == company_id
    ).order_by(CompanyContextAssessment.assessed_at.desc(), CompanyContextAssessment.id.desc())
      .limit(limit).offset(offset)).all())
