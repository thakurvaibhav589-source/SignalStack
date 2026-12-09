"""Conservative, explainable rule-based analysis of collected evidence."""

from dataclasses import dataclass
from datetime import datetime, timezone
import re
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Company, CompanyProfileFact, IntelligenceRecord
from app.services.source_management import CompanyMissingError


# Event phrases describe reported changes. Generic nouns such as "partnership",
# "investment", or "approved by" are intentionally excluded.
OPPORTUNITY_SIGNALS = (
    "announced a partnership", "formed a partnership", "entered into a partnership",
    "signed a partnership", "announced a new partnership", "launched a new", "launched new", "launched its", "will launch",
    "plans to launch", "announced the launch", "announced an expansion",
    "expanded its operations", "expands its operations", "plans to expand",
    "acquired", "completed the acquisition", "announced the acquisition",
    "secured funding", "raised funding", "received an investment", "wins a contract",
    "won a contract", "awarded a contract", "opened a new campus", "opened a new office",
)
THREAT_SIGNALS = (
    "was fined", "fined by", "regulator fined", "fined the", "received a fine", "was sued", "sued by", "lawsuit filed",
    "investigation opened", "under investigation", "announced layoffs", "laid off",
    "filed for bankruptcy", "declared bankruptcy", "data breach", "security breach",
    "operations suspended", "license revoked", "visa ban issued", "sanctioned by",
    "recall announced", "forced to close",
)
NEUTRAL_SIGNALS = (
    "appointed as", "appointed a", "named as", "named the new", "published its report",
    "released its report", "announced its results", "reported quarterly results",
)
HIGH_IMPACT_SIGNALS = (
    "acquired", "acquisition", "bankruptcy", "lawsuit filed", "data breach", "security breach",
    "visa ban issued", "major investment", "mass layoffs", "shutdown", "was fined",
    "received a fine", "regulator fined", "fined the", "sanctioned by",
)
MEDIUM_IMPACT_SIGNALS = (
    "announced a partnership", "launched a new", "announced an expansion",
    "expanded its operations", "secured funding", "raised funding", "won a contract",
    "awarded a contract", "opened a new campus", "opened a new office",
)
LOW_IMPACT_SIGNALS = ("appointed as", "appointed a", "published its report", "released its report")

BASELINE_PATHS = {
    "about", "about-us", "company", "profile", "services", "products", "solutions",
    "courses", "contact", "locations", "our-story", "who-we-are", "what-we-do",
    "immigration", "ivy", "ivy-profile-building",
}
BASELINE_TITLES = (
    "about us", "our services", "our products", "company profile", "contact us",
    "our locations", "who we are", "what we do", "our courses",
    "ivy profile building",
)
CONTEXT_FIELDS = {"products_and_services", "industry", "target_customer_segments"}
CONTEXT_FIELD_WEIGHT = {
    "products_and_services": 55,
    "industry": 35,
    "target_customer_segments": 35,
}
CONTEXT_STOP_WORDS = {"and", "for", "from", "in", "of", "on", "the", "to", "with"}

DATE_TOKEN = (
    r"(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|"
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?)\s+\d{1,2}(?:,?\s+20\d{2})?|"
    r"\d{1,2}\s+(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|"
    r"jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|"
    r"nov(?:ember)?|dec(?:ember)?)\s+20\d{2}|today|tomorrow|"
    r"within\s+\d+\s+(?:hours?|days?|weeks?))"
)


@dataclass(frozen=True)
class RecordAnalysis:
    intelligence_classification: str
    information_type: str
    strategic_relevance_score: int | None
    business_impact_level: str
    urgency_level: str
    evidence_strength: str
    analysis_explanation: str
    novelty_status: str
    event_summary: str | None
    business_area: str | None
    recency_score: int | None
    recommended_action: str | None


@dataclass(frozen=True)
class IntelligenceAnalysisSummary:
    company_id: int
    records_analyzed: int
    records: tuple[IntelligenceRecord, ...]


def _normalize_text(value: str) -> str:
    value = value.casefold().replace("-", " ")
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


def _matches(text: str, signals: tuple[str, ...]) -> list[str]:
    normalized_text = f" {_normalize_text(text)} "
    return [
        signal
        for signal in signals
        if f" {_normalize_text(signal)} " in normalized_text
    ]


