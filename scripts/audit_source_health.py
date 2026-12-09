"""Run a one-time source health audit for one company.

Invoke from the project root with:
    python -m scripts.audit_source_health COMPANY_ID
"""

import argparse
from collections.abc import Sequence
from datetime import datetime
import sys
from typing import TextIO

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.init_db import initialize_database
from app.db.session import SessionLocal
from app.models import IntelligenceSource, SourceHealthAudit
from app.services.source_health_audit import (
    SourceHealthAuditSummary,
    audit_company_sources,
)
from app.services.source_management import CompanyMissingError


def _positive_company_id(value: str) -> int:
    try:
        company_id = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("company_id must be a positive integer") from exc
    if company_id <= 0:
        raise argparse.ArgumentTypeError("company_id must be a positive integer")
    return company_id


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run one content-free source health audit for a company."
    )
    parser.add_argument(
        "company_id",
        type=_positive_company_id,
        help="ID of the registered company to audit",
    )
    return parser


def _load_audit_rows(
    session: Session, summary: SourceHealthAuditSummary
) -> list[tuple[SourceHealthAudit, IntelligenceSource]]:
    if not summary.audit_ids:
        return []
    return list(session.execute(
        select(SourceHealthAudit, IntelligenceSource)
        .join(IntelligenceSource, IntelligenceSource.id == SourceHealthAudit.source_id)
        .where(SourceHealthAudit.id.in_(summary.audit_ids))
        .order_by(SourceHealthAudit.source_id)
    ).all())


def _format_timestamp(value: datetime | None) -> str:
    return value.isoformat() if value else "never"


def _display_summary(
    summary: SourceHealthAuditSummary,
    rows: list[tuple[SourceHealthAudit, IntelligenceSource]],
    *,
    stdout: TextIO,
    stderr: TextIO,
) -> None:
    print(f"Manual source health audit for company {summary.company_id}", file=stdout)
    print(
        f"Sources checked: {summary.sources_checked} | available: {summary.available} "
        f"| failed: {summary.failed}",
        file=stdout,
    )
    if not summary.sources_checked:
        print("No approved and active sources were eligible.", file=stdout)
    for audit, source in rows:
        http_status = (
            f"HTTP {audit.http_status_code}"
            if audit.http_status_code is not None
            else "HTTP status unavailable"
        )
        print(
            f"- Source {source.id}: {source.name} | {audit.availability_status} | "
            f"{http_status} | robots: {audit.robots_access_status} | "
            f"consecutive failures: {audit.consecutive_failure_count} | "
            f"last success: {_format_timestamp(audit.last_successful_check_at)}",
            file=stdout,
        )
        if audit.error_details:
            print(f"  Details: {audit.error_details}", file=stdout)
    for error in summary.errors:
        print(f"Persistence error: {error}", file=stderr)


def main(argv: Sequence[str] | None = None) -> int:
    """Execute a single-company audit and return a process exit code."""
    args = _parser().parse_args(argv)
    try:
        # Apply the same additive, idempotent schema initialization used by API startup.
        initialize_database()
    except Exception as exc:
        print(
            f"Could not initialize the database schema ({type(exc).__name__}).",
            file=sys.stderr,
        )
        return 1

    session = SessionLocal()
    try:
        summary = audit_company_sources(session, args.company_id)
        rows = _load_audit_rows(session, summary)
        session.commit()
        _display_summary(summary, rows, stdout=sys.stdout, stderr=sys.stderr)
        return 1 if summary.errors else 0
    except CompanyMissingError:
        session.rollback()
        print(f"Company {args.company_id} was not found; no audit was recorded.", file=sys.stderr)
        return 2
    except Exception as exc:
        session.rollback()
        print(
            f"Audit aborted; the transaction was rolled back ({type(exc).__name__}).",
            file=sys.stderr,
        )
        return 1
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
