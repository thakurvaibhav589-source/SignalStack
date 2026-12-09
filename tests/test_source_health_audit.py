"""Tests for content-free source health checks and append-only audit history."""

import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.sources import router as sources_router
from app.collectors.website import (
    CollectionError,
    RobotsPolicy,
    WebsiteHealthProbe,
    probe_website_health,
)
from app.db.base import Base
from app.db.migrations.source_health_audit import (
    MIGRATION_VERSION,
    apply_source_health_audit_migration,
)
from app.db.session import get_db
from app.models import (
    Company,
    IntelligenceRecord,
    IntelligenceSource,
    SourceHealthAudit,
)
from app.services.source_health_audit import (
    audit_company_sources,
    list_current_source_health,
    list_source_health_history,
)


class WebsiteHealthProbeTests(unittest.TestCase):
    def probe_with_response(self, status: int, body: bytes = b""):
        client = MagicMock()
        client.__enter__.return_value = client
        headers = httpx.Headers({"content-type": "text/html; charset=utf-8"})
        with (
            patch("app.collectors.website._validate_public_url"),
            patch("app.collectors.website.httpx.Client", return_value=client),
            patch(
                "app.collectors.website._robots_policy",
                return_value=RobotsPolicy(True, None, ()),
            ),
            patch(
                "app.collectors.website._read_response",
                return_value=(status, headers, body, "https://source.example/"),
            ) as read_response,
        ):
            result = probe_website_health("https://source.example/")
        read_response.assert_called_once()
        self.assertTrue(read_response.call_args.kwargs["check_redirect_robots"])
        self.assertEqual(read_response.call_args.kwargs["body_limit"], 8192)
        return result

    def test_http_success_is_available_without_returning_page_content(self) -> None:
        result = self.probe_with_response(200, b"<html><body>private page content</body></html>")
        self.assertEqual(result.availability_status, "available")
        self.assertEqual(result.http_status_code, 200)
        self.assertEqual(result.robots_access_status, "allowed")
        self.assertIsNone(result.error_details)
        self.assertFalse(hasattr(result, "content"))

    def test_http_errors_and_access_denial_are_reported(self) -> None:
        server_error = self.probe_with_response(503)
        denied = self.probe_with_response(403)
        self.assertEqual(server_error.availability_status, "unavailable")
        self.assertEqual(server_error.http_status_code, 503)
        self.assertIn("HTTP 503", server_error.error_details)
        self.assertEqual(denied.availability_status, "blocked")
        self.assertEqual(denied.http_status_code, 403)

    def test_http_202_and_challenge_markup_are_detected(self) -> None:
        verification = self.probe_with_response(202)
        challenge = self.probe_with_response(
            200, b"<html>Verify you are human</html>"
        )
        self.assertEqual(verification.availability_status, "challenge")
        self.assertEqual(challenge.availability_status, "challenge")

    def test_robots_denial_and_unavailable_policy_fail_closed(self) -> None:
        client = MagicMock()
        client.__enter__.return_value = client
        disallowing_parser = MagicMock()
        disallowing_parser.can_fetch.return_value = False
        for policy, expected in (
            (RobotsPolicy(False, disallowing_parser, ()), "disallowed"),
            (RobotsPolicy(False, None, ()), "unavailable"),
        ):
            with (
                patch("app.collectors.website._validate_public_url"),
                patch("app.collectors.website.httpx.Client", return_value=client),
                patch("app.collectors.website._robots_policy", return_value=policy),
                patch("app.collectors.website._read_response") as read_response,
            ):
                result = probe_website_health("https://source.example/")
            self.assertEqual(result.robots_access_status, expected)
            read_response.assert_not_called()

    def test_timeout_is_reported_without_following_or_bypassing_restrictions(self) -> None:
        client = MagicMock()
        client.__enter__.return_value = client
        with (
            patch("app.collectors.website._validate_public_url"),
            patch("app.collectors.website.httpx.Client", return_value=client),
            patch(
                "app.collectors.website._robots_policy",
                return_value=RobotsPolicy(True, None, ()),
            ),
            patch(
                "app.collectors.website._read_response",
                side_effect=CollectionError("The website request timed out."),
            ) as read_response,
        ):
            result = probe_website_health("https://source.example/")
        self.assertEqual(result.availability_status, "unavailable")
        self.assertEqual(result.robots_access_status, "allowed")
        self.assertIn("timed out", result.error_details)
        self.assertTrue(read_response.call_args.kwargs["check_redirect_robots"])


class SourceHealthAuditServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.session: Session = self.factory()
        self.company = Company(name="Health Company")
        self.other_company = Company(name="Other Health Company")
        self.session.add_all((self.company, self.other_company))
        self.session.flush()
        self.source = self.add_source(self.company, "https://health.example/")
        self.other_source = self.add_source(self.other_company, "https://other.example/")
        self.inactive = self.add_source(
            self.company, "https://inactive.example/", is_active=False
        )
        self.pending = self.add_source(
            self.company, "https://pending.example/", status="pending_review"
        )
        self.rejected = self.add_source(
            self.company, "https://rejected.example/", status="rejected"
        )
        self.session.commit()

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()

    def add_source(
        self,
        company: Company,
        url: str,
        *,
        status: str = "approved",
        is_active: bool = True,
    ) -> IntelligenceSource:
        source = IntelligenceSource(
            company_id=company.id,
            name=f"Source {url}",
            url=url,
            category="market",
            status=status,
            is_active=is_active,
        )
        self.session.add(source)
        self.session.flush()
        return source

    @staticmethod
    def probe(
        status: str,
        http_status: int | None,
        robots: str = "allowed",
        error: str | None = None,
    ) -> WebsiteHealthProbe:
        return WebsiteHealthProbe(status, http_status, robots, error)

    def test_only_approved_active_sources_are_audited_and_records_are_preserved(self) -> None:
        evidence = IntelligenceRecord(
            company_id=self.company.id,
            source_id=self.source.id,
            title="Existing evidence",
            content="Historical intelligence content.",
            category="market",
            verification_status="unverified",
            evidence_url="https://health.example/evidence",
        )
        self.session.add(evidence)
        self.session.commit()
        with patch(
            "app.services.source_health_audit.probe_website_health",
            return_value=self.probe("available", 200),
        ) as probe:
            summary = audit_company_sources(self.session, self.company.id)
        self.session.commit()
        self.assertEqual(summary.sources_checked, 1)
        self.assertEqual(summary.available, 1)
        probe.assert_called_once_with(self.source.url)
        audit = self.session.scalar(select(SourceHealthAudit))
        saved_evidence = self.session.get(IntelligenceRecord, evidence.id)
        self.assertEqual(audit.source_id, self.source.id)
        self.assertEqual(audit.availability_status, "available")
        self.assertEqual(audit.http_status_code, 200)
        self.assertEqual(audit.consecutive_failure_count, 0)
        self.assertIsNotNone(audit.last_successful_check_at)
        self.assertEqual(saved_evidence.content, "Historical intelligence content.")
        self.assertEqual(saved_evidence.evidence_url, evidence.evidence_url)
        self.assertEqual(
            len(self.session.scalars(select(IntelligenceRecord)).all()), 1
        )

    def test_consecutive_failures_increment_and_success_recovers_without_erasing_history(self) -> None:
        with patch(
            "app.services.source_health_audit.probe_website_health",
            side_effect=[
                self.probe("blocked", 403, error="Access denied."),
                self.probe("unavailable", None, "unavailable", "robots.txt timeout."),
                self.probe("available", 200),
            ],
        ):
            first = audit_company_sources(self.session, self.company.id)
            self.session.commit()
            second = audit_company_sources(self.session, self.company.id)
            self.session.commit()
            third = audit_company_sources(self.session, self.company.id)
            self.session.commit()

        audits = self.session.scalars(
            select(SourceHealthAudit)
            .where(SourceHealthAudit.source_id == self.source.id)
            .order_by(SourceHealthAudit.audited_at, SourceHealthAudit.id)
        ).all()
        self.assertEqual((first.failed, second.failed, third.available), (1, 1, 1))
        self.assertEqual(
            [audit.consecutive_failure_count for audit in audits], [1, 2, 0]
        )
        self.assertIsNone(audits[0].last_successful_check_at)
        self.assertEqual(
            audits[2].last_successful_check_at, audits[2].audited_at
        )
        self.assertEqual(len(audits), 3)

    def test_unexpected_source_failure_does_not_stop_other_sources(self) -> None:
        second = self.add_source(self.company, "https://second-health.example/")
        self.session.commit()
        with patch(
            "app.services.source_health_audit.probe_website_health",
            side_effect=[
                RuntimeError("unexpected probe failure"),
                self.probe("available", 200),
            ],
        ):
            summary = audit_company_sources(self.session, self.company.id)
            self.session.commit()
        audits = self.session.scalars(
            select(SourceHealthAudit).order_by(SourceHealthAudit.source_id)
        ).all()
        self.assertEqual(summary.sources_checked, 2)
        self.assertEqual(summary.failed, 1)
        self.assertEqual(summary.available, 1)
        self.assertEqual(
            [(audit.source_id, audit.availability_status) for audit in audits],
            [(self.source.id, "error"), (second.id, "available")],
        )

    def test_company_isolation_for_audits_and_health_history(self) -> None:
        with patch(
            "app.services.source_health_audit.probe_website_health",
            return_value=self.probe("available", 204),
        ):
            summary = audit_company_sources(self.session, self.other_company.id)
            self.session.commit()
        self.assertEqual(summary.sources_checked, 1)
        self.assertEqual(
            [row.source_id for row in list_source_health_history(
                self.session, self.other_company.id
            )],
            [self.other_source.id],
        )
        self.assertEqual(
            list_source_health_history(self.session, self.company.id), []
        )

    def test_current_health_lists_eligible_sources_and_latest_result(self) -> None:
        with patch(
            "app.services.source_health_audit.probe_website_health",
            return_value=self.probe("available", 200),
        ):
            audit_company_sources(self.session, self.company.id)
            self.session.commit()
        current = list_current_source_health(self.session, self.company.id)
        self.assertEqual([source.id for source, _audit in current], [self.source.id])
        self.assertEqual(current[0][1].availability_status, "available")

    def test_health_endpoints_are_company_scoped_and_return_history(self) -> None:
        with patch(
            "app.services.source_health_audit.probe_website_health",
            return_value=self.probe("available", 200),
        ):
            audit_company_sources(self.session, self.company.id)
            self.session.commit()
        app = FastAPI()
        app.include_router(sources_router)
        factory = self.factory

        def override_get_db():
            with factory() as session:
                yield session

        app.dependency_overrides[get_db] = override_get_db
        with TestClient(app) as client:
            health = client.get(f"/companies/{self.company.id}/sources/health")
            history = client.get(
                f"/companies/{self.company.id}/sources/health/history"
            )
            other = client.get(
                f"/companies/{self.other_company.id}/sources/health/history"
            )
        self.assertEqual(health.status_code, 200, health.text)
        self.assertEqual(health.json()[0]["availability_status"], "available")
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(history.json()[0]["source_id"], self.source.id)
        self.assertEqual(other.json(), [])


class SourceHealthMigrationTests(unittest.TestCase):
    def test_additive_migration_is_idempotent_and_preserves_intelligence_records(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        try:
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE companies (id INTEGER PRIMARY KEY)"))
                connection.execute(text(
                    "CREATE TABLE intelligence_sources (id INTEGER PRIMARY KEY, company_id INTEGER)"
                ))
                connection.execute(text(
                    "CREATE TABLE intelligence_records (id INTEGER PRIMARY KEY, content TEXT)"
                ))
                connection.execute(text(
                    "INSERT INTO intelligence_records VALUES (1, 'preserve this evidence')"
                ))
            apply_source_health_audit_migration(engine)
            apply_source_health_audit_migration(engine)
            with engine.connect() as connection:
                tables = set(inspect(connection).get_table_names())
                evidence = connection.execute(text(
                    "SELECT content FROM intelligence_records WHERE id=1"
                )).scalar_one()
                migration_count = connection.execute(text(
                    "SELECT COUNT(*) FROM app_schema_migrations WHERE version=:version"
                ), {"version": MIGRATION_VERSION}).scalar_one()
            self.assertIn("source_health_audits", tables)
            self.assertEqual(evidence, "preserve this evidence")
            self.assertEqual(migration_count, 1)
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
