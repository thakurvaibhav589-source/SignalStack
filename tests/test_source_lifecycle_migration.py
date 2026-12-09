"""Verify source lifecycle migration is additive and idempotent."""

import unittest

from sqlalchemy import create_engine, inspect, text

from app.db.base import Base
from app.db.migrations.source_lifecycle import (
    MIGRATION_VERSION,
    apply_source_lifecycle_migration,
)
import app.models  # noqa: F401 Register models for additive table creation.


class SourceLifecycleMigrationTests(unittest.TestCase):
    def test_existing_source_row_is_preserved_and_defaults_to_pending_review(self) -> None:
        engine = create_engine("sqlite://")
        try:
            with engine.begin() as connection:
                connection.execute(
                    text("CREATE TABLE companies (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
                )
                connection.execute(
                    text(
                        "CREATE TABLE intelligence_sources ("
                        "id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL, "
                        "name VARCHAR(255) NOT NULL, url VARCHAR(2048) NOT NULL, "
                        "category VARCHAR(32) NOT NULL, reason TEXT, credibility FLOAT, "
                        "is_active BOOLEAN NOT NULL, created_at DATETIME NOT NULL)"
                    )
                )
                connection.execute(
                    text("INSERT INTO companies (id, name) VALUES (7, 'Existing company')")
                )
                connection.execute(
                    text(
                        "INSERT INTO intelligence_sources "
                        "(id, company_id, name, url, category, reason, credibility, is_active, created_at) "
                        "VALUES (31, 7, 'Existing source', 'https://example.org/feed', "
                        "'market', 'Existing reason', 74, 1, '2025-02-03')"
                    )
                )

            Base.metadata.create_all(engine)
            apply_source_lifecycle_migration(engine)
            apply_source_lifecycle_migration(engine)

            columns = {
                column["name"]
                for column in inspect(engine).get_columns("intelligence_sources")
            }
            self.assertIn("status", columns)
            with engine.connect() as connection:
                row = connection.execute(
                    text(
                        "SELECT id, company_id, name, url, category, reason, credibility, "
                        "is_active, status FROM intelligence_sources WHERE id=31"
                    )
                ).mappings().one()
                self.assertEqual(row["company_id"], 7)
                self.assertEqual(row["name"], "Existing source")
                self.assertEqual(row["url"], "https://example.org/feed")
                self.assertEqual(row["reason"], "Existing reason")
                self.assertEqual(row["credibility"], 74)
                self.assertEqual(row["is_active"], 0)
                self.assertEqual(row["status"], "pending_review")
                self.assertEqual(
                    connection.execute(
                        text("SELECT COUNT(*) FROM intelligence_sources")
                    ).scalar_one(),
                    1,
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
