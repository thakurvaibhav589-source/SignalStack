"""Generate and persist local, evidence-linked executive intelligence briefs."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models import (
    Company, CompetitorProfile, ExecutiveBrief, ExecutiveBriefRecordReference,
    IntelligenceRecord, IntelligenceSource,
)
from app.schemas.brief import (
    BriefContent,
    BriefIntelligenceItem,
    BriefSourceAppendixEntry,
    BriefCompetitorProfile,
    BriefContent,
    BriefIntelligenceItem,
    BriefSourceAppendixEntry,
    RecommendedAction,
)
from app.services.source_management import CompanyMissingError


CATEGORY_SECTIONS = {
    "customers": "customer_intelligence",
    "competitors": "competitor_intelligence",
    "market": "market_intelligence",
    "internal": "internal_intelligence",
}
KNOWN_CATEGORIES = set(CATEGORY_SECTIONS)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _period(
    reporting_period_start: datetime | None,
    reporting_period_end: datetime | None,
    generated_at: datetime,
) -> tuple[datetime, datetime]:
    if reporting_period_start is None and reporting_period_end is None:
        return generated_at - timedelta(days=7), generated_at
    if reporting_period_start is None or reporting_period_end is None:
        raise ValueError("Both reporting period bounds are required.")
    start, end = _as_utc(reporting_period_start), _as_utc(reporting_period_end)
    if start >= end:
        raise ValueError("reporting_period_start must be before reporting_period_end.")
    return start, end


def _record_time(record: IntelligenceRecord) -> datetime:
    return _as_utc(record.published_at or record.discovered_at)


def _verification_label(status: str) -> str:
    return "Verified" if status.casefold() == "verified" else "Unverified"


def _to_item(record: IntelligenceRecord) -> BriefIntelligenceItem:
    source = record.source
    if record.information_type == "baseline":
        classification = "neutral"
    elif record.information_type != "development":
        classification = "unknown"
    elif (
        record.evidence_strength not in {"moderate", "strong"}
        or record.strategic_relevance_score is None
    ):
        classification = "unknown"
    else:
        classification = record.intelligence_classification
    return BriefIntelligenceItem(
        record_id=record.id,
        source_id=record.source_id,
        source_name=source.name,
        category=source.category,
        title=record.title,
        information_type=record.information_type,
        classification=classification,
        verification_status=record.verification_status,
        verification_label=_verification_label(record.verification_status),
        evidence_url=record.evidence_url,
        evidence_excerpt=" ".join(record.content.split())[:420],
        published_at=record.published_at,
        discovered_at=record.discovered_at,
        strategic_relevance_score=record.strategic_relevance_score,
        business_impact_level=record.business_impact_level,
        urgency_level=record.urgency_level,
        evidence_strength=record.evidence_strength,
        analysis_explanation=record.analysis_explanation,
        novelty_status=record.novelty_status,
        event_summary=record.event_summary,
        business_area=record.business_area,
        recency_score=record.recency_score,
        source_type=source.source_type,
        source_credibility=source.credibility,
        recommended_action=record.recommended_action,
    )


def _summary(records: list[IntelligenceRecord], opportunities: list, threats: list) -> tuple[str, str, str]:
    if not records:
        note = "No intelligence records fall within this reporting period. No developments or actions can be supported."
        return note, "insufficient", note
    baseline_count = sum(record.information_type == "baseline" for record in records)
    unknown_count = sum(
        record.intelligence_classification == "unknown"
        or record.information_type == "unknown"
        for record in records
    )
    unverified_count = sum(record.verification_status.casefold() != "verified" for record in records)
    development_count = sum(record.information_type == "development" for record in records)

    if not opportunities and not threats:
        if baseline_count == len(records):
            note = "Only baseline company/profile or guidance information was found; no new developments were identified."
        elif unknown_count:
            note = "No sufficiently supported opportunity or threat classifications were found. Unknown items are not presented as developments."
        else:
            note = "No opportunity or threat developments were identified in the records for this period."
        summary = (
            f"Reviewed {len(records)} intelligence record(s): {baseline_count} baseline item(s), "
            f"{development_count} development-labeled item(s), and {unknown_count} unknown item(s). "
            "No opportunity or threat claims are made."
        )
        return summary, "insufficient", note

    summary = (
        f"Reviewed {len(records)} intelligence record(s). The evidence contains "
        f"{len(opportunities)} opportunity-labeled and {len(threats)} threat-labeled development(s). "
        f"{unverified_count} record(s) are unverified and are labeled accordingly throughout this brief."
    )
    note = "Counts reflect stored record classifications; each item retains its evidence URL and verification status."
    return summary, "sufficient", note


def _actions_for(
    opportunities: list[BriefIntelligenceItem],
    threats: list[BriefIntelligenceItem],
) -> list[RecommendedAction]:
    actions: list[RecommendedAction] = []
    for item in opportunities + threats:
        if item.verification_label == "Unverified":
            action = "Verify this reported development against the cited source before relying on it."
            rationale = (
                f"Record {item.record_id} is classified as a {item.classification} development, "
                "but its verification status is not verified."
            )
        elif item.classification == "threat":
            action = "Review whether the reported threat applies to the company."
            rationale = f"This follow-up is tied to the verified threat evidence in record {item.record_id}."
        else:
            action = "Assess whether the reported opportunity merits follow-up."
            rationale = f"This follow-up is tied to the verified opportunity evidence in record {item.record_id}."
        actions.append(
            RecommendedAction(
                action=action,
                rationale=rationale,
                record_id=item.record_id,
                source_id=item.source_id,
                evidence_url=item.evidence_url,
                verification_status=item.verification_status,
            )
        )
    return actions


def _rank_signal(record: IntelligenceRecord) -> tuple[int, str]:
    impact = {"high": 100, "medium": 60, "low": 25}.get(record.business_impact_level, 0)
    urgency = {"high": 100, "medium": 60, "low": 25}.get(record.urgency_level, 0)
    novelty = {"new_development": 100, "updated_development": 80,
               "duplicate_evidence": 0, "historical_information": 25}.get(record.novelty_status, 0)
    dimensions = [("strategic relevance", record.strategic_relevance_score, 0.30),
                  ("business impact", impact, 0.20), ("urgency", urgency, 0.10),
                  ("recency", record.recency_score, 0.15), ("novelty", novelty, 0.10),
                  ("source credibility", record.source.credibility, 0.15)]
    known = [(name, value, weight) for name, value, weight in dimensions if value is not None]
    if not known:
        return 0, "No scored ranking dimensions are available."
    total_weight = sum(weight for _, _, weight in known)
    score = round(sum(float(value) * weight for _, value, weight in known) / total_weight)
    reason = "Weighted known dimensions: " + ", ".join(
        f"{name}={value}" for name, value, _ in known
    ) + ". Missing dimensions are omitted, not treated as evidence."
    return score, reason


def build_brief_content(
    records: list[IntelligenceRecord],
    competitor_profiles: list[CompetitorProfile] | None = None,
) -> BriefContent:
    """Create a structured, extractive brief without inventing summaries or priorities."""
    record_rank = {record.id: _rank_signal(record) for record in records}
    items = [_to_item(record) for record in records]
    for item in items:
        item.rank_score, item.rank_explanation = record_rank[item.record_id]
    items.sort(key=lambda item: (
        item.rank_score if item.rank_score is not None else -1,
        item.strategic_relevance_score if item.strategic_relevance_score is not None else -1,
        item.discovered_at,
    ), reverse=True)
    item_by_record_id = {item.record_id: item for item in items}
    section_items: dict[str, list[BriefIntelligenceItem]] = {
        section: [] for section in CATEGORY_SECTIONS.values()
    }
    for item in items:
        section = CATEGORY_SECTIONS.get(item.category)
        if section:
            section_items[section].append(item)

    opportunities = [
        item for item in items
        if item.classification == "opportunity" and item.information_type == "development"
    ]
    threats = [
        item for item in items
        if item.classification == "threat" and item.information_type == "development"
    ]
    watch_list = [
        item for item in items
        if item.information_type != "baseline"
        and (
            item.classification == "unknown"
            or item.information_type == "unknown"
            or item.verification_label == "Unverified"
        )
    ]
    summary, data_status, data_note = _summary(records, opportunities, threats)

    appendix = [
        BriefSourceAppendixEntry(
            record_id=item.record_id,
            source_id=item.source_id,
            source_name=item.source_name,
            source_category=item.category,
            source_url=record.source.url,
            evidence_url=item.evidence_url,
            verification_status=item.verification_status,
            verification_label=item.verification_label,
            credibility=record.source.credibility,
            source_type=record.source.source_type,
            access_status=record.source.access_status,
            last_checked_at=(record.source.health_audits[0].audited_at if record.source.health_audits else None),
            latest_availability_status=(record.source.health_audits[0].availability_status if record.source.health_audits else None),
            latest_robots_access_status=(record.source.health_audits[0].robots_access_status if record.source.health_audits else None),
        )
        for record in records
        for item in (item_by_record_id[record.id],)
    ]

    ranked_signals = [
        item for item in items
        if item.information_type == "development"
        and item.novelty_status in {"new_development", "updated_development"}
        and item.evidence_strength in {"moderate", "strong"}
    ][:5]
    if ranked_signals:
        top_text = "Top evidence-ranked reported developments: " + " ".join(
            f"{index}. {item.title} (record {item.record_id}; {item.source_name}; "
            f"{item.verification_label.lower()}; rank {item.rank_score}/100)."
            for index, item in enumerate(ranked_signals, 1)
        )
        summary = f"{summary} {top_text}"

    competitor_items = [
        BriefCompetitorProfile(
            competitor_id=profile.id,
            name=profile.name,
            official_website=profile.official_website,
            relationship_type=profile.relationship_type,
            business_area=profile.business_area,
            verification_status=profile.verification_status,
            review_status=profile.review_status,
            relevance_reason=profile.relevance_reason,
            evidence=profile.evidence,
        )
        for profile in (competitor_profiles or [])
        if profile.review_status != "inactive"
    ]

    return BriefContent(
        executive_summary=summary,
        customer_intelligence=section_items["customer_intelligence"],
        competitor_intelligence=section_items["competitor_intelligence"],
        market_intelligence=section_items["market_intelligence"],
        internal_intelligence=section_items["internal_intelligence"],
        opportunities=opportunities,
        threats_and_risks=threats,
        recommended_actions=_actions_for(opportunities, threats),
        watch_list=watch_list,
        source_appendix=appendix,
        data_status=data_status,
        data_note=data_note,
        top_signals=ranked_signals,
        competitor_profiles=competitor_items,
    )


def generate_company_brief(
    session: Session,
    company_id: int,
    *,
    reporting_period_start: datetime | None = None,
    reporting_period_end: datetime | None = None,
    generated_at: datetime | None = None,
) -> ExecutiveBrief:
    """Build and stage a new brief from existing records; caller owns commit/rollback."""
    if session.get(Company, company_id) is None:
        raise CompanyMissingError
    generated_at = _as_utc(generated_at or datetime.now(timezone.utc))
    start, end = _period(reporting_period_start, reporting_period_end, generated_at)
    candidate_records = list(
        session.scalars(
            select(IntelligenceRecord)
            .options(
                joinedload(IntelligenceRecord.source).selectinload(IntelligenceSource.health_audits)
            )
            .where(IntelligenceRecord.company_id == company_id)
            .order_by(IntelligenceRecord.id)
        ).unique().all()
    )
    records = [
        record for record in candidate_records
        if start <= _record_time(record) <= end
        and record.source.category in KNOWN_CATEGORIES
    ]
    competitors = list(session.scalars(
        select(CompetitorProfile)
        .where(CompetitorProfile.company_id == company_id, CompetitorProfile.review_status != "inactive")
        .order_by(CompetitorProfile.name)
    ).all())
    content = build_brief_content(records, competitors)
    brief = ExecutiveBrief(
        company_id=company_id,
        generated_at=generated_at,
        reporting_period_start=start,
        reporting_period_end=end,
        content=content.model_dump(mode="json"),
    )
    session.add(brief)
    session.flush()
    brief.record_references.extend(
        ExecutiveBriefRecordReference(record_id=record.id) for record in records
    )
    session.flush()
    return brief


def get_company_brief(session: Session, company_id: int, brief_id: int) -> ExecutiveBrief | None:
    if session.get(Company, company_id) is None:
        raise CompanyMissingError
    return session.scalar(
        select(ExecutiveBrief)
        .options(selectinload(ExecutiveBrief.record_references))
        .where(ExecutiveBrief.company_id == company_id, ExecutiveBrief.id == brief_id)
    )


def list_company_briefs(session: Session, company_id: int) -> list[ExecutiveBrief]:
    if session.get(Company, company_id) is None:
        raise CompanyMissingError
    return list(
        session.scalars(
            select(ExecutiveBrief)
            .options(selectinload(ExecutiveBrief.record_references))
            .where(ExecutiveBrief.company_id == company_id)
            .order_by(ExecutiveBrief.generated_at.desc(), ExecutiveBrief.id.desc())
        ).all()
    )


def brief_record_ids(brief: ExecutiveBrief) -> list[int]:
    return sorted(reference.record_id for reference in brief.record_references)
