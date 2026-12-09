"""Polite, public-only website collection with robots.txt enforcement."""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import unquote, urldefrag, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
import trafilatura
from bs4 import BeautifulSoup, NavigableString


USER_AGENT = "SignalStackResearch/0.1"
MAX_PAGE_BYTES = 2_000_000
MAX_REDIRECTS = 5
LINK_TERMS = (
    "about", "company", "our story", "who we are", "what we do",
    "service", "services", "product", "products", "solution", "solutions",
    "offering", "offerings", "course", "courses", "program", "programs",
    "training", "education", "learn", "industry", "industries",
    "customer", "customers", "client", "clients",
    "market", "contact", "business", "pricing", "platform", "technology",
    "expertise", "location", "locations", "global", "partner", "partners",
    "case study", "case studies", "portfolio", "admission", "career", "careers",
    "team", "leadership", "immigration", "study", "abroad", "university",
    "universities", "visa", "scholarship", "scholarships", "admission",
    "admissions", "counselling", "counseling", "consulting", "consultant",
    "consultants", "guidance", "country", "countries", "immigration",
    "newsroom", "investor", "investors", "annual report", "global presence",
    "mobility", "vehicle", "vehicles", "automotive", "commercial vehicle",
    "passenger vehicle", "sustainability", "customer story", "customers",
)
UI_TAGS = {"nav", "header", "footer", "aside", "button", "form", "script", "style", "noscript"}
UI_CLASS_TERMS = {
    "nav", "navbar", "navigation", "menu", "breadcrumb", "button", "btn",
    "cta", "cookie", "modal", "pagination", "social-links",
}
NAVIGATION_CLASS_TERMS = {"nav", "navbar", "navigation", "menu"}
NON_RESEARCH_NAV_LABELS = {
    "home", "blog", "news", "privacy", "privacy policy", "terms", "terms of use",
    "login", "log in", "sign in", "sitemap",
}
GENERIC_UI_PHRASES = {
    "get started", "get started today", "get started now", "start now",
    "learn more", "read more", "click here", "sign up", "sign in",
    "book a demo", "request a demo", "schedule a demo", "apply now",
    "enroll now", "explore now", "view all", "see more", "know more",
    "join now", "get in touch", "talk to us", "submit", "register now",
    "discover more", "start your journey", "contact us",
}
MAX_INTERNAL_LINKS = 60
DEFAULT_MAX_PAGES = 8
MAX_SITEMAP_FILES = 5
MAX_SITEMAP_PAGE_LINKS = 1000
SKIPPED_SUFFIXES = (
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".zip",
    ".css", ".js", ".ico", ".mp4", ".mp3", ".woff", ".woff2",
)
NON_CORPORATE_PATH_SEGMENTS = {
    "help", "support", "docs", "documentation", "developer", "developers",
    "kb", "faq", "faqs", "vat", "careers", "career", "jobs", "job", "hiring",
    "recruitment", "accounts", "account", "login", "signin", "sign-in", "portal",
}
LOW_PRIORITY_PATH_SEGMENTS = {"careers", "career", "jobs", "job", "hiring", "recruitment"}
HIGH_PRIORITY_PATH_SEGMENTS = {
    "about", "products", "product", "services", "solutions", "news",
    "newsroom", "global", "commercial", "passenger", "mobility",
    "annual", "investors", "sustainability",
}


@dataclass(frozen=True)
class PageData:
    url: str
    title: str | None
    text: str
    internal_links: tuple[str, ...]
    description: str | None
    sections: tuple[tuple[str, str], ...]
    sitemap_urls: tuple[str, ...] = ()
    published_at: datetime | None = None


@dataclass(frozen=True)
class WebsiteResearchResult:
    pages: tuple[PageData, ...]
    warnings: tuple[str, ...]


class CollectionError(Exception):
    """Expected failure while fetching or extracting a public page."""


