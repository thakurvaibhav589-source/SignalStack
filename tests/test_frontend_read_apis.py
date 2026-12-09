"""Coverage for company listing, intelligence retrieval, and manual health audit APIs."""

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.companies import router as companies_router
from app.api.intelligence import router as intelligence_router
from app.api.sources import router as sources_router
from app.collectors.website import WebsiteHealthProbe
from app.db.base import Base
from app.db.session import get_db
from app.models import (
    Company,
    IntelligenceRecord,
    IntelligenceSource,
    SourceHealthAudit,
)


class FrontendReadAndHealthAuditApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.app = FastAPI()
        self.app.include_router(companies_router)
        self.app.include_router(intelligence_router)
        self.app.include_router(sources_router)

        def override_get_db():
            with self.factory() as session:
                yield session

        self.app.dependency_overrides[get_db] = override_get_db
        with self.factory() as session:
            self.company = Company(
                name="First company",
                website="https://first.example/",
                industry="Education consulting",
                description="Supported profile description.",
                business_context="Serves international students.",
            )
            self.other_company = Company(name="Second company")
            session.add_all((self.company, self.other_company))
            session.flush()
            self.active_source = self._source(
                session, self.company.id, "https://source.example/active"
            )
            self.inactive_source = self._source(
                session,
                self.company.id,
                "https://source.example/inactive",
                is_active=False,
            )
            self.pending_source = self._source(
                session,
                self.company.id,
                "https://source.example/pending",
                status="pending_review",
            )
            self.other_source = self._source(
                session, self.other_company.id, "https://other.example/active"
            )
            now = datetime.now(timezone.utc)
            self.record_older = self._record(
                session,
                self.company.id,
                self.active_source.id,
                title="Older report",
                content="Earlier persisted evidence.",
                discovered_at=now - timedelta(days=1),
                classification="neutral",
                verification_status="unverified",
            )
            self.record_newer = self._record(
                session,
                self.company.id,
                self.active_source.id,
                title="Recent report",
                content="Recent persisted evidence.",
                discovered_at=now,
                classification="threat",
                verification_status="verified",
            )
            self.other_record = self._record(
                session,
                self.other_company.id,
                self.other_source.id,
                title="Other company record",
                content="Company-scoped evidence.",
                discovered_at=now,
            )
            session.commit()
            self.company_id = self.company.id
            self.other_company_id = self.other_company.id
            self.source_id = self.active_source.id
            self.other_record_id = self.other_record.id
            self.older_record_id = self.record_older.id
            self.newer_record_id = self.record_newer.id
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self.engine.dispose()

    @staticmethod
    def _source(
        session,
        company_id: int,
        url: str,
        *,
        status: str = "approved",
        is_active: bool = True,
    ) -> IntelligenceSource:
        source = IntelligenceSource(
            company_id=company_id,
            name=f"Source {url.rsplit('/', 1)[-1]}",
            url=url,
            category="market",
            status=status,
            is_active=is_active,
        )
        session.add(source)
        session.flush()
        return source

    @staticmethod
    def _record(
        session,
        company_id: int,
        source_id: int,
        *,
        title: str,
        content: str,
        discovered_at: datetime,
        classification: str = "unknown",
        verification_status: str = "unverified",
    ) -> IntelligenceRecord:
        record = IntelligenceRecord(
            company_id=company_id,
            source_id=source_id,
            title=title,
            content=content,
            published_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
            discovered_at=discovered_at,
            category="market",
            verification_status=verification_status,
            evidence_url=f"https://evidence.example/{title.lower().replace(' ', '-')}",
            intelligence_classification=classification,
            information_type="development",
            strategic_relevance_score=74,
            business_impact_level="medium",
            urgency_level="low",
            evidence_strength="strong",
            analysis_explanation="Explanation supported by the stored evidence.",
        )
        session.add(record)
        session.flush()
        return record

    def test_company_listing_returns_profile_fields_and_paginates(self) -> None:
        response = self.client.get("/companies?limit=1&offset=0")
        next_page = self.client.get("/companies?limit=1&offset=1")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(next_page.status_code, 200, next_page.text)
        first = response.json()[0]
        self.assertEqual(first["id"], self.company_id)
        self.assertEqual(first["name"], "First company")
        self.assertEqual(first["website"], "https://first.example/")
        self.assertEqual(first["industry"], "Education consulting")
        self.assertEqual(first["description"], "Supported profile description.")
        self.assertEqual(first["business_context"], "Serves international students.")
        self.assertEqual(next_page.json()[0]["id"], self.other_company_id)

    def test_intelligence_records_are_company_scoped_filtered_and_paginated(self) -> None:
        page = self.client.get(
            f"/companies/{self.company_id}/intelligence/records?limit=1&offset=0"
        )
        next_page = self.client.get(
            f"/companies/{self.company_id}/intelligence/records?limit=1&offset=1"
        )
        filtered = self.client.get(
            f"/companies/{self.company_id}/intelligence/records"
            "?category=market&classification=threat&verification_status=verified"
            "&information_type=development"
        )
        wrong_company = self.client.get(
            f"/companies/{self.other_company_id}/intelligence/records"
        )
        self.assertEqual(page.status_code, 200, page.text)
        self.assertEqual(next_page.status_code, 200, next_page.text)
        self.assertEqual([row["id"] for row in page.json()], [self.newer_record_id])
        self.assertEqual([row["id"] for row in next_page.json()], [self.older_record_id])
        item = page.json()[0]
        self.assertEqual(item["title"], "Recent report")
        self.assertEqual(item["content"], "Recent persisted evidence.")
        self.assertEqual(item["source_id"], self.source_id)
        self.assertEqual(item["category"], "market")
        self.assertTrue(item["evidence_url"].startswith("https://evidence.example/"))
        self.assertIsNotNone(item["published_at"])
        self.assertIsNotNone(item["discovered_at"])
        self.assertEqual(item["verification_status"], "verified")
        self.assertEqual(item["intelligence_classification"], "threat")
        self.assertEqual(item["strategic_relevance_score"], 74)
        self.assertEqual(item["business_impact_level"], "medium")
        self.assertEqual(item["urgency_level"], "low")
        self.assertEqual(item["evidence_strength"], "strong")
        self.assertIn("stored evidence", item["analysis_explanation"])
        self.assertEqual([row["id"] for row in filtered.json()], [self.newer_record_id])
        self.assertEqual([row["id"] for row in wrong_company.json()], [self.other_record_id])
        with self.factory() as session:
            untouched = session.get(IntelligenceRecord, self.older_record_id)
            self.assertEqual(untouched.title, "Older report")
            self.assertEqual(untouched.verification_status, "unverified")

    def test_intelligence_records_returns_404_for_missing_company(self) -> None:
        response = self.client.get("/companies/99999/intelligence/records")
        self.assertEqual(response.status_code, 404)

    def test_manual_audit_only_checks_eligible_sources_for_requested_company(self) -> None:
        with patch(
            "app.services.source_health_audit.probe_website_health",
            return_value=WebsiteHealthProbe("available", 200, "allowed"),
        ) as probe:
            response = self.client.post(
                f"/companies/{self.company_id}/sources/health/audit"
            )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["company_id"], self.company_id)
        self.assertEqual(body["sources_checked"], 1)
        self.assertEqual(body["available"], 1)
        self.assertEqual(body["failed"], 0)
        self.assertEqual(body["results"][0]["source_id"], self.source_id)
        self.assertEqual(body["results"][0]["http_status_code"], 200)
        probe.assert_called_once_with(self.active_source.url)
        with self.factory() as session:
            audits = session.scalars(select(SourceHealthAudit)).all()
            self.assertEqual(len(audits), 1)
            self.assertEqual(audits[0].company_id, self.company_id)
            self.assertEqual(audits[0].source_id, self.source_id)

    def test_manual_audit_returns_failure_details_and_missing_company_is_404(self) -> None:
        with patch(
            "app.services.source_health_audit.probe_website_health",
            side_effect=RuntimeError("mocked probe failure"),
        ):
            response = self.client.post(
                f"/companies/{self.company_id}/sources/health/audit"
            )
        missing = self.client.post(
            "/companies/99999/sources/health/audit"
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["failed"], 1)
        self.assertEqual(body["results"][0]["availability_status"], "error")
        self.assertIn("unexpectedly", body["results"][0]["error_details"])
        self.assertEqual(missing.status_code, 404)

    def test_manual_audit_unexpected_service_failure_rolls_back(self) -> None:
        with patch(
            "app.api.sources.audit_company_sources",
            side_effect=RuntimeError("simulated service failure"),
        ):
            response = self.client.post(
                f"/companies/{self.company_id}/sources/health/audit"
            )
        self.assertEqual(response.status_code, 500)
        with self.factory() as session:
            self.assertEqual(session.scalars(select(SourceHealthAudit)).all(), [])


if __name__ == "__main__":
    unittest.main()