def _baseline(record: IntelligenceRecord) -> bool:
    path = urlsplit(record.evidence_url).path.casefold().strip("/")
    normalized_path_parts = {
        part.replace("_", "-") for part in path.split("/") if part
    }
    title = _normalize_text(record.title or "")
    title_is_static = any(_normalize_text(phrase) in title for phrase in BASELINE_TITLES)
    destination_page = bool(
        re.match(r"^study (?:in|abroad) [a-z]+(?: |$)", title)
        or re.match(r"^study (?:in|abroad) [a-z]+(?:_|-)", path.replace("_", " "))
    )
    return (
        bool(normalized_path_parts.intersection(BASELINE_PATHS))
        or title_is_static
        or destination_page
        or not path
    )


def _quoted_evidence(content: str, signal: str | None = None) -> str:
    if signal:
        match = re.search(re.escape(signal), content, flags=re.IGNORECASE)
        if match:
            start = max(0, match.start() - 55)
            end = min(len(content), match.end() + 85)
            excerpt = " ".join(content[start:end].split())
            return f'"{excerpt}"'
    excerpt = " ".join(content.split())[:140]
    return f'"{excerpt}"' if excerpt else "no readable content"


def _verified_context_phrases(facts: list[CompanyProfileFact]) -> dict[str, set[str]]:
    """Build narrow multiword signals from verified offerings, industry, and customers."""
    context: dict[str, set[str]] = {field: set() for field in CONTEXT_FIELDS}
    for fact in facts:
        if fact.status != "verified" or fact.field_name not in CONTEXT_FIELDS or not fact.value:
            continue
        for segment in re.split(r"[;,\n/]+", fact.value):
            words = _normalize_text(segment).split()
            for size in (4, 3, 2):
                for start in range(max(0, len(words) - size + 1)):
                    phrase_words = words[start : start + size]
                    if len(phrase_words) == size and not any(
                        word in CONTEXT_STOP_WORDS for word in phrase_words
                    ):
                        context[fact.field_name].add(" ".join(phrase_words))
    return context


def _context_matches(
    text: str,
    verified_context: dict[str, set[str]],
) -> dict[str, str]:
    normalized = f" {_normalize_text(text)} "
    matches: dict[str, str] = {}
    for field, phrases in verified_context.items():
        found = [phrase for phrase in phrases if f" {phrase} " in normalized]
        if found:
            matches[field] = max(found, key=len)
    return matches


def _explicit_urgency(text: str, information_type: str) -> tuple[str, str | None]:
    if information_type != "development":
        return "unknown", None
    normalized = _normalize_text(text)
    if re.search(r"\b(?:effective immediately|must act immediately|required immediately)\b", normalized):
        return "high", "explicit immediate action/effective-date language"
    if re.search(
        r"\b(?:must|required to|applications? must|applicants? must)\s+"
        r"(?:submit|file|apply|complete|respond|register|act)\b.{0,60}\b"
        r"(?:by|before|on|within)\s+" + DATE_TOKEN,
        normalized,
    ):
        return "high", "an explicit required action tied to a date or time limit"
    if re.search(r"\b(?:deadline|due date|applications close)\b.{0,30}\b(?:(?:by|on|is)\s+)?" + DATE_TOKEN, normalized):
        return "medium", "an explicit deadline tied to a date or time limit"
    if re.search(r"\b(?:effective|takes effect)(?:\s+(?:from|on))?\s+" + DATE_TOKEN, normalized):
        return "medium", "a policy effective date stated in the evidence"
    return "unknown", None


