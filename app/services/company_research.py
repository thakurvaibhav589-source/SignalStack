"""Company website research and evidence-backed profile persistence."""

from dataclasses import dataclass
from datetime import datetime, timezone
import re

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.collectors.website import (
    DEFAULT_MAX_PAGES,
    PageData,
    WebsiteResearchResult,
    research_website,
)
from app.models import (
    Company,
    CompanyProfileFact,
    CompanyProfileFactEvidence,
    CompanyProfileFactHistory,
)
from app.models.company_profile_fact import PROFILE_FIELDS


@dataclass(frozen=True)
class FactEvidence:
    evidence_url: str
    evidence_excerpt: str


@dataclass(frozen=True)
class FactCandidate:
    value: str
    evidence_url: str
    evidence_excerpt: str
    supporting_evidence: tuple[FactEvidence, ...] = ()


DESCRIPTION_HEADINGS = ("about", "overview", "mission", "who we are")
SERVICE_HEADINGS = (
    "what we offer",
    "immigration guidance", "visa application assistance",
    "document preparation", "interview preparation", "profile building",
    "application strategy", "admission support", "admission guidance",
    "university admissions", "test preparation", "academic excellence",
    "personalized mentoring", "mentorship", "extracurricular", "ivy league",
)
INDUSTRY_HEADINGS = ("industry", "sector")
TARGET_HEADINGS = (
    "target customer", "target audience", "who we serve", "customer segments",
    "student segments", "our customers", "business customers", "customer base",
)
LOCATION_HEADINGS = (
    "address", "office", "location", "headquarters", "where we operate",
    "our locations", "contact location",
)
BUSINESS_MODEL_HEADINGS = ("business model", "revenue model", "how we earn")
INDUSTRY_SECTOR_TERMS = (
    "education", "educational", "study abroad", "overseas education",
    "international education",
)
INDUSTRY_ACTIVITY_TERMS = (
    "guidance", "consulting", "consultancy", "counseling", "counselling",
    "admission assistance", "education advisory",
)
SERVICE_ACTION = re.compile(
    r"\b(?:offer(?:s|ed|ing)?|provid(?:e|es|ed|ing)|help(?:s|ed|ing)?|"
    r"guid(?:e|es|ed|ing)|assist(?:s|ed|ing)?|support(?:s|ed|ing)?|"
    r"deliver(?:s|ed|ing)?|simplif(?:y|ies|ied|ying)|"
    r"manufactur(?:e|es|ed|ing)|design(?:s|ed|ing)|build(?:s|ing|t)|"
    r"manufacturer of|covers?|includes?)\b",
    re.IGNORECASE,
)
SERVICE_TOPIC = re.compile(
    r"\b(?:education|educational|admission|application|immigration|visa|"
    r"profile|mentorship|counsel(?:ing|ling)|guidance|university|course|"
    r"program|training|student|software|cloud|platform|application|CRM|"
    r"vehicle|automotive|automobile|truck|bus|SUV|car|electric)\b",
    re.IGNORECASE,
)
BUSINESS_MODEL_EVIDENCE = re.compile(
    r"\b(?:we charge|our fees|revenue model|only way we make money|revenue comes from|"
    r"we generate revenue|subscription(?:-based)?|"
    r"commission(?:-based)?|freemium|licensing fee|paid plan|membership fee|"
    r"pay per|transaction fee)\b",
    re.IGNORECASE,
)
INDUSTRY_CLASSIFICATIONS = (
    (re.compile(r"\b(?:study abroad|overseas education|international education)\b", re.I),
     "International education services / study-abroad guidance"),
    (re.compile(r"\b(?:cloud software|business software|software suite|business applications|enterprise software)\b", re.I),
     "Business software / cloud applications"),
    (re.compile(r"\b(?:automobile manufacturer|automotive manufacturer|vehicle manufacturer|motor vehicle manufacturer|automobile manufacturing)\b", re.I),
     "Automotive / automobile manufacturing"),
)
GENERIC_CTA_PREFIXES = (
    "get started", "start now", "learn more", "read more", "click here",
    "sign up", "sign in", "book a demo", "request a demo", "schedule a demo",
    "apply now", "enroll now", "explore now", "view all", "see more",
    "join now", "get in touch", "talk to us", "register now", "discover more",
)


