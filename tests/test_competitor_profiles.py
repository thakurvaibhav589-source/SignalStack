"""Competitor profile CRUD, evidence enforcement, history, and tenant isolation."""

import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.competitors import router
from app.db.base import Base
from app.db.session import get_db
from app.models import Company, CompetitorProfile, CompetitorProfileHistory, IntelligenceSource


class CompetitorProfileApiTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        with self.factory() as session:
            self.company = Company(name="Study Co", website="https://study.example")
            self.other = Company(name="Other Co", website="https://other.example")
            session.add_all((self.company, self.other)); session.flush()
            self.company_id, self.other_id = self.company.id, self.other.id
            self.source = IntelligenceSource(
                company_id=self.company_id, name="Competitor official page",
                url="https://competitor.example/", category="competitors",
                source_type="competitor_official_website", reason="Relevant official page",
                status="approved", is_active=True,
            )
            session.add(self.source); session.commit(); self.source_id = self.source.id
        app = FastAPI(); app.include_router(router)
        def override_get_db():
            with self.factory() as session: yield session
        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close(); self.engine.dispose()

    def test_create_read_update_and_preserve_history(self):
        payload = {
            "source_id": self.source_id,
            "name": "Competitor",
            "official_website": "https://www.competitor.example/",
            "relationship_type": "direct",
            "relevance_reason": "Offers overlapping study-abroad application support.",
            "products_and_services": "University application guidance",
            "evidence": [{
                "field_name": "products_and_services",
                "url": "https://competitor.example/services",
                "excerpt": "We provide university application guidance to students.",
                "evidence_type": "official_company",
            }],
        }
        created = self.client.post(f"/companies/{self.company_id}/competitors", json=payload)
        self.assertEqual(created.status_code, 201, created.text)
        profile = created.json()
        self.assertEqual(profile["verification_status"], "verified")
        self.assertEqual(profile["review_status"], "needs_review")
        self.assertEqual(len(profile["history"]), 1)
        updated = self.client.patch(
            f"/companies/{self.company_id}/competitors/{profile['id']}",
            json={"relevance_reason": "Overlaps on overseas admissions guidance for students."},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(len(updated.json()["history"]), 2)
        self.assertEqual(updated.json()["history"][0]["snapshot"]["relevance_reason"], payload["relevance_reason"])
        listed = self.client.get(f"/companies/{self.company_id}/competitors")
        self.assertEqual([item["id"] for item in listed.json()], [profile["id"]])

    def test_rejects_unbacked_profile_claims_and_duplicate_website(self):
        payload = {
            "name": "Competitor", "official_website": "https://competitor.example/",
            "relevance_reason": "Relevant due to overlapping CRM business software.",
            "products_and_services": "CRM software",
        }
        rejected = self.client.post(f"/companies/{self.company_id}/competitors", json=payload)
        self.assertEqual(rejected.status_code, 422)
        payload.pop("products_and_services")
        created = self.client.post(f"/companies/{self.company_id}/competitors", json=payload)
        self.assertEqual(created.status_code, 201, created.text)
        duplicate = dict(payload, name="Alias", official_website="https://www.competitor.example/")
        self.assertEqual(self.client.post(f"/companies/{self.company_id}/competitors", json=duplicate).status_code, 409)

    def test_company_isolation_and_linked_source_ownership(self):
        payload = {
            "source_id": self.source_id, "name": "Competitor",
            "official_website": "https://competitor.example/",
            "relevance_reason": "A direct CRM substitute with the same target users.",
        }
        created = self.client.post(f"/companies/{self.company_id}/competitors", json=payload)
        self.assertEqual(created.status_code, 201, created.text)
        profile_id = created.json()["id"]
        self.assertEqual(self.client.get(f"/companies/{self.other_id}/competitors/{profile_id}").status_code, 404)
        self.assertEqual(self.client.get("/companies/999/competitors").status_code, 404)
        bad_source = dict(payload, name="Other", official_website="https://other-competitor.example/")
        with self.factory() as session:
            foreign_source = IntelligenceSource(
                company_id=self.other_id, name="Foreign", url="https://foreign.example/",
                category="competitors", status="approved", is_active=True,
            )
            session.add(foreign_source); session.commit(); foreign_id = foreign_source.id
        bad_source["source_id"] = foreign_id
        self.assertEqual(self.client.post(f"/companies/{self.company_id}/competitors", json=bad_source).status_code, 422)

    def test_no_company_records_are_written_by_failed_requests(self):
        with self.factory() as session:
            self.assertEqual(session.scalar(select(CompetitorProfile.id)), None)
            self.assertEqual(session.scalar(select(CompetitorProfileHistory.id)), None)

