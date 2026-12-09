"""Robots-aware public search adapters with no key-based or paid providers."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import threading
import time
from collections.abc import Callable
from urllib.parse import parse_qs, quote_plus, urlencode, urldefrag, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from app.collectors.website import (
    USER_AGENT,
    CollectionError,
    RobotsPolicy,
    _read_response,
    _robots_policy,
    _validate_public_url,
)
from app.config import settings


CROSSREF_ENDPOINT = "https://api.crossref.org/works"
OPENALEX_ENDPOINT = "https://api.openalex.org/works"
GDELT_ENDPOINT = "https://api.gdeltproject.org/api/v2/doc/doc"
DUCKDUCKGO_ENDPOINT = "https://html.duckduckgo.com/html/"
DUCKDUCKGO_HOSTS = {"duckduckgo.com", "www.duckduckgo.com", "html.duckduckgo.com"}
ANTI_BOT_MARKERS = (
    "verify you are human",
    "automated requests have been detected",
    "unusual traffic from your computer network",
    "/cdn-cgi/challenge",
    "cf-chl-",
    "complete the following challenge",
    "bots use duckduckgo too",
    "select all squares containing a duck",
)
MAX_SEARCH_RESULTS = 10
_CROSSREF_RATE_LOCK = threading.Lock()
_LAST_CROSSREF_REQUEST = 0.0
_CROSSREF_COOLDOWN_UNTIL = 0.0
_OPENALEX_RATE_LOCK = threading.Lock()
_LAST_OPENALEX_REQUEST = 0.0
_OPENALEX_COOLDOWN_UNTIL = 0.0
_RSS_RATE_LOCK = threading.Lock()
_LAST_RSS_REQUESTS: dict[str, float] = {}
_PROVIDER_COOLDOWNS: dict[str, tuple[float, str]] = {}
_PROVIDER_COOLDOWN_LOCK = threading.Lock()
_PROVIDER_COOLDOWN_SECONDS = {
    "OpenAlex": 60.0,
    "Crossref": 60.0,
    "GDELT": 300.0,
    "DuckDuckGo": 900.0,
    "RSS": 300.0,
}
_GDELT_RATE_LOCK = threading.Lock()
_LAST_GDELT_REQUEST = 0.0


def _respect_crossref_rate_limit() -> None:
    """Honor Crossref's public-pool limit of one query per second per process."""
    global _LAST_CROSSREF_REQUEST
    with _CROSSREF_RATE_LOCK:
        delay = max(
            1.0 - (time.monotonic() - _LAST_CROSSREF_REQUEST),
            _CROSSREF_COOLDOWN_UNTIL - time.monotonic(),
        )
        if delay > 0:
            time.sleep(delay)
        _LAST_CROSSREF_REQUEST = time.monotonic()


def _set_crossref_cooldown(retry_after: str | None) -> str:
    """Honor Crossref's Retry-After without retrying the rejected request."""
    global _CROSSREF_COOLDOWN_UNTIL
    seconds = _retry_after_seconds(retry_after)
    with _CROSSREF_RATE_LOCK:
        _CROSSREF_COOLDOWN_UNTIL = max(
            _CROSSREF_COOLDOWN_UNTIL, time.monotonic() + seconds
        )
    return f"Retry-After={seconds:g}s; subsequent Crossref requests will be delayed."


def _retry_after_seconds(retry_after: str | None) -> float:
    seconds = 1.0
    if retry_after:
        try:
            seconds = max(1.0, min(float(retry_after), 3600.0))
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(retry_after)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=timezone.utc)
                seconds = max(1.0, min((retry_at - datetime.now(timezone.utc)).total_seconds(), 3600.0))
            except (TypeError, ValueError, OverflowError):
                seconds = 1.0
    return seconds


def _respect_openalex_rate_limit() -> None:
    """Avoid bursts against OpenAlex's free keyless API budget."""
    global _LAST_OPENALEX_REQUEST
    with _OPENALEX_RATE_LOCK:
        delay = max(
            1.0 - (time.monotonic() - _LAST_OPENALEX_REQUEST),
            _OPENALEX_COOLDOWN_UNTIL - time.monotonic(),
        )
        if delay > 0:
            time.sleep(delay)
        _LAST_OPENALEX_REQUEST = time.monotonic()