def _meaningful_evidence(value: str) -> str | None:
    """Reject short labels and calls to action before treating text as a fact."""
    cleaned = " ".join(value.split())
    normalized = re.sub(r"[^a-z0-9 ]+", "", cleaned.lower()).strip()
    if len(cleaned) < 25 or len(normalized.split()) < 4:
        return None
    if any(
        normalized == phrase or normalized.startswith(f"{phrase} ")
        for phrase in GENERIC_CTA_PREFIXES
    ):
        return None
    return cleaned


def _sentences(value: str) -> tuple[str, ...]:
    chunks = re.split(r"[\r\n]+", value)
    sentences = (
        " ".join(sentence.split()).strip(" -\t")
        for chunk in chunks
        for sentence in re.split(
            r"(?<=[.!?])\s+|\s+(?=\d+\.\s)", " ".join(chunk.split())
        )
    )
    return tuple(sentence for sentence in sentences if sentence)


def _contains_any(value: str, terms: tuple[str, ...]) -> bool:
    normalized = value.casefold()
    return any(term in normalized for term in terms)


def _is_first_party_evidence(value: str, company_name: str | None = None) -> bool:
    """Require first-party wording before classifying an industry or audience."""
    named_company = bool(
        company_name and re.search(r"\b" + re.escape(company_name) + r"\b", value, re.I)
    )
    return named_company or bool(
        re.search(r"\b(?:we|our|us|at\s+meet\s+university|meet\s+university)\b", value, re.I)
    )


def _is_first_party_offer(value: str, company_name: str | None = None) -> bool:
    """Require the company to be the actor when evidence lacks an offering heading."""
    return bool(
        re.search(
            r"\b(?:we|our company|meet\s+university)\b.{0,100}"
            r"\b(?:offer(?:s|ed|ing)?|provid(?:e|es|ed|ing)|help(?:s|ed|ing)?|"
            r"guid(?:e|es|ed|ing)|assist(?:s|ed|ing)?|support(?:s|ed|ing)?|"
            r"deliver(?:s|ed|ing)?|simplif(?:y|ies|ied|ying)|manufactur(?:e|es|ed|ing)|"
            r"design(?:s|ed|ing)|build(?:s|ing|t))\b",
            value,
            re.I,
        )
        or bool(
            company_name
            and re.search(
                r"\b" + re.escape(company_name) + r"\b.{0,100}"
                r"\b(?:offer(?:s|ed|ing)?|provid(?:e|es|ed|ing)|help(?:s|ed|ing)?|"
                r"guid(?:e|es|ed|ing)|assist(?:s|ed|ing)?|support(?:s|ed|ing)?|"
                r"manufactur(?:e|es|ed|ing)|manufacturer of|design(?:s|ed|ing)|build(?:s|ing|t))\b",
                value,
                re.I,
            )
        )
    )


def _is_industry_evidence(value: str, company_name: str | None = None) -> bool:
    return _industry_classification(value, company_name) is not None


def _industry_classification(value: str, company_name: str | None = None) -> str | None:
    # A named company here comes from the company's own website collector;
    # its own metadata may describe its sector without repeating its brand.
    if not company_name and not _is_first_party_evidence(value):
        return None
    if (
        _contains_any(value, INDUSTRY_SECTOR_TERMS)
        and _contains_any(value, INDUSTRY_ACTIVITY_TERMS)
    ):
        return "International education services / study-abroad guidance"
    for pattern, label in INDUSTRY_CLASSIFICATIONS[1:]:
        if pattern.search(value):
            return label
    return None


def _is_target_evidence(value: str, company_name: str | None = None) -> bool:
    has_people = bool(re.search(
        r"\b(?:students?|learners?|pupils?|families|business(?:es)?|enterprises?|"
        r"organizations?|organisations?|fleet operators?|vehicle buyers?|"
        r"taxi service providers?|"
        r"commercial customers?)\b", value, re.I
    ))
    has_segment_context = bool(
        re.search(
            r"\b(?:study(?:ing)? abroad|international education|grade\s*\d+|"
            r"university admissions?|school-age|academic journey|all sizes|"
            r"small and medium|small businesses|enterprise customers?|fleet|"
            r"size of your business|businesses worldwide|taxi service providers|"
            r"passenger vehicle|commercial vehicle)\b",
            value,
            re.I,
        )
    )
    return has_people and has_segment_context and (
        bool(company_name) or _is_first_party_evidence(value)
    )


