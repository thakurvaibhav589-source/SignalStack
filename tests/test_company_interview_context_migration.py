"""Verify company interview context schema additions are safe and repeatable."""

import unittest

from sqlalchemy import create_engine, inspect, text

from app.db.migrations.company_interview_context import (
    ADDED_COLUMNS,
    MIGRATION_VERSION,
    apply_company_interview_context_migration,
)


class CompanyInterviewContextMigrationTests(unittest.TestCase):
    def test_additive_migration_preserves_rows_and_is_idempotent(self) -> None:
        engine = create_engine("sqlite://")
        try:
            with engine.begin() as connection:
                connection.execute(
                    text("CREATE TABLE companies (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
                )
                connection.execute(
                    text(
                        "CREATE TABLE company_interviews ("
                        "id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL, status TEXT NOT NULL)"
                    )
                )
                connection.execute(
                    text("INSERT INTO companies (id, name) VALUES (1, 'Preserved Co')")
                )
                connection.execute(
                    text(
                        "INSERT INTO company_interviews (id, company_id, status) "
                        "VALUES (41, 1, 'completed')"
                    )
                )

            apply_company_interview_context_migration(engine)
            apply_company_interview_context_migration(engine)

            for table, columns in ADDED_COLUMNS.items():
                actual = {column["name"] for column in inspect(engine).get_columns(table)}
                self.assertTrue(set(columns) <= actual)
            with engine.connect() as connection:
                self.assertEqual(
                    connection.execute(text("SELECT name FROM companies WHERE id=1")).scalar_one(),
                    "Preserved Co",
                )
                self.assertEqual(
                    connection.execute(
                        text("SELECT status FROM company_interviews WHERE id=41")
                    ).scalar_one(),
                    "completed",
                )
                self.assertEqual(
                    connection.execute(
                        text("SELECT COUNT(*) FROM app_schema_migrations WHERE version=:version"),
                        {"version": MIGRATION_VERSION},
                    ).scalar_one(),
                    1,
                )
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