def _crossref_mailto() -> str | None:
    value = settings.CROSSREF_MAILTO.strip()
    if not value or "\r" in value or "\n" in value or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
        return None
    return value


def _crossref_user_agent() -> str:
    contact = _crossref_mailto()
    return (
        f"SignalStackResearch/0.1 (mailto:{contact})"
        if contact
        else "SignalStackResearch/0.1 (public scholarly metadata client; contact not configured)"
    )


def _respect_rss_rate_limit(feed_url: str) -> None:
    """Space requests to each configured feed host; do not retry failures."""
    host = (urlsplit(feed_url).hostname or "").casefold()
    with _RSS_RATE_LOCK:
        previous = _LAST_RSS_REQUESTS.get(host, 0.0)
        delay = 1.0 - (time.monotonic() - previous)
        if delay > 0:
            time.sleep(delay)
        _LAST_RSS_REQUESTS[host] = time.monotonic()


def _search_provider(
    name: str,
    search: Callable[..., tuple[PublicSearchResult, ...]],
    *args: object,
) -> tuple[PublicSearchResult, ...]:
    """Apply a process-local cooldown after provider failures to avoid retry storms."""
    cooldown_name = name.split(":", 1)[0]
    now = time.monotonic()
    with _PROVIDER_COOLDOWN_LOCK:
        entry = _PROVIDER_COOLDOWNS.get(name)
        if entry and entry[0] > now:
            remaining = max(1, round(entry[0] - now))
            raise CollectionError(
                f"temporarily skipped after a previous failure ({remaining}s cooldown): {entry[1]}"
            )
        if entry:
            _PROVIDER_COOLDOWNS.pop(name, None)
    try:
        results = search(*args)
    except CollectionError as exc:
        with _PROVIDER_COOLDOWN_LOCK:
            deadline = time.monotonic() + _PROVIDER_COOLDOWN_SECONDS[cooldown_name]
            # Crossref's explicit server cooldown is the minimum delay to honor.
            if cooldown_name == "Crossref":
                deadline = max(deadline, _CROSSREF_COOLDOWN_UNTIL)
            elif cooldown_name == "OpenAlex":
                deadline = max(deadline, _OPENALEX_COOLDOWN_UNTIL)
            _PROVIDER_COOLDOWNS[name] = (deadline, str(exc)[:400])
        raise
    with _PROVIDER_COOLDOWN_LOCK:
        _PROVIDER_COOLDOWNS.pop(name, None)
    return results


def _respect_gdelt_rate_limit() -> None:
    """Conservatively space GDELT DOC API calls to avoid its rate limiter."""
    global _LAST_GDELT_REQUEST
    with _GDELT_RATE_LOCK:
        delay = 5.0 - (time.monotonic() - _LAST_GDELT_REQUEST)
        if delay > 0:
            time.sleep(delay)
        _LAST_GDELT_REQUEST = time.monotonic()


@dataclass(frozen=True)
class PublicSearchResult:
    title: str
    url: str
    snippet: str | None
    alternate_urls: tuple[str, ...] = ()
    provider: str | None = None
    publication_type: str | None = None
    publication_date: str | None = None
    publisher: str | None = None


@dataclass
class PublicSearchMetrics:
    """Counts normalized provider result rows and relevance rejects for one search."""

    raw_provider_results: int = 0
    rejected_for_relevance: int = 0


def _client(user_agent: str = USER_AGENT) -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(7.0, connect=3.0),
        headers={
            "User-Agent": user_agent,
            "Accept": "application/json,text/html,application/xhtml+xml",
        },
        follow_redirects=False,
        trust_env=False,
    )


