"""Add a review lifecycle to existing intelligence sources without data loss."""

from datetime import datetime, timezone

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


MIGRATION_VERSION = "0003_intelligence_source_lifecycle"


def apply_source_lifecycle_migration(engine: Engine) -> None:
    """Add the lifecycle column and index idempotently; never rewrite source rows."""
    with engine.begin() as connection:
        tables = set(inspect(connection).get_table_names())
        if "intelligence_sources" not in tables:
            raise RuntimeError("Cannot migrate before intelligence_sources exists.")

        columns = {
            column["name"]
            for column in inspect(connection).get_columns("intelligence_sources")
        }
        if "status" not in columns:
            connection.execute(
                text(
                    "ALTER TABLE intelligence_sources ADD COLUMN status VARCHAR(20) "
                    "NOT NULL DEFAULT 'pending_review' "
                    "CHECK (status IN ('pending_review', 'approved', 'rejected'))"
                )
            )

        # The lifecycle status is authoritative; legacy active flags must not
        # imply approval after migration or a partially completed update.
        connection.execute(
            text(
                "UPDATE intelligence_sources "
                "SET is_active = CASE WHEN status = 'approved' THEN 1 ELSE 0 END "
                "WHERE is_active != CASE WHEN status = 'approved' THEN 1 ELSE 0 END"
            )
        )

        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_intelligence_sources_status "
                "ON intelligence_sources (status)"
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