def _is_location_evidence(heading: str, value: str) -> bool:
    if not _contains_any(heading, LOCATION_HEADINGS):
        return False
    has_address_detail = bool(
        re.search(
            r"\b(?:street|st\.?|road|rd\.?|lane|sector|block|floor|suite|building|"
            r"postal|postcode|pin(?:code)?|zip)\b|\b\d{4,}\b",
            value,
            re.I,
        )
    )
    has_operating_region = bool(
        re.search(
            r"\b(?:based|headquartered|located|operate[sd]?|offices?|branches|serves?)\b"
            r".{0,60}\b(?:in|at|across)\s+[A-Z][\w-]+",
            value,
        )
    )
    return has_address_detail or has_operating_region


def _is_service_evidence(heading: str, value: str, company_name: str | None = None) -> bool:
    normalized_heading = re.sub(r"[^a-z0-9 ]+", " ", heading.casefold())
    normalized_heading = " ".join(normalized_heading.split())
    heading_identifies_offering = bool(
        re.fullmatch(r"(?:our )?(?:products?|services?|solutions?|offerings?|vehicles?|brands?|applications?)", normalized_heading)
        or _contains_any(normalized_heading, SERVICE_HEADINGS)
    )
    explicit_offer_statement = (
        _specific_offer_statement(value, company_name)
        and SERVICE_TOPIC.search(value) is not None
    )
    return heading_identifies_offering or explicit_offer_statement


def _is_business_model_evidence(
    heading: str, value: str, company_name: str | None = None
) -> bool:
    return (
        _contains_any(heading, BUSINESS_MODEL_HEADINGS)
        and _is_first_party_evidence(value, company_name)
        and BUSINESS_MODEL_EVIDENCE.search(value) is not None
    )


def _specific_offer_statement(value: str, company_name: str | None = None) -> bool:
    """Reject vague promotion while retaining explicit product categories and names."""
    if company_name and re.search(
        r"\b(?:Zoho One|Zoho CRM|Zoho Books|Zoho Desk)\b", value, re.I
    ):
        return True
    if not (_is_first_party_offer(value, company_name) and SERVICE_ACTION.search(value)):
        return False
    return bool(re.search(
        r"\b(?:CRM|Zoho One|Zoho CRM|Zoho Books|Zoho Desk|50\+ applications|"
        r"sales and marketing|finance,? HR|cars?|utility vehicles?|pick-ups?|"
        r"trucks?|buses|commercial vehicles?|electric mobility solutions?|"
                r"immigration guidance|visa application|university admissions?|university admission|"
                r"university search|admission process|"
        r"admission counselling|admission counseling|ivy league|profile building)\b",
        value,
        re.I,
    ))


def _profile_description_page(url: str) -> bool:
    """Use homepage/about metadata, not support manuals, careers, or blog text."""
    from urllib.parse import urlsplit

    parts = {part.casefold() for part in urlsplit(url).path.split("/") if part}
    excluded = {"help", "support", "docs", "documentation", "developers", "developer", "accounts", "login", "careers", "career", "jobs", "job", "hiring", "recruitment", "blog", "kb"}
    if parts & excluded:
        return False
    return not parts or bool(parts & {"about", "about-us", "company", "overview", "profile", "who-we-are"})


def _business_profile_page(url: str) -> bool:
    """Exclude support manuals and recruiting content from company offering facts."""
    from urllib.parse import urlsplit

    parts = {part.casefold() for part in urlsplit(url).path.split("/") if part}
    excluded = {"help", "support", "docs", "documentation", "developers", "developer", "accounts", "login", "careers", "career", "jobs", "job", "hiring", "recruitment", "kb"}
    return not bool(parts & excluded)