def _get_public_response(
    client: httpx.Client,
    url: str,
    provider_name: str,
    robots_cache: dict[tuple[str, str], RobotsPolicy],
) -> tuple[int, httpx.Headers, bytes, str]:
    _validate_public_url(url)
    policy = _robots_policy(client, url, robots_cache)
    if not policy.allows(url):
        raise CollectionError(
            f"{provider_name} access was denied or robots.txt could not be checked."
        )
    status, headers, body, final_url = _read_response(
        client,
        url,
        check_redirect_robots=True,
        robots_cache=robots_cache,
    )
    if status == 202:
        raise CollectionError(f"{provider_name} returned HTTP 202; the response may be a human-verification challenge.")
    if status in {401, 403, 407, 429}:
        raise CollectionError(f"{provider_name} denied access (HTTP {status}).")
    if not 200 <= status < 300:
        raise CollectionError(f"{provider_name} returned HTTP {status}.")
    body_text = body[:200_000].decode("utf-8", errors="replace").casefold()
    captcha_challenge = "captcha" in body_text and any(
        marker in body_text
        for marker in (
            "captcha challenge",
            "captcha verification",
            "complete the captcha",
            "solve the captcha",
            "verify the captcha",
        )
    )
    if any(marker in body_text for marker in ANTI_BOT_MARKERS) or captcha_challenge or (
        ("challenge-platform" in body_text or "human verification" in body_text)
        and "cloudflare" in body_text
    ):
        raise CollectionError(f"{provider_name} presented an anti-bot or human-verification challenge.")
    return status, headers, body, final_url


def _result_target(href: str, page_url: str) -> str | None:
    resolved = urljoin(page_url, href)
    parsed = urlsplit(resolved)
    host = (parsed.hostname or "").lower()
    if host in DUCKDUCKGO_HOSTS and parsed.path.rstrip("/") == "/l":
        return parse_qs(parsed.query).get("uddg", [None])[0]
    if host in DUCKDUCKGO_HOSTS:
        return None
    return resolved


def _parse_duckduckgo_results(
    html: bytes,
    page_url: str,
    limit: int,
) -> tuple[PublicSearchResult, ...]:
    soup = BeautifulSoup(html, "html.parser")
    results: list[PublicSearchResult] = []
    seen: set[str] = set()
    for anchor in soup.select("a.result__a, a[data-testid='result-title-a']"):
        href = anchor.get("href")
        if not href:
            continue
        target = _result_target(href, page_url)
        if not target:
            continue
        target, _fragment = urldefrag(target)
        try:
            _validate_public_url(target)
        except CollectionError:
            continue
        if target in seen:
            continue
        title = " ".join(anchor.stripped_strings).strip()
        if not title:
            continue
        seen.add(target)
        result_node = anchor.find_parent(class_="result")
        snippet_node = (
            result_node.select_one(".result__snippet, [data-result='snippet']")
            if result_node
            else None
        )
        snippet = " ".join(snippet_node.stripped_strings).strip() if snippet_node else None
        results.append(PublicSearchResult(title[:512], target, snippet[:1000] if snippet else None))
        if len(results) >= limit:
            break
    return tuple(results)


def _parse_gdelt_results(body: bytes, limit: int) -> tuple[PublicSearchResult, ...]:
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CollectionError("GDELT returned an invalid JSON search response.") from exc
    if not isinstance(payload, dict):
        raise CollectionError("GDELT returned an unexpected search response.")
    if payload.get("error") or payload.get("message"):
        raise CollectionError("GDELT search failed: " + str(payload.get("error") or payload.get("message"))[:300])
    articles = payload.get("articles", [])
    if not isinstance(articles, list):
        raise CollectionError("GDELT returned an invalid article list.")
    results: list[PublicSearchResult] = []
    seen: set[str] = set()
    for article in articles:
        if not isinstance(article, dict):
            continue
        title = article.get("title")
        url = article.get("url")
        if not isinstance(title, str) or not title.strip() or not isinstance(url, str):
            continue
        url, _fragment = urldefrag(url)
        try:
            _validate_public_url(url)
        except CollectionError:
            continue
        if url in seen:
            continue
        seen.add(url)
        snippet = article.get("snippet") or article.get("description")
        results.append(
            PublicSearchResult(
                title=title.strip()[:512],
                url=url,
                snippet=snippet.strip()[:1000] if isinstance(snippet, str) and snippet.strip() else None,
            )
        )
        if len(results) >= limit:
            break
    return tuple(results)


