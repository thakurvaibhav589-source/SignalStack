"""Context changes produce append-only review recommendations without mutations."""

import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.companies import router
from app.db.base import Base
from app.db.session import get_db
from app.models import (
    Company, CompanyContextAssessment, CompetitorProfile, IntelligenceRecord,
    IntelligenceSource,
)


class CompanyContextAssessmentTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        with self.factory() as session:
            company = Company(
                name="Context Co", website="https://context.example",
                industry="Business software", products_and_services="CRM for sales teams",
                target_customers="Small and medium businesses",
            )
            other = Company(name="Other Co", website="https://other.example")
            session.add_all((company, other)); session.flush()
            self.company_id, self.other_id = company.id, other.id
            self.source = IntelligenceSource(
                company_id=company.id, name="CRM market developments",
                url="https://crm-news.example/", category="market",
                reason="CRM market developments for business software providers.",
                status="approved", is_active=True,
            )
            session.add(self.source); session.flush(); self.source_id = self.source.id
            self.competitor = CompetitorProfile(
                company_id=company.id, name="CRM Rival", official_website="https://rival.example/",
                relationship_type="direct", relevance_reason="CRM for sales teams.",
                verification_status="unverified", review_status="needs_review", evidence=[],
            )
            self.record = IntelligenceRecord(
                company_id=company.id, source_id=self.source_id, title="CRM market changes",
                content="Preserve this collected evidence unchanged.", category="market",
                verification_status="unverified", evidence_url="https://crm-news.example/change",
            )
            session.add_all((self.competitor, self.record)); session.commit()
            self.record_id, self.competitor_id = self.record.id, self.competitor.id
        app = FastAPI(); app.include_router(router)
        def override_get_db():
            with self.factory() as session: yield session
        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close(); self.engine.dispose()

    def test_company_patch_appends_context_impact_without_touching_evidence_or_sources(self):
        response = self.client.patch(f"/companies/{self.company_id}", json={
            "industry": "Electric vehicle manufacturing",
            "products_and_services": "Electric buses and fleet charging",
            "target_customers": "Transit agencies and commercial fleet operators",
            "business_context": "Expand fleet electrification product line.",
        })
        self.assertEqual(response.status_code, 200, response.text)
        listed = self.client.get(f"/companies/{self.company_id}/context/assessments")
        self.assertEqual(listed.status_code, 200, listed.text)
        report = listed.json()[0]["report"]
        self.assertIn("products_and_services", report["changed_fields"])
        self.assertGreaterEqual(report["source_review_count"], 1)
        self.assertEqual(len(report["source_recommendations"]), 4)
        with self.factory() as session:
            self.assertEqual(session.get(IntelligenceSource, self.source_id).status, "approved")
            self.assertTrue(session.get(IntelligenceSource, self.source_id).is_active)
            self.assertEqual(session.get(CompetitorProfile, self.competitor_id).review_status, "needs_review")
            record = session.get(IntelligenceRecord, self.record_id)
            self.assertEqual(record.content, "Preserve this collected evidence unchanged.")
            self.assertEqual(session.scalar(select(CompanyContextAssessment.id).where(
                CompanyContextAssessment.company_id == self.other_id
            )), None)

    def test_manual_reassessment_and_history_are_company_scoped(self):
        first = self.client.post(f"/companies/{self.company_id}/context/reassess")
        second = self.client.post(f"/companies/{self.company_id}/context/reassess")
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(self.client.get(f"/companies/{self.other_id}/context/assessments").json(), [])
        self.assertEqual(len(self.client.get(f"/companies/{self.company_id}/context/assessments?limit=1").json()), 1)
        self.assertEqual(self.client.get("/companies/999/context/assessments").status_code, 404)

