"""Integration coverage for the actual GET /companies/{id} response."""

import unittest
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.companies import router
from app.db.base import Base
from app.db.session import get_db
from app.models import (
    Company,
    CompanyProfileFact,
    CompanyProfileFactEvidence,
    CompanyProfileFactHistory,
)


class CompanyGetApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.app = FastAPI()
        self.app.include_router(router)

        def override_get_db():
            with self.session_factory() as session:
                yield session

        self.app.dependency_overrides[get_db] = override_get_db

        with self.session_factory() as session:
            company = Company(
                name="Signal Stack Test",
                website="https://example.org",
                industry="International education services / study-abroad guidance",
            )
            session.add(company)
            session.flush()
            fact = CompanyProfileFact(
                company_id=company.id,
                field_name="industry",
                status="verified",
                value=company.industry,
                evidence_url="https://example.org/about",
                evidence_excerpt="We provide international education guidance to students.",
            )
            session.add(fact)
            session.flush()
            session.add_all(
                [
                    CompanyProfileFactHistory(
                        fact_id=fact.id,
                        status="unverified",
                        value="Old unsupported value",
                        evidence_url="https://example.org/old",
                        evidence_excerpt="Historical source excerpt.",
                        archived_at=datetime.now(timezone.utc),
                    ),
                    CompanyProfileFactEvidence(
                        fact_id=fact.id,
                        evidence_url="https://example.org/services",
                        evidence_excerpt="Our international education guidance services.",
                        is_current=True,
                    ),
                ]
            )
            session.commit()
            self.company_id = company.id

    def tearDown(self) -> None:
        self.engine.dispose()

    def test_get_company_returns_current_evidence_and_history(self) -> None:
        with TestClient(self.app) as client:
            response = client.get(f"/companies/{self.company_id}")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(
            payload["industry"],
            "International education services / study-abroad guidance",
        )
        industry = next(
            fact for fact in payload["profile_facts"] if fact["field_name"] == "industry"
        )
        self.assertEqual(industry["status"], "verified")
        self.assertEqual(industry["evidence_url"], "https://example.org/about")
        self.assertEqual(len(industry["history"]), 1)
        self.assertEqual(industry["history"][0]["value"], "Old unsupported value")
        self.assertEqual(len(industry["supporting_evidence"]), 1)
        self.assertTrue(industry["supporting_evidence"][0]["is_current"])

    def test_company_registration_and_update_persist_interview_context_fields(self) -> None:
        with TestClient(self.app) as client:
            created = client.post(
                "/companies",
                json={
                    "name": "Context Entry Ltd",
                    "website": "https://context-entry.example",
                    "industry": "Education services",
                    "description": "Manual company description",
                    "products_and_services": "Admissions guidance",
                    "target_customers": "Students",
                    "geographic_presence": "India",
                },
            )
            self.assertEqual(created.status_code, 201, created.text)
            company_id = created.json()["id"]
            self.assertEqual(created.json()["target_customers"], "Students")

            updated = client.patch(
                f"/companies/{company_id}",
                json={"products_and_services": "Admissions and visa guidance"},
            )
            self.assertEqual(updated.status_code, 200, updated.text)
            self.assertEqual(
                updated.json()["products_and_services"],
                "Admissions and visa guidance",
            )

            details = client.get(f"/companies/{company_id}")
        self.assertEqual(details.status_code, 200, details.text)
        self.assertEqual(details.json()["geographic_presence"], "India")

    def test_company_registration_rejects_duplicate_name_or_normalized_website(self) -> None:
        with TestClient(self.app) as client:
            same_name = client.post(
                "/companies",
                json={"name": "  SIGNAL STACK TEST ", "website": "https://different.example/"},
            )
            same_host = client.post(
                "/companies",
                json={"name": "Different name", "website": "https://www.example.org/"},
            )
            count = len(client.get("/companies").json())

        self.assertEqual(same_name.status_code, 409, same_name.text)
        self.assertEqual(same_host.status_code, 409, same_host.text)
        self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