def _parse_crossref_results(body: bytes, limit: int) -> tuple[PublicSearchResult, ...]:
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CollectionError("Crossref returned an invalid JSON search response.") from exc
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        raise CollectionError("Crossref returned an unexpected search response.")
    message = payload.get("message")
    items = message.get("items") if isinstance(message, dict) else None
    if not isinstance(items, list):
        raise CollectionError("Crossref returned an invalid works list.")
    results: list[PublicSearchResult] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        titles = item.get("title")
        title = next((value.strip() for value in titles if isinstance(value, str) and value.strip()), None) if isinstance(titles, list) else None
        url = item.get("URL")
        if not title or not isinstance(url, str):
            continue
        url, _fragment = urldefrag(url)
        try:
            _validate_public_url(url)
        except CollectionError:
            continue
        if url in seen:
            continue
        seen.add(url)
        abstract_html = item.get("abstract")
        abstract = (
            " ".join(BeautifulSoup(abstract_html, "html.parser").stripped_strings)
            if isinstance(abstract_html, str)
            else ""
        )
        resource = item.get("resource")
        primary_resource = resource.get("primary") if isinstance(resource, dict) else None
        publisher_url = primary_resource.get("URL") if isinstance(primary_resource, dict) else None
        alternate_urls: tuple[str, ...] = ()
        if isinstance(publisher_url, str) and publisher_url != url:
            try:
                _validate_public_url(publisher_url)
            except CollectionError:
                pass
            else:
                alternate_urls = (publisher_url,)
        published = item.get("published")
        date_parts = published.get("date-parts") if isinstance(published, dict) else None
        publication_date = None
        if isinstance(date_parts, list) and date_parts and isinstance(date_parts[0], list):
            publication_date = "-".join(str(part) for part in date_parts[0])
        results.append(PublicSearchResult(
            title=title[:512],
            url=url,
            snippet=abstract[:1500] if abstract else None,
            alternate_urls=alternate_urls,
            provider="Crossref",
            publication_type=item.get("type") if isinstance(item.get("type"), str) else None,
            publication_date=publication_date,
            publisher=item.get("publisher") if isinstance(item.get("publisher"), str) else None,
        ))
        if len(results) >= limit:
            break
    return tuple(results)


def search_crossref(query: str, limit: int = 6) -> tuple[PublicSearchResult, ...]:
    """Search Crossref's public scholarly metadata API without credentials."""
    if not query.strip():
        raise ValueError("Search query cannot be blank.")
    if not 1 <= limit <= MAX_SEARCH_RESULTS:
        raise ValueError(f"Search result limit must be between 1 and {MAX_SEARCH_RESULTS}.")
    params = {
        "query.bibliographic": query.strip(),
        "rows": str(limit),
            "select": "DOI,title,URL,type,abstract,publisher,published,resource",
    }
    contact = _crossref_mailto()
    if contact:
        params["mailto"] = contact
    url = CROSSREF_ENDPOINT + "?" + urlencode(params)
    with _client(_crossref_user_agent()) as client:
        cache: dict[tuple[str, str], RobotsPolicy] = {}
        # Check robots before spacing the actual API requests. The provider's
        # public pool permits one query per second and does not require a key.
        _validate_public_url(url)
        policy = _robots_policy(client, url, cache)
        if not policy.allows(url):
            raise CollectionError("Crossref access was denied or robots.txt could not be checked.")
        _respect_crossref_rate_limit()
        status, headers, body, _final_url = _read_response(
            client,
            url,
            check_redirect_robots=True,
            robots_cache=cache,
        )
        if status in {401, 403, 407, 429}:
            detail = (
                " " + _set_crossref_cooldown(headers.get("Retry-After"))
                if status == 429
                else ""
            )
            raise CollectionError(f"Crossref denied access (HTTP {status}).{detail}")
        if not 200 <= status < 300:
            raise CollectionError(f"Crossref returned HTTP {status}.")
        if "json" not in headers.get("content-type", "").lower():
            raise CollectionError("Crossref did not return a JSON works response.")
        return _parse_crossref_results(body, limit)


