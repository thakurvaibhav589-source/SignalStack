"""Verify the interview migration is additive and idempotent."""

import unittest

from sqlalchemy import create_engine, inspect, text

from app.db.base import Base
from app.db.migrations.adaptive_interview import (
    MIGRATION_VERSION,
    apply_adaptive_interview_migration,
)
import app.models  # noqa: F401 Register additive table models.


class CompanyInterviewMigrationTests(unittest.TestCase):
    def test_migration_preserves_legacy_response_and_is_idempotent(self) -> None:
        engine = create_engine("sqlite://")
        try:
            with engine.begin() as connection:
                connection.execute(
                    text("CREATE TABLE companies (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
                )
                connection.execute(
                    text(
                        "CREATE TABLE interview_responses ("
                        "id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL, "
                        "question TEXT NOT NULL, answer TEXT NOT NULL, created_at DATETIME NOT NULL)"
                    )
                )
                connection.execute(
                    text("INSERT INTO companies (id, name) VALUES (1, 'Legacy Co')")
                )
                connection.execute(
                    text(
                        "INSERT INTO interview_responses "
                        "(id, company_id, question, answer, created_at) "
                        "VALUES (17, 1, 'Legacy question', 'Legacy answer', '2025-01-01')"
                    )
                )

            # Startup creates only the new tables; create_all leaves the legacy
            # interview_responses table and its rows intact.
            Base.metadata.create_all(engine)
            apply_adaptive_interview_migration(engine)
            apply_adaptive_interview_migration(engine)

            columns = {
                column["name"]
                for column in inspect(engine).get_columns("interview_responses")
            }
            self.assertTrue(
                {
                    "interview_id",
                    "question_key",
                    "question_order",
                    "sequence_number",
                    "response_type",
                    "response_status",
                    "parent_response_id",
                }
                <= columns
            )
            with engine.connect() as connection:
                legacy = connection.execute(
                    text(
                        "SELECT id, company_id, question, answer, response_type, response_status "
                        "FROM interview_responses WHERE id = 17"
                    )
                ).mappings().one()
                self.assertEqual(legacy["company_id"], 1)
                self.assertEqual(legacy["question"], "Legacy question")
                self.assertEqual(legacy["answer"], "Legacy answer")
                self.assertEqual(legacy["response_type"], "legacy")
                self.assertEqual(legacy["response_status"], "answered")
                self.assertEqual(
                    connection.execute(
                        text("SELECT COUNT(*) FROM app_schema_migrations WHERE version=:version"),
                        {"version": MIGRATION_VERSION},
                    ).scalar_one(),
                    1,
                )
                self.assertEqual(
                    connection.execute(text("SELECT COUNT(*) FROM companies")).scalar_one(),
                    1,
                )
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