def analyze_record(
    record: IntelligenceRecord,
    *,
    company_name: str | None = None,
    verified_context: dict[str, set[str]] | None = None,
) -> RecordAnalysis:
    """Analyze one record from collected evidence, without using credibility or verification."""
    content = record.content or ""
    combined = f"{record.title or ''}\n{content}"
    opportunity = _matches(combined, OPPORTUNITY_SIGNALS)
    threat = _matches(combined, THREAT_SIGNALS)
    neutral = _matches(combined, NEUTRAL_SIGNALS)
    is_baseline = _baseline(record)
    has_explicit_event = bool(opportunity or threat or neutral)
    # A service/destination page is baseline unless it contains a clear reported event.
    is_baseline = is_baseline and not has_explicit_event
    information_type = "baseline" if is_baseline else ("development" if has_explicit_event else "unknown")
    reasons: list[str] = []

    if is_baseline:
        classification = "neutral"
        reasons.append(
            "Baseline information: the page is a company service/profile or destination guide, "
            "and the evidence does not report a distinct new event. It is not treated as an opportunity or threat."
        )
    elif opportunity and threat:
        classification = "unknown"
        reasons.append(
            "The evidence contains conflicting positive and adverse event signals, so its direction remains unknown: "
            f"{_quoted_evidence(content, opportunity[0])}; {_quoted_evidence(content, threat[0])}."
        )
    elif has_explicit_event:
        company_mentioned = bool(company_name and company_name.casefold() in combined.casefold())
        context_matches = _context_matches(combined, verified_context or {})
        if not company_mentioned and not context_matches:
            classification = "unknown"
            reasons.append(
                "A reported event appears, but the evidence does not connect it to the company or its verified business context; "
                "classification remains unknown."
            )
        elif opportunity:
            classification = "opportunity"
            reasons.append(
                f"Opportunity classification is based on the reported change {_quoted_evidence(content, opportunity[0])}."
            )
        elif threat:
            classification = "threat"
            reasons.append(
                f"Threat classification is based on the reported adverse change {_quoted_evidence(content, threat[0])}."
            )
        else:
            classification = "neutral"
            reasons.append(
                f"Neutral development classification is based on the reported update {_quoted_evidence(content, neutral[0])}."
            )
    else:
        classification = "unknown"
        reasons.append("No distinct development is supported by the collected content; classification remains unknown.")

    context_matches = _context_matches(combined, verified_context or {})
    if context_matches:
        service_match = "products_and_services" in context_matches
        base_score = max(CONTEXT_FIELD_WEIGHT[field] for field in context_matches)
        additional_context = len(context_matches) > 1
        score = min(80, base_score + (10 if additional_context else 0) + (15 if has_explicit_event else 0))
        if is_baseline:
            score = min(score, 45)
        matched = "; ".join(
            f"{field.replace('_', ' ')} phrase '{phrase}'"
            for field, phrase in sorted(context_matches.items())
        )
        reason = "verified service/business-context" if service_match else "verified business-context"
        reasons.append(
            f"Strategic relevance score {score}/100: collected text matches {reason} ({matched}); "
            f"supporting text: {_quoted_evidence(content, next(iter(context_matches.values())))}."
            + (" Baseline-page relevance is capped because the page reports no new development." if is_baseline else "")
        )
    else:
        score = None
        reasons.append(
            "Strategic relevance is unknown: the content does not match a specific verified company service, industry, or customer segment."
        )

    if len(content.strip()) < 80 or not record.title:
        evidence_strength = "unknown"
        reasons.append("Evidence strength is unknown because the collected title/content is too limited.")
    elif record.published_at and has_explicit_event:
        evidence_strength = "strong"
        reasons.append("Evidence strength is strong: a reported event and explicit publication date are present.")
    elif has_explicit_event:
        evidence_strength = "moderate"
        reasons.append("Evidence strength is moderate: the collected text contains a distinct reported event.")
    else:
        evidence_strength = "weak"
        reasons.append("Evidence strength for a development is weak because no distinct event is stated.")

    if classification in {"opportunity", "threat"}:
        impact_signals = _matches(combined, HIGH_IMPACT_SIGNALS)
        impact_level = "high" if impact_signals else (
            "medium" if _matches(combined, MEDIUM_IMPACT_SIGNALS) else "unknown"
        )
        if impact_level == "unknown":
            reasons.append("Business impact is unknown because the evidence does not state consequence or scale.")
        else:
            reasons.append(
                f"Business impact is {impact_level}, based on {_quoted_evidence(content, impact_signals[0] if impact_signals else _matches(combined, MEDIUM_IMPACT_SIGNALS)[0])}."
            )
    elif classification == "neutral" and information_type == "development":
        impact_level = "low" if _matches(combined, LOW_IMPACT_SIGNALS) else "unknown"
    else:
        impact_level = "unknown"

    urgency_level, urgency_reason = _explicit_urgency(combined, information_type)
    if urgency_reason:
        reasons.append(f"Urgency is {urgency_level}: {urgency_reason}.")
    else:
        reasons.append("Urgency is unknown because there is no explicit time-bound event, deadline, policy date, or required immediate action.")

    if information_type == "baseline":
        novelty_status = "general_company_information"
        event_summary = None
    elif information_type == "unknown":
        novelty_status = "unknown"
        event_summary = None
    elif record.published_at and (datetime.now(timezone.utc) - _utc(record.published_at)).days > 365:
        novelty_status = "historical_information"
        event_summary = record.title.strip() or None
        reasons.append("The explicit publication date is more than one year old; this is labeled historical, not a new development.")
    else:
        novelty_status = "new_development"
        event_summary = record.title.strip() or None

    business_area = None
    if context_matches:
        field = max(context_matches, key=lambda item: CONTEXT_FIELD_WEIGHT[item])
        business_area = {
            "products_and_services": "Products and services",
            "industry": "Industry",
            "target_customer_segments": "Target customers",
        }[field]
    recency_score = None
    if record.published_at:
        age_days = max(0, (datetime.now(timezone.utc) - _utc(record.published_at)).days)
        recency_score = max(0, 100 - round(100 * age_days / 365))
        reasons.append(
            f"Publication-date recency score is {recency_score}/100 using an explicit date and a 365-day linear decay; discovery time is not used as publication time."
        )
    recommended_action = None
    if information_type == "development" and classification in {"opportunity", "threat"}:
        if record.verification_status.casefold() == "verified":
            direction = "risk" if classification == "threat" else "opportunity"
            area = business_area or "the affected business area"
            recommended_action = (
                f"Review whether this verified {direction} changes exposure or plans for {area.lower()}."
            )
            reasons.append("The management consideration is conditional and tied to this evidence; it does not assume a company priority.")

    return RecordAnalysis(
        intelligence_classification=classification,
        information_type=information_type,
        strategic_relevance_score=score,
        business_impact_level=impact_level,
        urgency_level=urgency_level,
        evidence_strength=evidence_strength,
        analysis_explanation=" ".join(reasons),
        novelty_status=novelty_status,
        event_summary=event_summary,
        business_area=business_area,
        recency_score=recency_score,
        recommended_action=recommended_action,
    )


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _duplicate_evidence(left: IntelligenceRecord, right: IntelligenceRecord) -> bool:
    if _normalize_text(left.title) != _normalize_text(right.title):
        return False
    left_tokens, right_tokens = set(_normalize_text(left.content).split()), set(_normalize_text(right.content).split())
    if not left_tokens or not right_tokens:
        return False
    overlap = len(left_tokens & right_tokens) / max(1, len(left_tokens | right_tokens))
    return overlap >= 0.85