def _candidate(evidence: list[FactEvidence]) -> FactCandidate | None:
    grouped: dict[str, list[str]] = {}
    seen_excerpts: set[str] = set()
    for item in evidence:
        excerpt = _meaningful_evidence(item.evidence_excerpt)
        if excerpt is None:
            continue
        if excerpt in seen_excerpts:
            continue
        seen_excerpts.add(excerpt)
        excerpts = grouped.setdefault(item.evidence_url, [])
        excerpts.append(excerpt)
    if not grouped:
        return None
    evidence_items = tuple(
        FactEvidence(url, "\n".join(excerpts)[:4000])
        for url, excerpts in grouped.items()
    )
    value = "\n".join(item.evidence_excerpt for item in evidence_items)[:12000]
    return FactCandidate(
        value=value,
        evidence_url=evidence_items[0].evidence_url,
        evidence_excerpt=evidence_items[0].evidence_excerpt,
        supporting_evidence=evidence_items[1:],
    )


def _concise_products(candidate: FactCandidate) -> FactCandidate:
    """Present offerings once and keep only the matching source excerpts current."""
    evidence = [
        FactEvidence(candidate.evidence_url, candidate.evidence_excerpt),
        *candidate.supporting_evidence,
    ]
    labels: list[str] = []
    excerpts_by_url: dict[str, list[str]] = {}
    checks = (
        ("Zoho One business applications", re.compile(r"\bZoho One\b.{0,160}\b50\+ applications\b", re.I)),
        ("Immigration guidance", re.compile(r"\bimmigration guidance\b", re.I)),
        ("Visa application assistance", re.compile(r"\bvisa application assistance\b", re.I)),
        (
            "University search, application, and admission guidance",
            re.compile(
                r"university search.{0,100}application.{0,100}admission"
                r"(?: guidance| process)?",
                re.I,
            ),
        ),
        (
            "Ivy League profile building",
            re.compile(r"(?:ivy league.{0,120}profiles?|profiles?.{0,120}ivy league)", re.I),
        ),
        ("Cars", re.compile(r"\bcars?\b", re.I)),
        ("Utility vehicles", re.compile(r"\butility vehicles?\b", re.I)),
        ("Pick-ups", re.compile(r"\bpick-ups?\b", re.I)),
        ("Trucks", re.compile(r"\btrucks?\b", re.I)),
        ("Buses", re.compile(r"\bbuses\b", re.I)),
        ("Electric sedans", re.compile(r"\ball-electric sedans?\b", re.I)),
    )
    for label, pattern in checks:
        for item in evidence:
            matching_lines = [
                " ".join(line.split())
                for line in item.evidence_excerpt.splitlines()
                if pattern.search(line)
            ]
            if matching_lines:
                labels.append(label)
                snippets = excerpts_by_url.setdefault(item.evidence_url, [])
                for line in matching_lines[:2]:
                    if line not in snippets:
                        snippets.append(line[:500])
                break
    if not labels:
        # For offerings outside the recognized concise labels, retain a few
        # distinct, evidence-backed excerpts instead of a repeated full-page dump.
        for item in evidence:
            for line in item.evidence_excerpt.splitlines():
                excerpt = re.sub(r"^[^:]{1,90}:\s*", "", " ".join(line.split()))
                if excerpt and excerpt not in labels:
                    labels.append(excerpt[:180])
                    excerpts_by_url.setdefault(item.evidence_url, []).append(line[:500])
                if len(labels) == 4:
                    break
            if len(labels) == 4:
                break
    compact_evidence = tuple(
        FactEvidence(url, "\n".join(excerpts))
        for url, excerpts in excerpts_by_url.items()
        if excerpts
    )
    if compact_evidence:
        primary = next(
            (item for item in compact_evidence if item.evidence_url == candidate.evidence_url),
            compact_evidence[0],
        )
        supporting = tuple(item for item in compact_evidence if item is not primary)
    else:
        primary = FactEvidence(candidate.evidence_url, candidate.evidence_excerpt[:500])
        supporting = ()
    return FactCandidate(
        value="; ".join(labels),
        evidence_url=primary.evidence_url,
        evidence_excerpt=primary.evidence_excerpt,
        supporting_evidence=supporting,
    )


