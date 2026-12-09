"""Add adaptive interview metadata without replacing legacy response rows."""

from datetime import datetime, timezone

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


MIGRATION_VERSION = "0002_adaptive_company_interview"
ADDED_COLUMNS = {
    "interview_id": "INTEGER REFERENCES company_interviews(id) ON DELETE CASCADE",
    "question_key": "VARCHAR(100)",
    "question_order": "INTEGER",
    "sequence_number": "INTEGER",
    "response_type": "VARCHAR(16) NOT NULL DEFAULT 'legacy'",
    "response_status": "VARCHAR(16) NOT NULL DEFAULT 'answered'",
    "parent_response_id": (
        "INTEGER REFERENCES interview_responses(id) ON DELETE SET NULL"
    ),
}


def apply_adaptive_interview_migration(engine: Engine) -> None:
    """Ensure interview metadata columns and indexes exist; safe to run repeatedly."""
    with engine.begin() as connection:
        tables = set(inspect(connection).get_table_names())
        if "interview_responses" not in tables:
            raise RuntimeError("Cannot migrate before interview_responses exists.")

        columns = {
            column["name"]
            for column in inspect(connection).get_columns("interview_responses")
        }
        for name, definition in ADDED_COLUMNS.items():
            if name not in columns:
                connection.execute(
                    text(
                        f"ALTER TABLE interview_responses ADD COLUMN {name} {definition}"
                    )
                )
                columns.add(name)

        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_interview_responses_interview_id "
                "ON interview_responses (interview_id)"
            )
        )
        connection.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_interview_response_sequence "
                "ON interview_responses (interview_id, sequence_number)"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE IF NOT EXISTS app_schema_migrations ("
                "version VARCHAR(100) PRIMARY KEY, "
                "applied_at DATETIME NOT NULL)"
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
