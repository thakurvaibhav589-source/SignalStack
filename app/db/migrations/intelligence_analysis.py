"""Add analysis-only intelligence fields while preserving collected records."""

from datetime import datetime, timezone

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


MIGRATION_VERSION = "0004_intelligence_analysis_fields"
ADDED_COLUMNS = {
    "intelligence_classification": "VARCHAR(16) NOT NULL DEFAULT 'unknown'",
    "strategic_relevance_score": (
        "INTEGER CHECK (strategic_relevance_score IS NULL OR "
        "strategic_relevance_score BETWEEN 0 AND 100)"
    ),
    "business_impact_level": "VARCHAR(16) NOT NULL DEFAULT 'unknown'",
    "urgency_level": "VARCHAR(16) NOT NULL DEFAULT 'unknown'",
    "evidence_strength": "VARCHAR(16) NOT NULL DEFAULT 'unknown'",
    "information_type": "VARCHAR(16) NOT NULL DEFAULT 'unknown'",
    "analysis_explanation": "TEXT",
    "analysis_updated_at": "DATETIME",
}


def apply_intelligence_analysis_migration(engine: Engine) -> None:
    """Add missing analysis columns idempotently; never rewrite evidence fields."""
    with engine.begin() as connection:
        tables = set(inspect(connection).get_table_names())
        if "intelligence_records" not in tables:
            raise RuntimeError("Cannot migrate before intelligence_records exists.")

        columns = {
            column["name"]
            for column in inspect(connection).get_columns("intelligence_records")
        }
        for name, definition in ADDED_COLUMNS.items():
            if name not in columns:
                connection.execute(
                    text(f"ALTER TABLE intelligence_records ADD COLUMN {name} {definition}")
                )
                columns.add(name)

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
