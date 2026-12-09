"""Portfolio audit tests use an isolated SQLite database and no network calls."""

import unittest
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.sources import router as sources_router
from app.db.base import Base
from app.db.migrations.source_portfolio_audit import (
    MIGRATION_VERSION,
    apply_source_portfolio_audit_migration,
)
from app.db.session import get_db
from app.models import (
    Company,
    IntelligenceSource,
    SourceHealthAudit,
    SourcePortfolioAudit,
)
from app.services.source_portfolio_audit import audit_company_source_portfolio


class SourcePortfolioAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        with self.factory() as session:
            self.company = Company(
                name="Context Co",
                industry="International education consulting",
                products_and_services="University admissions guidance",
            )
            session.add(self.company)
            session.flush()
            self.company_id = self.company.id
            self.source = IntelligenceSource(
                company_id=self.company_id,
                name="International admissions provider",
                url="https://source.example/",
                category="competitors",
                reason="International university admission guidance competitor.",
                status="approved",
                is_active=True,
                created_at=datetime(2026, 1, 10, tzinfo=timezone.utc),
            )
            duplicate = IntelligenceSource(
                company_id=self.company_id,
                name="Duplicate pending source",
                url="https://www.source.example/?utm_source=copy",
                category="market",
                reason="No contextual evidence.",
                status="pending_review",
                is_active=False,
                created_at=datetime(2026, 1, 10, tzinfo=timezone.utc),
            )
            session.add_all((self.source, duplicate))
            session.flush()
            self.source_id = self.source.id
            session.add(SourceHealthAudit(
                company_id=self.company_id,
                source_id=self.source_id,
                audited_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                availability_status="unavailable",
                http_status_code=503,
                robots_access_status="allowed",
                error_details="HTTP 503",
                consecutive_failure_count=2,
                last_successful_check_at=None,
            ))
            session.commit()

    def tearDown(self) -> None:
        self.engine.dispose()

    def test_audit_preserves_sources_flags_health_duplicates_and_category_gaps(self) -> None:
        with self.factory() as session:
            audit = audit_company_source_portfolio(session, self.company_id)
            session.commit()
            self.assertEqual(audit.status, "completed")
            self.assertEqual(audit.sources_reviewed, 2)
            self.assertEqual(audit.duplicates_found, 1)
            self.assertEqual(audit.inactive_sources, 1)
            self.assertEqual(audit.unhealthy_sources, 1)
            self.assertIn("duplicate_review", {item["type"] for item in audit.report["recommendations"]})
            self.assertIn("health_review", {item["type"] for item in audit.report["recommendations"]})
            self.assertIn("coverage_gap", {item["type"] for item in audit.report["recommendations"]})
            self.assertEqual(session.get(IntelligenceSource, self.source_id).status, "approved")
            self.assertTrue(session.get(IntelligenceSource, self.source_id).is_active)

    def test_audit_history_is_append_only_and_detects_new_or_declining_sources(self) -> None:
        with self.factory() as session:
            first = audit_company_source_portfolio(
                session, self.company_id, audited_at=datetime(2026, 2, 1, tzinfo=timezone.utc)
            )
            session.commit()
            first_report = dict(first.report)

            company = session.get(Company, self.company_id)
            company.industry = "Heavy vehicle manufacturing"
            company.products_and_services = "Trucks and electric vehicles"
            company.business_context = "Expansion into fleet electrification and heavy vehicles."
            session.add(IntelligenceSource(
                company_id=self.company_id,
                name="New market source",
                url="https://market.example/",
                category="market",
                reason="Vehicle manufacturing market updates.",
                status="pending_review",
                is_active=False,
                created_at=datetime(2026, 2, 15, tzinfo=timezone.utc),
            ))
            second = audit_company_source_portfolio(
                session, self.company_id, audited_at=datetime(2026, 3, 1, tzinfo=timezone.utc)
            )
            session.commit()

            self.assertEqual(first.report, first_report)
            self.assertEqual(second.new_sources_since_previous, 1)
            self.assertIn(
                self.source_id,
                [item["source_id"] for item in second.report["sources"] if item["declining_relevance"]],
            )
            self.assertEqual(
                session.scalar(select(func.count(SourcePortfolioAudit.id)).where(
                    SourcePortfolioAudit.company_id == self.company_id
                )),
                2,
            )

    def test_history_api_is_company_scoped_and_paginated(self) -> None:
        with self.factory() as session:
            session.add_all([
                SourcePortfolioAudit(
                    company_id=self.company_id,
                    audited_at=datetime(2026, 1, day, tzinfo=timezone.utc),
                    status="completed",
                    report={"sources": [], "recommendations": []},
                    errors=[],
                ) for day in (1, 2)
            ])
            session.commit()

        app = FastAPI()
        app.include_router(sources_router)

        def override_get_db():
            with self.factory() as session:
                yield session

        app.dependency_overrides[get_db] = override_get_db
        with TestClient(app) as client:
            response = client.get(
                f"/companies/{self.company_id}/sources/portfolio-audits?limit=1&offset=0"
            )
            missing = client.get("/companies/999/sources/portfolio-audits")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(response.json()[0]["company_id"], self.company_id)
        self.assertEqual(missing.status_code, 404)


class SourcePortfolioAuditMigrationTests(unittest.TestCase):
    def test_migration_is_additive_idempotent_and_preserves_rows(self) -> None:
        engine = create_engine("sqlite://")
        try:
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE companies (id INTEGER PRIMARY KEY, name TEXT)"))
                connection.execute(text("CREATE TABLE intelligence_sources (id INTEGER PRIMARY KEY)"))
                connection.execute(text("INSERT INTO companies (id, name) VALUES (1, 'Saved')"))
                connection.execute(text("INSERT INTO intelligence_sources (id) VALUES (7)"))
            apply_source_portfolio_audit_migration(engine)
            apply_source_portfolio_audit_migration(engine)
            with engine.connect() as connection:
                self.assertEqual(connection.execute(text("SELECT name FROM companies WHERE id=1")).scalar_one(), "Saved")
                self.assertEqual(connection.execute(text("SELECT COUNT(*) FROM intelligence_sources")).scalar_one(), 1)
                self.assertEqual(connection.execute(text("SELECT COUNT(*) FROM app_schema_migrations WHERE version=:v"), {"v": MIGRATION_VERSION}).scalar_one(), 1)
                self.assertIn("source_portfolio_audits", __import__("sqlalchemy").inspect(connection).get_table_names())
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
