"""Find public, evidence-backed source candidates without approving them."""

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collectors.public_search import (
    PublicSearchMetrics,
    PublicSearchResult,
    search_public_web,
)
from app.collectors.website import WebsiteResearchResult, research_website
from app.models import (
    Company,
    CompanyInterview,
    CompanyProfileFact,
    IntelligenceSource,
    InterviewResponse,
)
from app.services.source_management import (
    CompanyMissingError,
    create_source,
)


SEARCH_CATEGORIES = ("customers", "competitors", "market")
MAX_RESULTS_PER_CATEGORY = 8
MAX_SAVED_PER_CATEGORY = 4
MAX_ERRORS = 50
logger = logging.getLogger(__name__)
STOP_WORDS = {
    "about", "after", "also", "been", "being", "business", "company", "could",
    "from", "have", "into", "more", "most", "other", "over", "same", "some",
    "such", "than", "that", "their", "there", "these", "they", "this", "those",
    "through", "using", "very", "what", "when", "where", "which", "while",
    "with", "within", "would", "your", "will", "should", "about", "customer",
    "customers", "competitor", "competitors", "market", "markets", "industry",
    "industries", "report", "reports", "study", "studies", "case", "cases",
}
CATEGORY_SIGNALS = {
    "customers": (
        "customer", "client", "testimonial", "case study", "case studies",
        "success story", "customer story", "customer stories", "reviews",
        "review", "forum", "student feedback", "trustpilot", "reddit",
        "quora", "google reviews", "glassdoor", "complaint",
        "student satisfaction", "student experience", "student choice",
        "international students", "prospective students",
    ),
    "competitors": (
        "competitor", "alternative", "alternatives", "versus", "comparison",
        "compare", "compared", "competition", "competing", "top consultants",
        "leading consultants", "education consultancy", "education consultant",
        "overseas education consultant", "study abroad consultant", "admissions consulting",
        "college counselor", "admission counselor",
        "competitive analysis", "competitive landscape", "consultancy comparison",
    ),
    "market": (
        "market", "industry", "sector", "trend", "trends", "outlook", "forecast",
        "report", "analysis", "research", "regulation", "regulatory", "policy",
        "higher education", "international education", "study abroad industry",
        "news", "guideline", "government", "circular", "official notice",
    ),
}
TRACKING_QUERY_KEYS = {
    "fbclid", "gclid", "mc_cid", "mc_eid",
}


@dataclass(frozen=True)
class DiscoveryCandidate:
    name: str
    url: str
    category: str
    reason: str
    source_type: str = "unspecified"
    credibility: float | None = None
    alternate_urls: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceDiscoverySummary:
    company_id: int
    raw_provider_results: int
    rejected_for_relevance: int
    candidates_discovered: int
    rejected_for_access: int
    new_candidates_saved: int
    duplicates_skipped: int
    sources: tuple[IntelligenceSource, ...]
    errors: tuple[str, ...]


def normalize_source_url(url: str) -> str:
    """Canonicalize superficial URL variations for per-company duplicate checks."""
    parsed = urlsplit(url.strip())
    host = (parsed.hostname or "").lower().removeprefix("www.")
    port = parsed.port
    if port and not ((parsed.scheme.lower() == "https" and port == 443) or (parsed.scheme.lower() == "http" and port == 80)):
        host = f"{host}:{port}"
    path = parsed.path.rstrip("/") or "/"
    filtered_query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in TRACKING_QUERY_KEYS
    ]
    return urlunsplit(("https", host, path, urlencode(sorted(filtered_query)), ""))


def _source_type(category: str, name: str, url: str, reason: str = "") -> str:
    """Label the format/ownership of a source only when its evidence is clear."""
    text = f"{name} {url} {reason}".casefold()
    host = (urlsplit(url).hostname or "").casefold().removeprefix("www.")
    if category == "internal":
        if any(term in text for term in ("testimonial", "customer story", "customer stories")):
            return "company_published_testimonial"
        if "case stud" in text:
            return "customer_case_study"
        return "official_company_website"
    if category == "competitors":
        return "competitor_official_website"
    if category == "customers":
        if host in {"reddit.com", "quora.com"} or "forum" in text or "discussion" in text:
            return "public_discussion"
        if any(term in text for term in ("g2", "gartner", "trustpilot", "reviews", "review platform")):
            return "review_platform"
        if "testimonial" in text:
            return "company_published_testimonial"
        if "case stud" in text or "customer story" in text:
            return "customer_case_study"
        return "unspecified"
    if category == "market":
        if any(term in host for term in ("gov", "gov.in", "gc.ca")) or "government" in text or "regulat" in text:
            return "regulatory_source"
        if "doi.org" in host or "crossref" in host or "openalex" in host:
            return "research_publication"
        return "industry_publication"
    return "unspecified"


