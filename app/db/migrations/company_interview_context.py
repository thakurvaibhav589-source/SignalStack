"""Add company setup details and per-interview question snapshots."""

from datetime import datetime, timezone

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


MIGRATION_VERSION = "0008_company_interview_context"
ADDED_COLUMNS = {
    "companies": {
        "products_and_services": "TEXT",
        "target_customers": "TEXT",
        "geographic_presence": "TEXT",
    },
    "company_interviews": {"question_set_json": "TEXT"},
}


def apply_company_interview_context_migration(engine: Engine) -> None:
    """Add nullable context fields without changing existing rows or responses."""
    with engine.begin() as connection:
        tables = set(inspect(connection).get_table_names())
        missing = set(ADDED_COLUMNS) - tables
        if missing:
            raise RuntimeError(
                "Cannot add interview context before required tables exist: "
                + ", ".join(sorted(missing))
            )

        for table, additions in ADDED_COLUMNS.items():
            existing = {
                column["name"] for column in inspect(connection).get_columns(table)
            }
            for name, definition in additions.items():
                if name not in existing:
                    connection.execute(
                        text(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
                    )
                    existing.add(name)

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