def _parse_openalex_results(body: bytes, limit: int) -> tuple[PublicSearchResult, ...]:
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CollectionError("OpenAlex returned invalid JSON.") from exc
    results_payload = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results_payload, list):
        raise CollectionError("OpenAlex returned an unexpected works response.")
    results: list[PublicSearchResult] = []
    seen: set[str] = set()
    for item in results_payload:
        if not isinstance(item, dict):
            continue
        title, url = item.get("title"), item.get("doi") or item.get("id")
        if not isinstance(title, str) or not title.strip() or not isinstance(url, str):
            continue
        url, _fragment = urldefrag(url)
        try:
            _validate_public_url(url)
        except CollectionError:
            continue
        if url in seen:
            continue
        seen.add(url)
        abstract_index = item.get("abstract_inverted_index")
        abstract = _openalex_abstract(abstract_index)
        locations = [item.get("best_oa_location"), item.get("primary_location")]
        raw_locations = item.get("locations")
        if isinstance(raw_locations, list):
            locations.extend(raw_locations)
        alternate_urls: list[str] = []
        for location in locations:
            if not isinstance(location, dict):
                continue
            landing_url = location.get("landing_page_url")
            if not isinstance(landing_url, str) or landing_url == url or landing_url in alternate_urls:
                continue
            try:
                _validate_public_url(landing_url)
            except CollectionError:
                continue
            alternate_urls.append(landing_url)
        primary_location = item.get("primary_location")
        source = primary_location.get("source") if isinstance(primary_location, dict) else None
        publisher = source.get("host_organization_name") or source.get("display_name") if isinstance(source, dict) else None
        results.append(PublicSearchResult(
            title=title.strip()[:512],
            url=url,
            snippet=abstract[:1500] if abstract else None,
            alternate_urls=tuple(alternate_urls[:5]),
            provider="OpenAlex",
            publication_type=item.get("type") if isinstance(item.get("type"), str) else None,
            publication_date=item.get("publication_date") if isinstance(item.get("publication_date"), str) else None,
            publisher=publisher[:255] if isinstance(publisher, str) else None,
        ))
        if len(results) >= limit:
            break
    return tuple(results)


def _openalex_abstract(inverted_index: object) -> str | None:
    if not isinstance(inverted_index, dict):
        return None
    words: dict[int, str] = {}
    for token, positions in inverted_index.items():
        if not isinstance(token, str) or not isinstance(positions, list):
            continue
        for position in positions:
            if isinstance(position, int) and position >= 0:
                words[position] = token
    return " ".join(words[index] for index in sorted(words)) or None


def _scholarly_work_relevant(result: PublicSearchResult) -> bool:
    """Require specific student-market evidence before using scholarly works."""
    text = " ".join((result.title, result.snippet or "")).casefold()
    direct_title_signals = (
        "international student recruitment", "international student enrollment",
        "international student enrolment", "international student mobility",
        "student recruitment", "student visa", "study abroad market",
        "international education market", "university admissions",
        "education consultancy", "study abroad consulting",
    )
    if any(signal in result.title.casefold() for signal in direct_title_signals):
        return True
    if not result.snippet:
        # A broad title such as "Trends and Developments in Education Abroad"
        # is not enough to establish fit when OpenAlex has no abstract.
        return False
    student_context = (
        "international student", "overseas student", "study abroad",
        "education abroad", "student mobility", "student visa",
    )
    market_activity = (
        "recruitment", "enrollment", "enrolment", "admission", "visa",
        "consult", "market", "policy", "application", "demand", "mobility",
    )
    return any(term in text for term in student_context) and any(
        term in text for term in market_activity
    )


def search_openalex(query: str, limit: int = 6) -> tuple[PublicSearchResult, ...]:
    """Search OpenAlex's keyless free works API for scholarly market evidence."""
    if not query.strip():
        raise ValueError("Search query cannot be blank.")
    if not 1 <= limit <= MAX_SEARCH_RESULTS:
        raise ValueError(f"Search result limit must be between 1 and {MAX_SEARCH_RESULTS}.")
    url = OPENALEX_ENDPOINT + "?" + urlencode(
        {
            "search": query.strip(),
            "per-page": str(limit),
            "select": (
                "id,doi,title,abstract_inverted_index,publication_year,publication_date,"
                "type,primary_location,best_oa_location,locations,open_access"
            ),
        }
    )
    with _client() as client:
        cache: dict[tuple[str, str], RobotsPolicy] = {}
        _validate_public_url(url)
        policy = _robots_policy(client, url, cache)
        if not policy.allows(url):
            raise CollectionError("OpenAlex access was denied or robots.txt could not be checked.")
        _respect_openalex_rate_limit()
        status, headers, body, _final_url = _read_response(
            client, url, check_redirect_robots=True, robots_cache=cache
        )
        if status in {401, 403, 407, 429}:
            retry = headers.get("Retry-After")
            if status == 429:
                seconds = _retry_after_seconds(retry)
                global _OPENALEX_COOLDOWN_UNTIL
                with _OPENALEX_RATE_LOCK:
                    _OPENALEX_COOLDOWN_UNTIL = max(
                        _OPENALEX_COOLDOWN_UNTIL, time.monotonic() + seconds
                    )
                suffix = f" Retry-After={seconds:g}s; subsequent OpenAlex requests will be delayed."
            else:
                suffix = ""
            raise CollectionError(f"OpenAlex denied access (HTTP {status}).{suffix}")
        if not 200 <= status < 300:
            raise CollectionError(f"OpenAlex returned HTTP {status}.")
        if "json" not in headers.get("content-type", "").lower():
            raise CollectionError("OpenAlex did not return a JSON works response.")
        return _parse_openalex_results(body, limit)


