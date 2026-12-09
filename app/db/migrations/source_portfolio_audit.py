"""Add append-only monthly source portfolio audit reports."""

from datetime import datetime, timezone

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.models.source_portfolio_audit import SourcePortfolioAudit


MIGRATION_VERSION = "0009_source_portfolio_audit"


def apply_source_portfolio_audit_migration(engine: Engine) -> None:
    """Create the new history table idempotently; existing tables/rows are untouched."""
    with engine.begin() as connection:
        tables = set(inspect(connection).get_table_names())
        if "companies" not in tables or "intelligence_sources" not in tables:
            raise RuntimeError(
                "Cannot add source portfolio history before company and source tables exist."
            )
        SourcePortfolioAudit.__table__.create(bind=connection, checkfirst=True)
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_source_portfolio_company_audited "
            "ON source_portfolio_audits (company_id, audited_at)"
        ))
        connection.execute(text(
            "CREATE TABLE IF NOT EXISTS app_schema_migrations "
            "(version VARCHAR(100) PRIMARY KEY, applied_at DATETIME NOT NULL)"
        ))
        connection.execute(
            text(
                "INSERT OR IGNORE INTO app_schema_migrations (version, applied_at) "
                "VALUES (:version, :applied_at)"
            ),
            {
                "version": MIGRATION_VERSION,
                "applied_at": datetime.now(timezone.utc).isoformat(),
            },
        )