def _tokens(text: str | None) -> set[str]:
    return {
        word
        for word in re.findall(r"[a-z0-9]{4,}", (text or "").casefold())
        if word not in STOP_WORDS
    }


RELEVANT_INTERVIEW_KEYS = {
    "company_overview",
    "offerings",
    "customers",
    "value_proposition",
    "markets",
    "alternatives",
}


def _completed_interview_context(session: Session, company_id: int) -> dict[str, str]:
    responses = session.scalars(
        select(InterviewResponse)
        .join(CompanyInterview, InterviewResponse.interview_id == CompanyInterview.id)
        .where(
            CompanyInterview.company_id == company_id,
            CompanyInterview.status == "completed",
            InterviewResponse.response_type.in_(("base", "follow_up")),
            InterviewResponse.response_status == "answered",
            InterviewResponse.answer != "",
        )
        .order_by(InterviewResponse.sequence_number)
    ).all()
    context: dict[str, list[str]] = {}
    for response in responses:
        if response.question_key in RELEVANT_INTERVIEW_KEYS:
            context.setdefault(response.question_key, []).append(response.answer[:1000])
    return {key: " ".join(values)[:2000] for key, values in context.items()}


def _context_keywords(text: str, limit: int = 12) -> str:
    """Select compact, non-generic business terms for search queries."""
    words = re.findall(r"[a-z0-9][a-z0-9&'-]{2,}", text.casefold())
    useful = [word.strip("&'-") for word in words]
    selected = [
        word for word in dict.fromkeys(useful)
        if word not in STOP_WORDS and len(word) >= 4
    ]
    return " ".join(selected[:limit])


def _search_queries(
    company: Company,
    verified_profile: dict[str, str],
    interview_context: dict[str, str],
) -> dict[str, str]:
    name = company.name.strip()
    products = verified_profile.get("products_and_services", "")
    customers = verified_profile.get("target_customer_segments", "")
    industry = verified_profile.get("industry", "")
    geography = verified_profile.get("geographic_presence", "")
    customer_interview = " ".join(
        filter(None, (
            interview_context.get("offerings"),
            interview_context.get("customers"),
            interview_context.get("value_proposition"),
        ))
    )
    competitor_interview = " ".join(
        filter(None, (
            interview_context.get("offerings"),
            interview_context.get("customers"),
            interview_context.get("alternatives"),
        ))
    )
    market_interview = " ".join(
        filter(None, (interview_context.get("markets"), interview_context.get("company_overview")))
    )
    customer_context = " ".join(filter(None, (
        _context_keywords(products, limit=10),
        _context_keywords(customers, limit=8),
        _context_keywords(customer_interview, limit=8),
    )))
    competitor_context = " ".join(filter(None, (
        _context_keywords(products, limit=10),
        _context_keywords(customers, limit=6),
        _context_keywords(industry, limit=6),
        _context_keywords(competitor_interview, limit=8),
    )))
    market_context = " ".join(filter(None, (
        _context_keywords(industry, limit=6),
        _context_keywords(customers, limit=5),
        _context_keywords(geography, limit=4),
        _context_keywords(market_interview, limit=8),
    )))
    return {
        "customers": (
            f'"{name}" {customer_context} customer reviews testimonials student forums '
            "case studies public feedback Trustpilot Reddit Quora"
        ).strip(),
        "competitors": (
            f'"{name}" {competitor_context} competitors alternatives "study abroad consultants" '
            '"international education consulting" competing services'
        ).strip(),
        "market": (
            f'"{industry or name}" {market_context} education industry trends report research '
            "education news policy regulation government admissions"
        ).strip(),
    }


