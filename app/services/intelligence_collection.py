"""Collect evidence snapshots from approved, active company intelligence sources."""

from dataclasses import dataclass
from datetime import datetime, timezone
import re
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collectors.website import CollectionError, research_website
from app.models import (
    Company,
    IntelligenceMonitoringRun,
    IntelligenceMonitoringSourceResult,
    IntelligenceRecord,
    IntelligenceSource,
)
from app.services.source_discovery import normalize_source_url
from app.services.source_management import CompanyMissingError


MAX_PAGES_PER_SOURCE = 8


@dataclass(frozen=True)
class IntelligenceCollectionSummary:
    company_id: int
    sources_checked: int
    pages_collected: int
    records_created: int
    duplicates_skipped: int
    records: tuple[IntelligenceRecord, ...]
    errors: tuple[str, ...]
    monitoring_run_id: int
    run_status: str
    failure_count: int


def _normalize_content(content: str) -> str:
    """Normalize whitespace and case for stable snapshot comparison."""
    return re.sub(r"\s+", " ", content).strip().casefold()


def _is_failed_detail(detail: str) -> bool:
    lowered = detail.casefold()
    if lowered.startswith(("http://", "https://")) and ": " in detail:
        return True
    return (
        "no website pages could be researched" in lowered
        or "page has no explicit title" in lowered
        or "page processing failed" in lowered
    )


def _failed_page_count(details: list[str]) -> int:
    failed_urls: set[str] = set()
    for detail in details:
        if not detail.startswith(("http://", "https://")) or ": " not in detail:
            continue
        url = detail.split(": ", 1)[0]
        path = urlsplit(url).path.casefold()
        if path.endswith(".xml") or "sitemap" in path:
            continue
        failed_urls.add(url)
    return len(failed_urls)


def collect_company_intelligence(
    session: Session,
    company_id: int,
    *,
    max_pages_per_source: int = MAX_PAGES_PER_SOURCE,
    run_type: str = "manual",
    source_ids: tuple[int, ...] | None = None,
) -> IntelligenceCollectionSummary:
    """Fetch approved and active sources and persist unique evidence snapshots.

    The caller owns the transaction and must commit or roll it back. Collection
    uses the shared website collector, including its URL, robots.txt, redirect,
    anti-bot, and access restriction checks.
    """
    if session.get(Company, company_id) is None:
        raise CompanyMissingError
    if not 1 <= max_pages_per_source <= 25:
        raise ValueError("max_pages_per_source must be between 1 and 25.")
    if run_type not in {"manual", "weekly", "monthly_audit"}:
        raise ValueError("run_type must be manual, weekly, or monthly_audit.")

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
    existing_records = list(
        session.scalars(
            select(IntelligenceRecord).where(IntelligenceRecord.company_id == company_id)
        ).all()
    )
    known_snapshots = {
        (normalize_source_url(record.evidence_url), _normalize_content(record.content))
        for record in existing_records
    }

    run = IntelligenceMonitoringRun(
        company_id=company_id,
        run_type=run_type,
        started_at=datetime.now(timezone.utc),
        status="running",
        sources_checked=len(sources),
    )
    session.add(run)
    session.flush()

    pages_collected = 0
    duplicates_skipped = 0
    records: list[IntelligenceRecord] = []
    errors: list[str] = []
    failed_sources = 0
    successful_sources = 0

    for source in sources:
        checked_at = datetime.now(timezone.utc)
        source_details: list[str] = []
        source_records_created = 0
        source_pages_collected = 0
        try:
            result = research_website(source.url, max_pages=max_pages_per_source)
        except CollectionError as exc:
            detail = f"Source {source.id} ({source.url}): {exc}"
            errors.append(detail)
            source_details.append(detail)
            session.add(
                IntelligenceMonitoringSourceResult(
                    monitoring_run_id=run.id,
                    source_id=source.id,
                    status="failed",
                    pages_checked=0,
                    new_records_created=0,
                    details=source_details,
                    checked_at=checked_at,
                )
            )
            failed_sources += 1
            session.flush()
            continue
        except Exception as exc:  # Keep one failing source from stopping the batch.
            detail = f"Source {source.id} ({source.url}): collection failed ({type(exc).__name__})."
            errors.append(detail)
            source_details.append(detail)
            session.add(
                IntelligenceMonitoringSourceResult(
                    monitoring_run_id=run.id,
                    source_id=source.id,
                    status="failed",
                    pages_checked=0,
                    new_records_created=0,
                    details=source_details,
                    checked_at=checked_at,
                )
            )
            failed_sources += 1
            session.flush()
            continue

        source_details.extend(result.warnings)
        errors.extend(f"Source {source.id}: {warning}" for warning in result.warnings)
        source_pages_collected = len(result.pages)
        pages_collected += source_pages_collected
        source_pages_checked = source_pages_collected + _failed_page_count(list(result.warnings))
        for page in result.pages:
            if not page.title or not page.title.strip():
                detail = f"Source {source.id} ({page.url}): page has no explicit title; record skipped."
                errors.append(detail)
                source_details.append(detail)
                continue
            normalized_url = normalize_source_url(page.url)
            normalized_content = _normalize_content(page.text)
            snapshot_key = (normalized_url, normalized_content)
            if snapshot_key in known_snapshots:
                duplicates_skipped += 1
                continue

            record = IntelligenceRecord(
                company_id=company_id,
                source_id=source.id,
                title=page.title.strip()[:512],
                content=page.text,
                published_at=page.published_at,
                category=source.category,
                verification_status="unverified",
                evidence_url=page.url,
            )
            session.add(record)
            records.append(record)
            source_records_created += 1
            known_snapshots.add(snapshot_key)

        source_failures = [detail for detail in source_details if _is_failed_detail(detail)]
        source_status = (
            "completed" if not source_failures
            else "partial" if source_pages_collected > 0 or source_records_created > 0
            else "failed"
        )
        if source_status in {"partial", "failed"}:
            failed_sources += 1
        if source_status in {"completed", "partial"}:
            successful_sources += 1
        session.add(
            IntelligenceMonitoringSourceResult(
                monitoring_run_id=run.id,
                source_id=source.id,
                status=source_status,
                pages_checked=source_pages_checked,
                new_records_created=source_records_created,
                details=source_details,
                checked_at=checked_at,
            )
        )
        # Flush each outcome so one later source's access failure cannot discard prior results.
        session.flush()

    run.pages_collected = pages_collected
    run.new_records_created = len(records)
    run.duplicates_skipped = duplicates_skipped
    run.failure_count = failed_sources
    run.status = (
        "completed" if failed_sources == 0
        else "partial" if successful_sources > 0
        else "failed"
    )
    run.completed_at = datetime.now(timezone.utc)
    session.flush()
    return IntelligenceCollectionSummary(
        company_id=company_id,
        sources_checked=len(sources),
        pages_collected=pages_collected,
        records_created=len(records),
        duplicates_skipped=duplicates_skipped,
        records=tuple(records),
        errors=tuple(errors),
        monitoring_run_id=run.id,
        run_status=run.status,
        failure_count=run.failure_count,
    )
