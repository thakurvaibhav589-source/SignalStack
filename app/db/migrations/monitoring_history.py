"""Add persistent monitoring run and per-source result tables."""

from datetime import datetime, timezone

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.models.intelligence_monitoring import (
    IntelligenceMonitoringRun,
    IntelligenceMonitoringSourceResult,
)


MIGRATION_VERSION = "0006_intelligence_monitoring_history"


def apply_monitoring_history_migration(engine: Engine) -> None:
    """Create only monitoring history tables and indexes; safe to repeat."""
    with engine.begin() as connection:
        tables = set(inspect(connection).get_table_names())
        if not {"companies", "intelligence_sources"}.issubset(tables):
            raise RuntimeError("Cannot add monitoring history before companies and intelligence_sources exist.")

        IntelligenceMonitoringRun.__table__.create(bind=connection, checkfirst=True)
        IntelligenceMonitoringSourceResult.__table__.create(bind=connection, checkfirst=True)
        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_monitoring_runs_company_started "
                "ON intelligence_monitoring_runs (company_id, started_at)"
            )
        )
        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_monitoring_source_results_run "
                "ON intelligence_monitoring_source_results (monitoring_run_id)"
            )
        )
        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_monitoring_source_results_source "
                "ON intelligence_monitoring_source_results (source_id)"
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