@dataclass(frozen=True)
class RobotsPolicy:
    allow_all: bool
    parser: RobotFileParser | None
    sitemap_urls: tuple[str, ...]

    def allows(self, url: str) -> bool:
        if self.allow_all:
            return True
        return self.parser is not None and self.parser.can_fetch(USER_AGENT, url)

    def access_status(self, url: str) -> str:
        if self.allow_all:
            return "allowed"
        if self.parser is None:
            return "unavailable"
        return "allowed" if self.parser.can_fetch(USER_AGENT, url) else "disallowed"


@dataclass(frozen=True)
class WebsiteHealthProbe:
    """Content-free outcome from checking a public website endpoint."""

    availability_status: str
    http_status_code: int | None
    robots_access_status: str
    error_details: str | None = None


def _validate_public_url(url: str) -> None:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise CollectionError("Only absolute HTTP or HTTPS website URLs are allowed.")
    if parsed.username or parsed.password:
        raise CollectionError("URLs containing embedded credentials are not allowed.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise CollectionError("The website URL contains an invalid port.") from exc
    expected_port = 80 if parsed.scheme == "http" else 443
    if port is not None and port != expected_port:
        raise CollectionError("Only standard public website ports are allowed.")

    hostname = parsed.hostname.rstrip(".")
    try:
        addresses = {ipaddress.ip_address(hostname)}
    except ValueError:
        try:
            addresses = {
                ipaddress.ip_address(info[4][0])
                for info in socket.getaddrinfo(hostname, port or (443 if parsed.scheme == "https" else 80))
            }
        except (OSError, ValueError) as exc:
            raise CollectionError("The website host could not be resolved.") from exc
    if not addresses or any(not address.is_global for address in addresses):
        raise CollectionError("The website must resolve only to public IP addresses.")


def _read_response(
    client: httpx.Client,
    url: str,
    check_redirect_robots: bool = False,
    robots_cache: dict[tuple[str, str], RobotsPolicy] | None = None,
    body_limit: int | None = None,
) -> tuple[int, httpx.Headers, bytes, str]:
    current_url = url
    for redirect_count in range(MAX_REDIRECTS + 1):
        _validate_public_url(current_url)
        try:
            client.cookies.clear()
            with client.stream("GET", current_url, follow_redirects=False) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location or redirect_count == MAX_REDIRECTS:
                        raise CollectionError("The website returned an unsupported redirect.")
                    redirected_url = urljoin(str(response.url), location)
                    _validate_public_url(redirected_url)
                    if check_redirect_robots:
                        redirect_policy = _robots_policy(
                            client,
                            redirected_url,
                            robots_cache if robots_cache is not None else {},
                        )
                        redirect_access = redirect_policy.access_status(redirected_url)
                        if redirect_access == "unavailable":
                            raise CollectionError(
                                "The redirect target robots.txt policy was unavailable."
                            )
                        if redirect_access == "disallowed":
                            raise CollectionError(
                                "A redirect target was not permitted by robots.txt."
                            )
                    current_url = redirected_url
                    continue
                body = bytearray()
                for chunk in response.iter_bytes():
                    if body_limit is None:
                        body.extend(chunk)
                        if len(body) > MAX_PAGE_BYTES:
                            raise CollectionError("The page exceeded the maximum supported size.")
                    else:
                        remaining = body_limit - len(body)
                        if remaining > 0:
                            body.extend(chunk[:remaining])
                        if len(body) >= body_limit:
                            break
                return response.status_code, response.headers, bytes(body), str(response.url)
        except httpx.TimeoutException as exc:
            raise CollectionError("The website request timed out.") from exc
        except httpx.RequestError as exc:
            raise CollectionError("The website could not be reached.") from exc
        except httpx.InvalidURL as exc:
            raise CollectionError("The website returned an invalid redirect URL.") from exc
    raise CollectionError("The website exceeded the redirect limit.")


def _robots_policy(
    client: httpx.Client,
    url: str,
    cache: dict[tuple[str, str], RobotsPolicy],
) -> RobotsPolicy:
    parsed = urlsplit(url)
    origin = (parsed.scheme, parsed.netloc)
    if origin in cache:
        return cache[origin]
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        status, headers, body, _final_url = _read_response(client, robots_url)
    except CollectionError:
        policy = RobotsPolicy(allow_all=False, parser=None, sitemap_urls=())
        cache[origin] = policy
        return policy
    if status == 404:
        policy = RobotsPolicy(allow_all=True, parser=None, sitemap_urls=())
        cache[origin] = policy
        return policy
    if not 200 <= status < 300:
        policy = RobotsPolicy(allow_all=False, parser=None, sitemap_urls=())
        cache[origin] = policy
        return policy
    if "text/html" in headers.get("content-type", "").lower():
        policy = RobotsPolicy(allow_all=False, parser=None, sitemap_urls=())
        cache[origin] = policy
        return policy
    if b"<html" in body[:512].lower() or b"<!doctype html" in body[:512].lower():
        policy = RobotsPolicy(allow_all=False, parser=None, sitemap_urls=())
        cache[origin] = policy
        return policy
    parser = RobotFileParser()
    parser.set_url(robots_url)
    lines = body.decode("utf-8", errors="replace").splitlines()
    parser.parse(lines)
    sitemap_urls = tuple(
        urljoin(robots_url, line.split(":", 1)[1].strip())
        for line in lines
        if line.lstrip().lower().startswith("sitemap:")
        and line.split(":", 1)[1].strip()
    )
    policy = RobotsPolicy(allow_all=False, parser=parser, sitemap_urls=sitemap_urls)
    cache[origin] = policy
    return policy


def _robots_allows(
    client: httpx.Client,
    url: str,
    cache: dict[tuple[str, str], RobotsPolicy] | None = None,
) -> bool:
    return (
        _robots_policy(client, url, cache if cache is not None else {})
        .access_status(url) == "allowed"
    )


def _is_anti_bot_response(status: int, headers: httpx.Headers, body: bytes) -> bool:
    """Detect known challenge responses from status and a bounded body prefix."""
    if status == 202:
        return True
    content_type = headers.get("content-type", "").lower()
    if "html" not in content_type:
        return False
    lower_body = body[:8192].decode("utf-8", errors="ignore").lower()
    markers = (
        "cf-chl-",
        "/cdn-cgi/challenge",
        "verify you are human",
        "unusual traffic from your computer network",
        "automated requests have been detected",
    )
    return any(marker in lower_body for marker in markers) or (
        ("captcha" in lower_body or "challenge-platform" in lower_body)
        and "cloudflare" in lower_body
    )


def probe_website_health(website_url: str) -> WebsiteHealthProbe:
    """Check access and HTTP availability without extracting page content.

    Robots policy is checked first and failures are fail-closed. Redirects use
    the same public URL validation and redirect-target robots checks as normal
    collection. At most 8 KB of the response body is read transiently to detect
    anti-bot challenge markup; the bytes are never returned or persisted.
    """
    _validate_public_url(website_url)
    with httpx.Client(
        timeout=httpx.Timeout(12.0, connect=5.0),
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,*/*;q=0.5"},
        follow_redirects=False,
        trust_env=False,
    ) as client:
        robots_cache: dict[tuple[str, str], RobotsPolicy] = {}
        policy = _robots_policy(client, website_url, robots_cache)
        robots_status = policy.access_status(website_url)
        if robots_status == "unavailable":
            return WebsiteHealthProbe(
                availability_status="unavailable",
                http_status_code=None,
                robots_access_status="unavailable",
                error_details="robots.txt could not be checked; access was denied safely.",
            )
        if robots_status == "disallowed":
            return WebsiteHealthProbe(
                availability_status="blocked",
                http_status_code=None,
                robots_access_status="disallowed",
                error_details="robots.txt disallows access to this source URL.",
            )

        try:
            status, headers, body, _final_url = _read_response(
                client,
                website_url,
                check_redirect_robots=True,
                robots_cache=robots_cache,
                body_limit=8192,
            )
        except CollectionError as exc:
            detail = str(exc)
            robots_status = (
                "disallowed" if "not permitted by robots.txt" in detail.lower()
                else "unavailable" if "robots.txt" in detail.lower()
                else "allowed"
            )
            return WebsiteHealthProbe(
                availability_status="blocked" if robots_status == "disallowed" else "unavailable",
                http_status_code=None,
                robots_access_status=robots_status,
                error_details=detail,
            )

        if _is_anti_bot_response(status, headers, body):
            return WebsiteHealthProbe(
                availability_status="challenge",
                http_status_code=status,
                robots_access_status="allowed",
                error_details="The endpoint returned a human-verification or anti-bot challenge.",
            )
        if status in {401, 403, 407, 429}:
            return WebsiteHealthProbe(
                availability_status="blocked",
                http_status_code=status,
                robots_access_status="allowed",
                error_details=f"The endpoint denied automated access (HTTP {status}).",
            )
        if not 200 <= status < 300:
            return WebsiteHealthProbe(
                availability_status="unavailable",
                http_status_code=status,
                robots_access_status="allowed",
                error_details=f"The endpoint returned HTTP {status}.",
            )
        return WebsiteHealthProbe(
            availability_status="available",
            http_status_code=status,
            robots_access_status="allowed",
        )


def _relevant_links(soup: BeautifulSoup, page_url: str) -> tuple[str, ...]:
    base = urlsplit(page_url)
    found: dict[str, int] = {}
    for anchor in soup.find_all("a", href=True):
        raw_href = anchor.get("href", "").strip()
        if not raw_href:
            continue
        candidate, _fragment = urldefrag(urljoin(page_url, raw_href))
        parsed = urlsplit(candidate)
        base_host = (base.hostname or "").removeprefix("www.").lower()
        candidate_host = (parsed.hostname or "").removeprefix("www.").lower()
        if parsed.scheme not in {"http", "https"} or candidate_host != base_host:
            continue
        try:
            port = parsed.port
        except ValueError:
            continue
        expected_port = 80 if parsed.scheme == "http" else 443
        if (port is not None and port != expected_port) or parsed.query:
            continue
        current = urlsplit(page_url)
        current_path = current.path.rstrip("/") or "/"
        candidate_path = parsed.path.rstrip("/") or "/"
        if (
            parsed.scheme == current.scheme
            and parsed.hostname == current.hostname
            and candidate_path == current_path
        ):
            continue
        if parsed.path.lower().endswith(SKIPPED_SUFFIXES):
            continue
        path_segments = {segment.casefold() for segment in parsed.path.split("/") if segment}
        if path_segments & NON_CORPORATE_PATH_SEGMENTS:
            continue
        label = " ".join(
            part
            for part in (
                " ".join(anchor.stripped_strings),
                anchor.get("aria-label", ""),
                anchor.get("title", ""),
            )
            if part
        ).lower()
        label_tokens = re.findall(r"[a-z0-9]+", label)
        path_tokens = re.findall(r"[a-z0-9]+", unquote(parsed.path).lower())
        search_text = f" {' '.join(label_tokens + path_tokens)} "
        score = sum(
            1
            for term in LINK_TERMS
            if f" {' '.join(term.split())} " in search_text
        )
        if set(path_tokens) & LOW_PRIORITY_PATH_SEGMENTS:
            score = max(0, score - 4)
        if set(path_tokens) & HIGH_PRIORITY_PATH_SEGMENTS:
            score += 4
        if not score and _inside_primary_navigation(anchor):
            normalized_label = " ".join(label_tokens)
            if (
                normalized_label
                and normalized_label not in NON_RESEARCH_NAV_LABELS
                and normalized_label not in GENERIC_UI_PHRASES
            ):
                score = 1
        if score:
            found[candidate] = max(score, found.get(candidate, 0))
    return tuple(
        url
        for url, _score in sorted(found.items(), key=lambda item: (-item[1], item[0]))[
            :MAX_INTERNAL_LINKS
        ]
    )


def _inside_primary_navigation(anchor: object) -> bool:
    for ancestor in (anchor, *getattr(anchor, "parents", ())):
        if getattr(ancestor, "name", None) == "nav":
            return True
        get = getattr(ancestor, "get", None)
        if get is None:
            continue
        if get("role") in {"navigation", "menu"}:
            return True
        classes = get("class", [])
        if isinstance(classes, str):
            classes = classes.split()
        class_parts = {
            part.lower()
            for class_name in classes
            for part in re.split(r"[-_]", class_name)
        }
        if class_parts & NAVIGATION_CLASS_TERMS:
            return True
    return False


def _is_ui_tag(tag: object) -> bool:
    if getattr(tag, "name", None) in UI_TAGS:
        return True
    if getattr(tag, "get", None) is None:
        return False
    if tag.get("aria-hidden") == "true" or tag.get("hidden") is not None:
        return True
    if tag.get("role") in {"navigation", "menu", "menuitem", "button", "tablist", "toolbar"}:
        return True
    classes = tag.get("class", [])
    if isinstance(classes, str):
        classes = classes.split()
    tokens = {token.lower() for token in classes}
    return any(
        token in UI_CLASS_TERMS
        or bool(set(re.split(r"[-_]", token)) & UI_CLASS_TERMS)
        for token in tokens
    )


def _visible_content_text(element: object) -> str:
    if isinstance(element, NavigableString):
        text = " ".join(str(element).split())
        normalized = re.sub(r"[^a-z0-9 ]+", "", text.lower()).strip()
        return "" if normalized in GENERIC_UI_PHRASES else text
    chunks: list[str] = []
    find_all = getattr(element, "find_all", None)
    if find_all is None:
        return ""
    for text_node in find_all(string=True):
        parent = getattr(text_node, "parent", None)
        ancestors = (parent, *getattr(parent, "parents", ()))
        if any(_is_ui_tag(ancestor) for ancestor in ancestors):
            continue
        anchor = next(
            (ancestor for ancestor in ancestors if getattr(ancestor, "name", None) == "a"),
            None,
        )
        if anchor is not None and len(anchor.get_text(" ", strip=True)) < 60:
            # Short linked text is usually a menu item or card label, not evidence.
            continue
        text = " ".join(str(text_node).split())
        normalized = re.sub(r"[^a-z0-9 ]+", "", text.lower()).strip()
        if text and normalized not in GENERIC_UI_PHRASES:
            chunks.append(text)
    return " ".join(chunks)


def _sitemap_links(soup: BeautifulSoup, page_url: str) -> tuple[str, ...]:
    links: list[str] = []
    base_host = (urlsplit(page_url).hostname or "").removeprefix("www.").lower()
    for link in soup.find_all("link", href=True):
        relations = link.get("rel", [])
        if isinstance(relations, str):
            relations = relations.split()
        if "sitemap" not in {relation.lower() for relation in relations}:
            continue
        candidate = urljoin(page_url, link.get("href", ""))
        try:
            _validate_public_url(candidate)
        except CollectionError:
            continue
        host = (urlsplit(candidate).hostname or "").removeprefix("www.").lower()
        if host == base_host:
            links.append(candidate)
    return tuple(dict.fromkeys(links))


def _extract_sections(soup: BeautifulSoup) -> tuple[tuple[str, str], ...]:
    sections: list[tuple[str, str]] = []
    for heading in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
        if any(_is_ui_tag(ancestor) for ancestor in (heading, *heading.parents)):
            continue
        label = " ".join(heading.stripped_strings)
        if not label:
            continue
        level = int(heading.name[1])
        chunks: list[str] = []
        for sibling in heading.next_siblings:
            if getattr(sibling, "name", None) in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                if int(sibling.name[1]) <= level:
                    break
            text = _visible_content_text(sibling)
            if text:
                chunks.append(text)
        value = " ".join(chunks).strip()
        if value:
            sections.append((label, value[:4000]))
    return tuple(sections)


def _parse_explicit_date(value: str | None) -> datetime | None:
    """Parse an explicit date value without inferring one from page context."""
    if not value:
        return None
    value = value.strip()
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed
    except ValueError:
        pass
    try:
        return datetime.combine(date.fromisoformat(value[:10]), datetime.min.time())
    except ValueError:
        pass
    for date_format in ("%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(value, date_format)
        except ValueError:
            continue
    return None


def _extract_published_at(soup: BeautifulSoup, text: str) -> datetime | None:
    """Read publication dates only from explicit metadata, semantic markup, or labels."""
    metadata_keys = {
        "article:published_time", "article:published", "og:published_time",
        "datepublished", "publishdate", "publication_date", "pubdate",
        "dc.date.issued",
    }
    for tag in soup.find_all("meta"):
        key = str(tag.get("property") or tag.get("name") or tag.get("itemprop") or "").casefold()
        if key in metadata_keys:
            parsed = _parse_explicit_date(str(tag.get("content") or ""))
            if parsed:
                return parsed

    for tag in soup.find_all(attrs={"itemprop": "datePublished"}):
        parsed = _parse_explicit_date(str(tag.get("content") or tag.get("datetime") or tag.get_text(" ", strip=True)))
        if parsed:
            return parsed
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            payload = json.loads(script.string or script.get_text())
        except (TypeError, json.JSONDecodeError):
            continue
        nodes = payload if isinstance(payload, list) else [payload]
        while nodes:
            node = nodes.pop()
            if isinstance(node, dict):
                published = _parse_explicit_date(str(node.get("datePublished") or ""))
                if published:
                    return published
                graph = node.get("@graph")
                if isinstance(graph, list):
                    nodes.extend(graph)

    labeled_date = re.search(
        r"\b(?:published|posted|publication date|published on|posted on)\s*[:\-]?\s*"
        r"(\d{4}-\d{2}-\d{2}(?:[T ][0-9:.+Z\-]+)?|"
        r"[A-Z][a-z]+\s+\d{1,2},\s+\d{4}|\d{1,2}\s+[A-Z][a-z]+\s+\d{4})",
        text[:20000],
        flags=re.IGNORECASE,
    )
    return _parse_explicit_date(labeled_date.group(1)) if labeled_date else None


def _fetch_page(
    client: httpx.Client,
    url: str,
    robots_cache: dict[tuple[str, str], RobotsPolicy] | None = None,
) -> PageData:
    if not _robots_allows(client, url, robots_cache):
        raise CollectionError("Access was not permitted by robots.txt or robots.txt could not be checked.")
    status, headers, body, final_url = _read_response(
        client, url, check_redirect_robots=True, robots_cache=robots_cache
    )
    if status in {401, 403, 407, 429}:
        raise CollectionError(f"The website denied access (HTTP {status}); collection stopped.")
    if not 200 <= status < 300:
        raise CollectionError(f"The website returned HTTP {status}.")
    if "text/html" not in headers.get("content-type", "").lower():
        raise CollectionError("The requested page is not HTML.")

    # Let BeautifulSoup inspect HTTP/meta charset declarations before decoding.
    # A UTF-8-only decode corrupts valid Windows-1252 punctuation on sites that
    # omit or misstate their response charset, which then contaminates stored
    # evidence and interview question snapshots.
    encoding_probe = BeautifulSoup(body, "html.parser")
    html = body.decode(encoding_probe.original_encoding or "utf-8", errors="replace")
    soup = BeautifulSoup(html, "html.parser")
    title_tag = soup.find("title")
    title = " ".join(title_tag.stripped_strings) if title_tag else None
    if _is_anti_bot_response(status, headers, body):
        raise CollectionError("The page appears to be protected by an anti-bot challenge; collection stopped.")
    meta_description = soup.find("meta", attrs={"name": "description"})
    if meta_description is None:
        meta_description = soup.find("meta", attrs={"property": "og:description"})
    description = (meta_description.get("content") or "").strip() if meta_description else None
    try:
        text = trafilatura.extract(
            html,
            url=final_url,
            include_comments=False,
            include_tables=False,
            favor_precision=True,
        ) or ""
    except Exception as exc:
        raise CollectionError("Readable page text could not be extracted.") from exc
    if not text.strip():
        raise CollectionError("No readable page text could be extracted.")
    return PageData(
        url=final_url,
        title=title or None,
        text=text.strip()[:20000],
        internal_links=_relevant_links(soup, final_url),
        description=description[:4000] if description else None,
        sections=_extract_sections(soup),
        sitemap_urls=_sitemap_links(soup, final_url),
        published_at=_extract_published_at(soup, text),
    )


def _link_relevance_score(url: str, base_url: str) -> int:
    parsed = urlsplit(url)
    base = urlsplit(base_url)
    base_host = (base.hostname or "").removeprefix("www.").lower()
    host = (parsed.hostname or "").removeprefix("www.").lower()
    if parsed.scheme not in {"http", "https"} or host != base_host or parsed.query:
        return 0
    try:
        port = parsed.port
    except ValueError:
        return 0
    expected_port = 80 if parsed.scheme == "http" else 443
    if (port is not None and port != expected_port) or parsed.path.lower().endswith(SKIPPED_SUFFIXES):
        return 0
    tokens = re.findall(r"[a-z0-9]+", unquote(parsed.path).lower())
    if set(tokens) & NON_CORPORATE_PATH_SEGMENTS:
        return 0
    search_text = f" {' '.join(tokens)} "
    score = sum(
        1
        for term in LINK_TERMS
        if f" {' '.join(term.split())} " in search_text
    )
    score = max(0, score - (4 if set(tokens) & LOW_PRIORITY_PATH_SEGMENTS else 0))
    if set(tokens) & HIGH_PRIORITY_PATH_SEGMENTS:
        score += 4
    return score


def _parse_sitemap(body: bytes) -> tuple[str, tuple[str, ...]]:
    """Return sitemap index entries or page URLs from an XML sitemap."""
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError as exc:
        raise CollectionError("The advertised sitemap is not valid XML.") from exc
    root_name = root.tag.rsplit("}", 1)[-1].lower()
    entries: list[str] = []
    for parent in root:
        for child in parent:
            if child.tag.rsplit("}", 1)[-1].lower() == "loc" and child.text:
                entries.append(child.text.strip())
    if root_name == "sitemapindex":
        return "index", tuple(entries)
    if root_name == "urlset":
        return "pages", tuple(entries[:MAX_SITEMAP_PAGE_LINKS])
    raise CollectionError("The advertised sitemap has an unsupported XML format.")


def _read_sitemap(
    client: httpx.Client,
    sitemap_url: str,
    robots_cache: dict[tuple[str, str], RobotsPolicy],
) -> tuple[str, tuple[str, ...]]:
    _validate_public_url(sitemap_url)
    if not _robots_allows(client, sitemap_url, robots_cache):
        raise CollectionError("The sitemap is not permitted by robots.txt.")
    status, headers, body, _final_url = _read_response(
        client,
        sitemap_url,
        check_redirect_robots=True,
        robots_cache=robots_cache,
    )
    if status in {401, 403, 407, 429}:
        raise CollectionError(f"The website denied sitemap access (HTTP {status}).")
    if not 200 <= status < 300:
        raise CollectionError(f"The sitemap returned HTTP {status}.")
    if "html" in headers.get("content-type", "").lower():
        raise CollectionError("The advertised sitemap returned HTML instead of XML.")
    return _parse_sitemap(body)


def _crawl_url_key(url: str) -> tuple[str, str, str]:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    path = parsed.path.rstrip("/") or "/"
    return host, path, parsed.query


def research_website(
    website_url: str,
    max_pages: int = DEFAULT_MAX_PAGES,
    *,
    skip_urls: set[str] | None = None,
) -> WebsiteResearchResult:
    """Fetch a bounded set of relevant public pages, optionally skipping known URLs."""
    _validate_public_url(website_url)
    start_url, _fragment = urldefrag(website_url)
    pages: list[PageData] = []
    warnings: list[str] = []
    seen: set[str] = set()
    seen_page_keys: set[tuple[str, str, str]] = set()
    skip_url_keys = {_crawl_url_key(url) for url in (skip_urls or set())}
    start_key = _crawl_url_key(start_url)

    with httpx.Client(
        timeout=httpx.Timeout(12.0, connect=5.0),
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
        follow_redirects=False,
        trust_env=False,
    ) as client:
        robots_cache: dict[tuple[str, str], RobotsPolicy] = {}
        start_policy = _robots_policy(client, start_url, robots_cache)
        pending = [start_url]
        pending_sitemaps = list(start_policy.sitemap_urls)
        seen_sitemaps: set[str] = set()
        while (pending or pending_sitemaps) and len(pages) < max_pages:
            if pending:
                url = pending.pop(0)
                if url in seen:
                    continue
                seen.add(url)
                if _crawl_url_key(url) in skip_url_keys and _crawl_url_key(url) != start_key:
                    continue
                client.cookies.clear()
                try:
                    page = _fetch_page(client, url, robots_cache)
                except CollectionError as exc:
                    warnings.append(f"{url}: {exc}")
                    continue
                page_key = _crawl_url_key(page.url)
                if page_key in seen_page_keys:
                    continue
                seen_page_keys.add(page_key)
                pages.append(page)
                pending.extend(
                    link
                    for link in page.internal_links
                    if link not in seen and link not in pending
                )
                pending_sitemaps.extend(
                    sitemap
                    for sitemap in page.sitemap_urls
                    if sitemap not in seen_sitemaps and sitemap not in pending_sitemaps
                )
                continue

            sitemap_url = pending_sitemaps.pop(0)
            if sitemap_url in seen_sitemaps:
                continue
            if len(seen_sitemaps) >= MAX_SITEMAP_FILES:
                warnings.append("The sitemap discovery limit was reached.")
                pending_sitemaps.clear()
                continue
            seen_sitemaps.add(sitemap_url)
            try:
                sitemap_type, entries = _read_sitemap(client, sitemap_url, robots_cache)
            except CollectionError as exc:
                warnings.append(f"{sitemap_url}: {exc}")
                continue
            if sitemap_type == "index":
                pending_sitemaps.extend(
                    entry
                    for entry in entries
                    if entry not in seen_sitemaps and entry not in pending_sitemaps
                )
            else:
                ranked_entries = sorted(
                    (
                        (entry, _link_relevance_score(entry, start_url))
                        for entry in entries
                    ),
                    key=lambda item: (-item[1], item[0]),
                )
                for entry, _score in ranked_entries:
                    if _score:
                        normalized_entry, _fragment = urldefrag(entry)
                        if normalized_entry not in seen and normalized_entry not in pending:
                            pending.append(normalized_entry)

        if len(pages) >= max_pages and (pending or pending_sitemaps):
            warnings.append(
                f"The page limit of {max_pages} was reached; additional discovered "
                "pages or sitemap entries were not fetched."
            )
        elif not pending and not pending_sitemaps:
            warnings.append(
                f"Research ended after {len(pages)} page(s): no further relevant "
                "public pages were discoverable from page links or advertised sitemaps."
            )

    if not pages and not warnings:
        warnings.append("No website pages could be researched.")
    return WebsiteResearchResult(pages=tuple(pages), warnings=tuple(warnings))
