"""Add append-only source health audit history."""

from datetime import datetime, timezone

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.models.source_health_audit import SourceHealthAudit


MIGRATION_VERSION = "0007_source_health_audit"


def apply_source_health_audit_migration(engine: Engine) -> None:
    """Create the health history table and indexes without altering prior data."""
    with engine.begin() as connection:
        tables = set(inspect(connection).get_table_names())
        if not {"companies", "intelligence_sources"}.issubset(tables):
            raise RuntimeError(
                "Cannot add source health history before companies and intelligence_sources exist."
            )
        SourceHealthAudit.__table__.create(bind=connection, checkfirst=True)
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_source_health_source_audited "
            "ON source_health_audits (source_id, audited_at)"
        ))
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_source_health_company_audited "
            "ON source_health_audits (company_id, audited_at)"
        ))
        connection.execute(text(
            "CREATE TABLE IF NOT EXISTS app_schema_migrations ("
            "version VARCHAR(100) PRIMARY KEY, applied_at DATETIME NOT NULL)"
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