def analyze_company_intelligence(
    session: Session,
    company_id: int,
) -> IntelligenceAnalysisSummary:
    """Re-analyze records using verified profile context, updating analysis fields only."""
    company = session.get(Company, company_id)
    if company is None:
        raise CompanyMissingError
    facts = list(
        session.scalars(
            select(CompanyProfileFact).where(
                CompanyProfileFact.company_id == company_id,
                CompanyProfileFact.status == "verified",
                CompanyProfileFact.field_name.in_(CONTEXT_FIELDS),
            )
        ).all()
    )
    verified_context = _verified_context_phrases(facts)
    records = tuple(
        session.scalars(
            select(IntelligenceRecord)
            .where(IntelligenceRecord.company_id == company_id)
            .order_by(IntelligenceRecord.id)
        ).all()
    )
    analyzed_at = datetime.now(timezone.utc)
    analyzed_records: list[IntelligenceRecord] = []
    for record in records:
        analysis = analyze_record(
            record,
            company_name=company.name,
            verified_context=verified_context,
        )
        record.intelligence_classification = analysis.intelligence_classification
        record.information_type = analysis.information_type
        record.strategic_relevance_score = analysis.strategic_relevance_score
        record.business_impact_level = analysis.business_impact_level
        record.urgency_level = analysis.urgency_level
        record.evidence_strength = analysis.evidence_strength
        record.analysis_explanation = analysis.analysis_explanation
        record.analysis_updated_at = analyzed_at
        record.novelty_status = analysis.novelty_status
        record.event_summary = analysis.event_summary
        record.business_area = analysis.business_area
        record.recency_score = analysis.recency_score
        record.recommended_action = analysis.recommended_action

        if analysis.novelty_status == "new_development":
            prior_same_url = next((
                prior for prior in reversed(analyzed_records)
                if prior.information_type == "development"
                and prior.evidence_url.casefold().rstrip("/") == record.evidence_url.casefold().rstrip("/")
            ), None)
            duplicate = next((prior for prior in analyzed_records if _duplicate_evidence(prior, record)), None)
            if prior_same_url and prior_same_url.content != record.content:
                record.novelty_status = "updated_development"
                record.analysis_explanation += " This URL contains a changed snapshot of an earlier development; the earlier record remains preserved."
            elif duplicate:
                record.novelty_status = "duplicate_evidence"
                record.analysis_explanation += f" This evidence substantially overlaps record {duplicate.id}; both source records are preserved."
        analyzed_records.append(record)
    session.flush()
    return IntelligenceAnalysisSummary(
        company_id=company_id,
        records_analyzed=len(records),
        records=records,
    )