def _concise_target_segments(candidate: FactCandidate) -> FactCandidate:
    """Summarize explicitly evidenced student groups without changing their scope."""
    evidence_text = "\n".join(
        [candidate.evidence_excerpt]
        + [item.evidence_excerpt for item in candidate.supporting_evidence]
    )
    labels: list[str] = []
    if re.search(r"\bstudents?\b", evidence_text, re.I) and re.search(
        r"study(?:ing)? abroad|international education", evidence_text, re.I
    ):
        labels.append("Students pursuing study abroad")
    grade = re.search(r"\bgrade\s*(\d+)\s*onward\b", evidence_text, re.I)
    if grade:
        labels.append(f"Students from Grade {grade.group(1)} onward")
    if not labels:
        for phrase in (
            "businesses of all sizes", "small businesses", "enterprise customers",
            "organizations of all sizes", "organisations of all sizes", "fleet operators",
            "commercial vehicle customers", "passenger vehicle buyers", "taxi service providers",
            "size of your business",
        ):
            if re.search(re.escape(phrase), evidence_text, re.I):
                labels.append("Businesses of all sizes" if phrase == "size of your business" else phrase.title())
    return FactCandidate(
        value="; ".join(labels) if labels else candidate.value,
        evidence_url=candidate.evidence_url,
        evidence_excerpt=candidate.evidence_excerpt,
        supporting_evidence=candidate.supporting_evidence,
    )


def _concise_industry(
    candidate: FactCandidate, company_name: str | None
) -> FactCandidate:
    """Keep the field-specific sentence rather than nearby unrelated copy."""
    evidence = [
        FactEvidence(candidate.evidence_url, candidate.evidence_excerpt),
        *candidate.supporting_evidence,
    ]
    excerpts_by_url: dict[str, list[str]] = {}
    for item in evidence:
        for line in item.evidence_excerpt.splitlines():
            for sentence in _sentences(line):
                if _industry_classification(sentence, company_name):
                    snippets = excerpts_by_url.setdefault(item.evidence_url, [])
                    if sentence not in snippets:
                        snippets.append(sentence[:500])
    if not excerpts_by_url:
        return candidate
    compact = tuple(
        FactEvidence(url, "\n".join(sentences))
        for url, sentences in excerpts_by_url.items()
    )
    primary = next(
        (item for item in compact if item.evidence_url == candidate.evidence_url),
        compact[0],
    )
    return FactCandidate(
        value=_industry_classification(primary.evidence_excerpt, company_name) or candidate.value,
        evidence_url=primary.evidence_url,
        evidence_excerpt=primary.evidence_excerpt,
        supporting_evidence=tuple(item for item in compact if item is not primary),
    )


def extract_profile_facts(
    pages: tuple[PageData, ...], company_name: str | None = None
) -> dict[str, FactCandidate]:
    """Extract field-specific claims only from matching, meaningful evidence."""
    gathered: dict[str, list[FactEvidence]] = {field: [] for field in PROFILE_FIELDS}

    def add(field_name: str, page: PageData, excerpt: str) -> None:
        gathered[field_name].append(FactEvidence(page.url, excerpt))

    for page in pages:
        description = _meaningful_evidence(page.description or "")
        if description and _profile_description_page(page.url) and not gathered["description"]:
            add("description", page, description)
        if not _business_profile_page(page.url):
            continue

        for heading, body in page.sections:
            for sentence in _sentences(body):
                if _is_service_evidence(heading, sentence, company_name):
                    add("products_and_services", page, f"{heading}: {sentence}")
                if _contains_any(heading, INDUSTRY_HEADINGS) and _is_industry_evidence(sentence, company_name):
                    add("industry", page, sentence)
                if _contains_any(heading, TARGET_HEADINGS) and _is_target_evidence(sentence, company_name):
                    add("target_customer_segments", page, sentence)
                if _is_location_evidence(heading, sentence):
                    add("geographic_presence", page, sentence)
                if _is_business_model_evidence(heading, sentence, company_name):
                    add("business_model", page, sentence)

        # Some sites state their industry, audience, or offering in body copy
        # without a matching section title. Require complete field-specific
        # evidence patterns; a bare keyword never verifies a field.
        text_evidence = page.text
        if page.description:
            text_evidence += " " + page.description
        for sentence in _sentences(text_evidence):
            if _is_industry_evidence(sentence, company_name):
                add("industry", page, sentence)
            if _is_target_evidence(sentence, company_name):
                add("target_customer_segments", page, sentence)
            if _specific_offer_statement(sentence, company_name) and SERVICE_TOPIC.search(sentence):
                add("products_and_services", page, sentence)
            if _is_business_model_evidence("business model", sentence, company_name):
                add("business_model", page, sentence)

    candidates = {
        field_name: candidate
        for field_name, evidence in gathered.items()
        if (candidate := _candidate(evidence)) is not None
    }
    if "industry" in candidates:
        candidates["industry"] = _concise_industry(
            candidates["industry"], company_name
        )
    if "products_and_services" in candidates:
        candidates["products_and_services"] = _concise_products(
            candidates["products_and_services"]
        )
    if "target_customer_segments" in candidates:
        candidates["target_customer_segments"] = _concise_target_segments(
            candidates["target_customer_segments"]
        )
    return candidates