def _has_category_signal(category: str, text: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", " ", text.casefold())
    return any(signal in normalized for signal in CATEGORY_SIGNALS[category])


def _is_contextually_relevant(
    company: Company,
    context_terms: set[str],
    category: str,
    result: PublicSearchResult,
) -> bool:
    # Category and relevance must be supported by the result's visible text,
    # not by a domain name or a URL path alone.
    search_text = " ".join((result.title, result.snippet or ""))
    if not _has_category_signal(category, search_text):
        return False
    result_terms = _tokens(search_text)
    company_terms = _tokens(company.name)
    if category == "market":
        return bool(result_terms & (context_terms or company_terms))
    # Customer evidence should mention the company or its documented business
    # context. Competitor lists often omit the searched company's name, so
    # require a specific industry/context overlap plus an explicit comparison
    # or competitor signal in the visible result text.
    if category == "competitors":
        business_terms = context_terms
        return bool(result_terms & company_terms) or bool(result_terms & business_terms)
    return bool(result_terms & company_terms) or bool(result_terms & context_terms)


def _source_reason(category: str, result: PublicSearchResult) -> str:
    reason = f"Public {category} source candidate; result title evidence: {result.title}."
    if result.provider == "OpenAlex":
        details = ", ".join(filter(None, (result.publication_type, result.publication_date, result.publisher)))
        if details:
            reason += f" OpenAlex publication details: {details}."
    snippet = result.snippet
    if snippet:
        reason += f" Provider excerpt: {snippet[:500]}"
    return reason[:2000]


def _actionable_warnings(result: WebsiteResearchResult, source_url: str) -> list[str]:
    if result.pages:
        return []
    return [f"{source_url}: {warning}" for warning in result.warnings] or [
        f"{source_url}: no publicly accessible page was returned."
    ]


def discover_company_sources(
    session: Session,
    company_id: int,
) -> SourceDiscoverySummary:
    company = session.get(Company, company_id)
    if company is None:
        raise CompanyMissingError

    completed_answers = _completed_interview_context(session, company_id)
    verified_profile = session.scalars(
        select(CompanyProfileFact).where(
            CompanyProfileFact.company_id == company_id,
            CompanyProfileFact.status == "verified",
            CompanyProfileFact.value.is_not(None),
        )
    ).all()
    verified_facts = {
        fact.field_name: (fact.value or "")
        for fact in verified_profile
        if fact.field_name in {
            "products_and_services", "target_customer_segments", "industry", "geographic_presence"
        }
    }
    context_text = " ".join(
        filter(None, (company.name, *verified_facts.values(), *completed_answers.values()))
    )
    context_terms = _tokens(context_text)
    errors: list[str] = []
    discovered: list[DiscoveryCandidate] = []
    raw_provider_results = 0
    rejected_for_relevance = 0
    rejected_for_access = 0

    existing_sources = session.scalars(
        select(IntelligenceSource).where(IntelligenceSource.company_id == company_id)
    ).all()
    existing_urls = {normalize_source_url(source.url) for source in existing_sources}
    known_internal_urls = {
        source.url for source in existing_sources if source.category == "internal"
    }

    # The company website is researched using the existing robots-aware crawler.
    internal_result = WebsiteResearchResult(pages=(), warnings=())
    if company.website:
        try:
            internal_result = research_website(
                company.website,
                max_pages=8,
                skip_urls=known_internal_urls,
            )
            for page in internal_result.pages:
                if normalize_source_url(page.url) in existing_urls:
                    continue
                page_name = page.title or (urlsplit(page.url).hostname or "Company website")
                discovered.append(
                    DiscoveryCandidate(
                        name=page_name[:255],
                        url=page.url,
                        category="internal",
                        reason=(
                            "Public company page found by the existing robots.txt-permitted "
                            "website research crawler."
                        ),
                        source_type=_source_type("internal", page_name, page.url),
                    )
                )
            errors.extend(
                warning
                for warning in internal_result.warnings
                if "denied" in warning.lower()
                or "robots.txt" in warning.lower()
                or "could not be reached" in warning.lower()
                or "timed out" in warning.lower()
                or "anti-bot" in warning.lower()
            )
        except Exception as exc:  # collection failure should not suppress public search
            detail = f"Company website research failed: {exc}"
            errors.append(detail)
            logger.warning("Source discovery company-site failure company_id=%s: %s", company_id, detail)

    company_host = (urlsplit(company.website or "").hostname or "").lower().removeprefix("www.")
    queries = _search_queries(company, verified_facts, completed_answers)
    for category in SEARCH_CATEGORIES:
        query = queries[category]
        search_metrics = PublicSearchMetrics()
        try:
            results = search_public_web(
                query,
                limit=MAX_RESULTS_PER_CATEGORY,
                category=category,
                result_filter=lambda result, category=category: _is_contextually_relevant(
                    company, context_terms, category, result
                ),
                metrics=search_metrics,
            )
        except Exception as exc:
            raw_provider_results += search_metrics.raw_provider_results
            rejected_for_relevance += search_metrics.rejected_for_relevance
            detail = f"{category} search unavailable: {exc}"
            errors.append(detail)
            logger.warning(
                "Source discovery provider failure company_id=%s category=%s: %s",
                company_id,
                category,
                exc,
            )
            continue
        raw_provider_results += search_metrics.raw_provider_results
        rejected_for_relevance += search_metrics.rejected_for_relevance

        saved_for_category = 0
        for result in results:
            if not _is_contextually_relevant(company, context_terms, category, result):
                continue
            result_host = (urlsplit(result.url).hostname or "").lower().removeprefix("www.")
            if company_host and result_host == company_host:
                continue
            discovered.append(
                DiscoveryCandidate(
                    name=result.title[:255],
                    url=result.url,
                    category=category,
                    reason=_source_reason(category, result),
                    source_type=_source_type(category, result.title, result.url, result.snippet),
                    credibility=None,
                    alternate_urls=result.alternate_urls,
                )
            )
            saved_for_category += 1
            if saved_for_category >= MAX_SAVED_PER_CATEGORY:
                break

    seen_urls = set(existing_urls)
    duplicates_skipped = 0
    candidates_discovered = 0
    saved: list[IntelligenceSource] = []

    for candidate in discovered:
        normalized = normalize_source_url(candidate.url)
        if normalized in seen_urls:
            duplicates_skipped += 1
            continue
        seen_urls.add(normalized)
        # Relevant, URL-deduplicated candidates before access verification or saving.
        candidates_discovered += 1

        if candidate.category != "internal":
            verification = WebsiteResearchResult(pages=(), warnings=())
            verified_url: str | None = None
            attempt_urls = tuple(dict.fromkeys((candidate.url, *candidate.alternate_urls)))
            for attempt_url in attempt_urls:
                try:
                    verification = research_website(attempt_url, max_pages=1)
                except Exception as exc:
                    detail = f"{attempt_url}: {exc}"
                    errors.append(detail)
                    logger.warning(
                        "Source discovery candidate access failure company_id=%s: %s",
                        company_id,
                        detail,
                    )
                    continue
                if verification.pages:
                    verified_url = verification.pages[0].url
                    if attempt_url != candidate.url:
                        errors.append(
                            f"{candidate.url}: inaccessible; a provider-listed alternate landing page was accessible."
                        )
                    break
                errors.extend(_actionable_warnings(verification, attempt_url))
            if verified_url is None:
                rejected_for_access += 1
                continue
            verified_page = verification.pages[0]
            final_url = verified_url
            page_name = verified_page.title or candidate.name
            final_normalized = normalize_source_url(final_url)
            if final_normalized != normalized and final_normalized in seen_urls:
                duplicates_skipped += 1
                continue
            seen_urls.add(final_normalized)
            candidate = DiscoveryCandidate(
                name=page_name[:255],
                url=final_url,
                category=candidate.category,
                reason=candidate.reason,
                source_type=candidate.source_type,
                credibility=candidate.credibility,
            )

        source = create_source(
            session,
            company_id,
            name=candidate.name,
            url=candidate.url,
            category=candidate.category,
            source_type=candidate.source_type,
            access_status="public_access_confirmed",
            access_checked_at=datetime.now(timezone.utc),
            reason=candidate.reason,
            credibility=candidate.credibility,
        )
        saved.append(source)

    session.flush()
    return SourceDiscoverySummary(
        company_id=company_id,
        raw_provider_results=raw_provider_results,
        rejected_for_relevance=rejected_for_relevance,
        candidates_discovered=candidates_discovered,
        rejected_for_access=rejected_for_access,
        new_candidates_saved=len(saved),
        duplicates_skipped=duplicates_skipped,
        sources=tuple(saved),
        errors=tuple(errors[:MAX_ERRORS]),
    )