def _configured_rss_feeds(category: str) -> tuple[str, ...]:
    setting = {
        "customers": settings.CUSTOMER_RSS_FEEDS,
        "competitors": settings.COMPETITOR_RSS_FEEDS,
        "market": settings.MARKET_RSS_FEEDS,
    }[category]
    return tuple(url.strip() for url in setting.split(";") if url.strip())


def search_configured_rss(
    query: str,
    category: str,
    limit: int = 6,
) -> tuple[PublicSearchResult, ...]:
    """Search explicitly configured public RSS feeds, enforcing robots and URL safety."""
    feeds = _configured_rss_feeds(category)
    if not feeds:
        return ()
    collected: list[PublicSearchResult] = []
    errors: list[str] = []
    query_terms = {word.casefold() for word in query.split() if len(word) >= 4}
    for feed_url in feeds:
        try:
            _respect_rss_rate_limit(feed_url)
            with _client() as client:
                cache: dict[tuple[str, str], RobotsPolicy] = {}
                status, headers, body, final_url = _get_public_response(
                    client, feed_url, "RSS feed", cache
                )
                if "xml" not in headers.get("content-type", "").lower() and not body.lstrip().startswith(b"<"):
                    raise CollectionError("RSS feed did not return XML.")
                soup = BeautifulSoup(body[:1_000_000], "xml")
                items = soup.find_all("item") or soup.find_all("entry")
                for item in items:
                    title_tag = item.find("title")
                    link_tag = item.find("link")
                    title = title_tag.get_text(" ", strip=True) if title_tag else ""
                    link = (
                        link_tag.get("href") if link_tag and link_tag.get("href")
                        else link_tag.get_text(" ", strip=True) if link_tag else ""
                    )
                    description_tag = item.find("description") or item.find("summary")
                    snippet = description_tag.get_text(" ", strip=True) if description_tag else None
                    text = " ".join((title, snippet or "")).casefold()
                    if not title or not link or not any(term in text for term in query_terms):
                        continue
                    link = urljoin(final_url, link)
                    link, _fragment = urldefrag(link)
                    _validate_public_url(link)
                    collected.append(PublicSearchResult(title[:512], link, snippet[:1000] if snippet else None))
                    if len(collected) >= limit:
                        return tuple(collected)
        except CollectionError as exc:
            errors.append(f"{feed_url}: {exc}")
    if errors and not collected:
        raise CollectionError("Configured RSS feeds unavailable: " + " ".join(errors))
    return tuple(collected)


def search_gdelt(query: str, limit: int = 6) -> tuple[PublicSearchResult, ...]:
    """Search GDELT's free public news index; it is not a general web index."""
    if not query.strip():
        raise ValueError("Search query cannot be blank.")
    if not 1 <= limit <= MAX_SEARCH_RESULTS:
        raise ValueError(f"Search result limit must be between 1 and {MAX_SEARCH_RESULTS}.")
    url = GDELT_ENDPOINT + "?" + urlencode(
        {
            "query": query.strip(),
            "mode": "artlist",
            "format": "json",
            "maxrecords": str(limit),
            "timespan": "3months",
            "sort": "HybridRel",
        }
    )
    _validate_public_url(url)
    with _client() as client:
        cache: dict[tuple[str, str], RobotsPolicy] = {}
        _respect_gdelt_rate_limit()
        _status, headers, body, _final_url = _get_public_response(
            client, url, "GDELT", cache
        )
        if "json" not in headers.get("content-type", "").lower():
            raise CollectionError("GDELT did not return a JSON article response.")
        return _parse_gdelt_results(body, limit)