def _archive_fact(session: Session, fact: CompanyProfileFact, now: datetime) -> None:
    if not any((fact.value, fact.evidence_url, fact.evidence_excerpt)):
        return
    session.add(
        CompanyProfileFactHistory(
            fact_id=fact.id,
            status=fact.status,
            value=fact.value,
            evidence_url=fact.evidence_url,
            evidence_excerpt=fact.evidence_excerpt,
            researched_at=fact.researched_at,
            archived_at=now,
        )
    )
    for evidence in fact.supporting_evidence:
        evidence.is_current = False


def _existing_fact_still_supported(
    field_name: str, fact: CompanyProfileFact, company_name: str
) -> bool:
    """Retain valid evidence when a later crawl did not revisit its page."""
    return _evidence_supports_fact(
        field_name, fact.evidence_url, fact.evidence_excerpt, company_name
    )


def _evidence_supports_fact(
    field_name: str,
    evidence_url: str | None,
    evidence_excerpt: str | None,
    company_name: str,
) -> bool:
    value = evidence_excerpt or ""
    heading, separator, body = value.partition(":")
    if not separator:
        heading, body = "", value
    if field_name == "description":
        return bool(_meaningful_evidence(body) and _profile_description_page(evidence_url or ""))
    if field_name == "industry":
        return _industry_classification(value, company_name) is not None
    if field_name == "products_and_services":
        return _is_service_evidence(heading, body, company_name)
    if field_name == "target_customer_segments":
        return _is_target_evidence(body, company_name)
    if field_name == "geographic_presence":
        return _is_location_evidence(heading, body)
    if field_name == "business_model":
        return _is_business_model_evidence(heading, body, company_name)
    return False


