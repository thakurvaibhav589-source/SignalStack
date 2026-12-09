"""Register additive Monday Morning Brief tables and indexes."""

from datetime import datetime, timezone

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.models.executive_brief import ExecutiveBrief, ExecutiveBriefRecordReference


MIGRATION_VERSION = "0005_monday_morning_briefs"


def apply_monday_briefs_migration(engine: Engine) -> None:
    """Create brief tables additively and register the migration idempotently."""
    with engine.begin() as connection:
        tables = set(inspect(connection).get_table_names())
        if "companies" not in tables or "intelligence_records" not in tables:
            raise RuntimeError("Cannot add briefs before companies and intelligence_records exist.")

        # Only create the two new tables; existing application tables and rows are untouched.
        ExecutiveBrief.__table__.create(bind=connection, checkfirst=True)
        ExecutiveBriefRecordReference.__table__.create(bind=connection, checkfirst=True)

        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_executive_briefs_company_generated "
                "ON executive_briefs (company_id, generated_at)"
            )
        )
        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_brief_record_references_record "
                "ON executive_brief_record_references (record_id)"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE IF NOT EXISTS app_schema_migrations ("
                "version VARCHAR(100) PRIMARY KEY, applied_at DATETIME NOT NULL)"
            )
        )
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