def search_duckduckgo(query: str, limit: int = 6) -> tuple[PublicSearchResult, ...]:
    """Fallback HTML search; challenged or result-free pages are not successes."""
    if not query.strip():
        raise ValueError("Search query cannot be blank.")
    if not 1 <= limit <= MAX_SEARCH_RESULTS:
        raise ValueError(f"Search result limit must be between 1 and {MAX_SEARCH_RESULTS}.")
    url = f"{DUCKDUCKGO_ENDPOINT}?q={quote_plus(query.strip())}"
    with _client() as client:
        cache: dict[tuple[str, str], RobotsPolicy] = {}
        _status, headers, body, final_url = _get_public_response(
            client, url, "DuckDuckGo", cache
        )
        if "text/html" not in headers.get("content-type", "").lower():
            raise CollectionError("DuckDuckGo did not return HTML search results.")
        results = _parse_duckduckgo_results(body, final_url, limit)
        if not results:
            raise CollectionError("DuckDuckGo returned no genuine search result links.")
        return results


def search_public_web(
    query: str,
    limit: int = 6,
    category: str = "market",
    result_filter: Callable[[PublicSearchResult], bool] | None = None,
    metrics: PublicSearchMetrics | None = None,
) -> tuple[PublicSearchResult, ...]:
    """Use configured RSS feeds and category-appropriate public search providers."""
    if category not in {"customers", "competitors", "market"}:
        raise ValueError("Search category must be customers, competitors, or market.")
    provider_errors: list[str] = []

    def relevant(results: tuple[PublicSearchResult, ...]) -> tuple[PublicSearchResult, ...]:
        if result_filter is None:
            return results
        return tuple(result for result in results if result_filter(result))

    def provider_results(
        provider: str,
        search: Callable[..., tuple[PublicSearchResult, ...]],
        *args: object,
        scholarly: bool = False,
    ) -> tuple[PublicSearchResult, ...]:
        results = _search_provider(provider, search, *args)
        if metrics is not None:
            metrics.raw_provider_results += len(results)
        if scholarly:
            useful = tuple(result for result in results if _scholarly_work_relevant(result))
            if metrics is not None:
                metrics.rejected_for_relevance += len(results) - len(useful)
            results = useful
        filtered = relevant(results)
        if metrics is not None:
            metrics.rejected_for_relevance += len(results) - len(filtered)
        return filtered

    # RSS is an explicitly configured source, never an implicit scrape target.
    # Each configured feed is still subject to URL safety and robots.txt checks.
    try:
        results = provider_results(
            f"RSS:{category}", search_configured_rss, query, category, limit
        )
        if results:
            return results
        if _configured_rss_feeds(category):
            provider_errors.append("Configured RSS feeds returned no category-relevant entries.")
    except CollectionError as exc:
        provider_errors.append(f"RSS: {exc}")

    # Scholarly indexes are market/research providers only. Their studies are
    # never presented as reviews or competitor websites solely due to query terms.
    if category == "market":
        try:
            results = provider_results(
                "OpenAlex", search_openalex, query, limit, scholarly=True
            )
            if results:
                return results
            provider_errors.append("OpenAlex returned no category-relevant works.")
        except CollectionError as exc:
            provider_errors.append(f"OpenAlex: {exc}")

        try:
            results = provider_results(
                "Crossref", search_crossref, query, limit, scholarly=True
            )
            if results:
                return results
            provider_errors.append("Crossref returned no category-relevant works.")
        except CollectionError as exc:
            provider_errors.append(f"Crossref: {exc}")

    # GDELT is a news index and is useful as a market/news source. Avoid
    # spending its rate-limited requests on customer reviews or competitors.
    if category == "market":
        try:
            results = provider_results("GDELT", search_gdelt, query, limit)
            if results:
                return results
            provider_errors.append("GDELT returned no category-relevant news articles.")
        except CollectionError as exc:
            provider_errors.append(f"GDELT: {exc}")

    try:
        results = provider_results("DuckDuckGo", search_duckduckgo, query, limit)
        if results:
            return results
        provider_errors.append("DuckDuckGo returned no category-relevant links.")
    except CollectionError as exc:
        provider_errors.append(f"DuckDuckGo: {exc}")
    if not provider_errors:
        provider_errors.append("No configured public discovery provider is available for this category.")
    raise CollectionError("Public search unavailable: " + " ".join(provider_errors))
