"""Migration 0010 adds fields/tables safely and idempotently."""

import unittest

from sqlalchemy import create_engine, inspect, text

from app.db.migrations.competitor_context_quality import (
    MIGRATION_VERSION, apply_competitor_context_quality_migration,
)


class CompetitorContextMigrationTests(unittest.TestCase):
    def test_additive_idempotent_and_preserves_existing_rows(self):
        engine = create_engine("sqlite://")
        try:
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE companies (id INTEGER PRIMARY KEY, name TEXT)"))
                connection.execute(text(
                    "CREATE TABLE intelligence_sources (id INTEGER PRIMARY KEY, company_id INTEGER, "
                    "name TEXT, url TEXT, category TEXT, status TEXT, is_active BOOLEAN)"
                ))
                connection.execute(text(
                    "CREATE TABLE intelligence_records (id INTEGER PRIMARY KEY, information_type TEXT)"
                ))
                connection.execute(text("INSERT INTO companies VALUES (1,'Saved Co')"))
                connection.execute(text(
                    "INSERT INTO intelligence_sources VALUES (4,1,'Reddit feedback',"
                    "'https://reddit.example','customers','pending_review',0)"
                ))
                connection.execute(text("INSERT INTO intelligence_records VALUES (7,'baseline')"))

            apply_competitor_context_quality_migration(engine)
            apply_competitor_context_quality_migration(engine)
            inspector = inspect(engine)
            self.assertTrue({
                "competitor_profiles", "competitor_profile_history", "company_context_assessments"
            }.issubset(set(inspector.get_table_names())))
            source_cols = {column["name"] for column in inspector.get_columns("intelligence_sources")}
            record_cols = {column["name"] for column in inspector.get_columns("intelligence_records")}
            self.assertTrue({"source_type", "access_status", "access_checked_at"}.issubset(source_cols))
            self.assertTrue({"novelty_status", "event_summary", "business_area", "recency_score", "recommended_action"}.issubset(record_cols))
            with engine.connect() as connection:
                self.assertEqual(connection.execute(text("SELECT COUNT(*) FROM companies")).scalar(), 1)
                self.assertEqual(connection.execute(text("SELECT COUNT(*) FROM intelligence_sources")).scalar(), 1)
                self.assertEqual(connection.execute(text("SELECT COUNT(*) FROM intelligence_records")).scalar(), 1)
                self.assertEqual(connection.execute(text(
                    "SELECT source_type FROM intelligence_sources WHERE id=4"
                )).scalar(), "public_discussion")
                self.assertEqual(connection.execute(text(
                    "SELECT novelty_status FROM intelligence_records WHERE id=7"
                )).scalar(), "general_company_information")
                self.assertEqual(connection.execute(text(
                    "SELECT COUNT(*) FROM app_schema_migrations WHERE version=:version"
                ), {"version": MIGRATION_VERSION}).scalar(), 1)
        finally:
            engine.dispose()

    def test_access_backfill_uses_latest_health_result_only(self):
        engine = create_engine("sqlite://")
        try:
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE companies (id INTEGER PRIMARY KEY, name TEXT)"))
                connection.execute(text(
                    "CREATE TABLE intelligence_sources (id INTEGER PRIMARY KEY, company_id INTEGER, "
                    "name TEXT, url TEXT, category TEXT, status TEXT, is_active BOOLEAN)"
                ))
                connection.execute(text(
                    "CREATE TABLE intelligence_records (id INTEGER PRIMARY KEY, information_type TEXT)"
                ))
                connection.execute(text(
                    "CREATE TABLE source_health_audits (id INTEGER PRIMARY KEY, source_id INTEGER, "
                    "availability_status TEXT, robots_access_status TEXT, audited_at TEXT)"
                ))
                connection.execute(text("INSERT INTO companies VALUES (1,'Co')"))
                connection.execute(text(
                    "INSERT INTO intelligence_sources VALUES "
                    "(1,1,'Later blocked','https://blocked.example','market','approved',1),"
                    "(2,1,'Latest available','https://available.example','market','approved',1)"
                ))
                connection.execute(text("INSERT INTO intelligence_records VALUES (1,'unknown')"))
                connection.execute(text(
                    "INSERT INTO source_health_audits VALUES "
                    "(1,1,'available','allowed','2026-01-01T00:00:00'),"
                    "(2,1,'blocked','allowed','2026-01-02T00:00:00'),"
                    "(3,2,'available','allowed','2026-01-03T00:00:00')"
                ))

            apply_competitor_context_quality_migration(engine)
            with engine.connect() as connection:
                statuses = dict(connection.execute(text(
                    "SELECT id,access_status FROM intelligence_sources ORDER BY id"
                )).all())
                self.assertEqual(statuses, {1: "unknown", 2: "public_access_confirmed"})
        finally:
            engine.dispose()