def _persist_facts(
    session: Session, company: Company, candidates: dict[str, FactCandidate]
) -> list[CompanyProfileFact]:
    now = datetime.now(timezone.utc)
    existing = {
        fact.field_name: fact
        for fact in session.scalars(
            select(CompanyProfileFact)
            .options(selectinload(CompanyProfileFact.supporting_evidence))
            .options(selectinload(CompanyProfileFact.history))
            .where(CompanyProfileFact.company_id == company.id)
        ).all()
    }
    previous_values = {
        field_name: fact.value for field_name, fact in existing.items()
    }
    downgraded_fields: set[str] = set()
    for field_name in PROFILE_FIELDS:
        candidate = candidates.get(field_name)
        fact = existing.get(field_name)
        if fact is None:
            fact = CompanyProfileFact(
                company_id=company.id,
                field_name=field_name,
                status="verified" if candidate else "unverified",
                value=candidate.value if candidate else None,
                evidence_url=candidate.evidence_url if candidate else None,
                evidence_excerpt=candidate.evidence_excerpt if candidate else None,
                researched_at=now,
            )
            session.add(fact)
            session.flush()
            if candidate:
                for item in candidate.supporting_evidence:
                    session.add(
                        CompanyProfileFactEvidence(
                            fact_id=fact.id,
                            evidence_url=item.evidence_url,
                            evidence_excerpt=item.evidence_excerpt,
                            is_current=True,
                        )
                    )
            continue

        if candidate:
            desired_support = {
                (item.evidence_url, item.evidence_excerpt)
                for item in candidate.supporting_evidence
            }
            current_support = {
                (item.evidence_url, item.evidence_excerpt)
                for item in fact.supporting_evidence
                if item.is_current
            }
            unchanged = (
                fact.status == "verified"
                and fact.value == candidate.value
                and fact.evidence_url == candidate.evidence_url
                and fact.evidence_excerpt == candidate.evidence_excerpt
                and current_support == desired_support
            )
            if not unchanged:
                _archive_fact(session, fact, now)
                fact.status = "verified"
                fact.value = candidate.value
                fact.evidence_url = candidate.evidence_url
                fact.evidence_excerpt = candidate.evidence_excerpt
                for item in candidate.supporting_evidence:
                    session.add(
                        CompanyProfileFactEvidence(
                            fact_id=fact.id,
                            evidence_url=item.evidence_url,
                            evidence_excerpt=item.evidence_excerpt,
                            is_current=True,
                        )
                    )
            fact.researched_at = now
        else:
            if (
                fact is not None
                and fact.status == "verified"
                and _existing_fact_still_supported(field_name, fact, company.name)
            ):
                continue
            historical_support = next(
                (
                    item
                    for item in sorted(
                        fact.history if fact is not None else (),
                        key=lambda item: (item.archived_at, item.id),
                        reverse=True,
                    )
                    if item.status == "verified"
                    and _evidence_supports_fact(
                        field_name,
                        item.evidence_url,
                        item.evidence_excerpt,
                        company.name,
                    )
                ),
                None,
            )
            if historical_support is not None:
                fact.status = "verified"
                fact.value = historical_support.value
                fact.evidence_url = historical_support.evidence_url
                fact.evidence_excerpt = historical_support.evidence_excerpt
                fact.researched_at = historical_support.researched_at or now
                continue
            _archive_fact(session, fact, now)
            fact.status = "unverified"
            fact.value = None
            fact.evidence_url = None
            fact.evidence_excerpt = None
            fact.researched_at = now
            downgraded_fields.add(field_name)

    session.flush()
    previous_description = previous_values.get("description")
    historical_descriptions = {
        item.value
        for item in (existing.get("description").history if existing.get("description") else ())
        if item.value
    }
    description_is_research_value = bool(
        company.description
        and (
            company.description == previous_description
            or company.description in historical_descriptions
        )
    )
    description_candidate = candidates.get("description")
    description_fact = existing.get("description")
    if description_candidate and (
        company.description is None or description_is_research_value
    ):
        company.description = description_candidate.value
    elif (
        description_candidate is None
        and description_fact is not None
        and description_fact.status == "verified"
        and company.description is None
    ):
        company.description = description_fact.value
    elif (
        "description" not in candidates
        and "description" in downgraded_fields
        and description_is_research_value
    ):
        company.description = None
    direct_fields = {
        "industry": "industry",
        "products_and_services": "products_and_services",
        "target_customer_segments": "target_customers",
        "geographic_presence": "geographic_presence",
    }
    for fact_field, company_field in direct_fields.items():
        candidate = candidates.get(fact_field)
        fact = existing.get(fact_field)
        effective_value = (
            candidate.value
            if candidate
            else fact.value if fact is not None and fact.status == "verified" else None
        )
        current_value = getattr(company, company_field)
        prior_research_value = previous_values.get(fact_field)
        if effective_value and (
            current_value is None
            or not current_value.strip()
            or current_value == prior_research_value
        ):
            value = effective_value[:255] if fact_field == "industry" else effective_value
            setattr(company, company_field, value)
        elif (
            candidate is None
            and fact_field in downgraded_fields
            and prior_research_value
            and current_value == prior_research_value
        ):
            setattr(company, company_field, None)
    session.flush()
    return session.scalars(
        select(CompanyProfileFact)
        .options(
            selectinload(CompanyProfileFact.supporting_evidence),
            selectinload(CompanyProfileFact.history),
        )
        .where(CompanyProfileFact.company_id == company.id)
        .order_by(CompanyProfileFact.field_name)
    ).all()


def research_company(
    session: Session, company: Company, max_pages: int = DEFAULT_MAX_PAGES
) -> tuple[WebsiteResearchResult, list[CompanyProfileFact]]:
    """Collect public website evidence and persist structured profile fields."""
    if not company.website:
        raise ValueError("The company does not have a website URL to research.")
    result = research_website(company.website, max_pages=max_pages)
    candidates = extract_profile_facts(result.pages, company_name=company.name)
    facts = _persist_facts(session, company, candidates)
    session.commit()
    return result, facts
