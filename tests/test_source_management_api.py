"""Integration tests for company source CRUD and lifecycle endpoints."""

import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.api.sources import router
from app.db.base import Base
from app.db.session import get_db
from app.models import Company, IntelligenceSource


class SourceManagementApiTests(unittest.TestCase):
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
            companies = [
                Company(name="Source Test One", website="https://one.example"),
                Company(name="Source Test Two", website="https://two.example"),
            ]
            session.add_all(companies)
            session.commit()
            self.company_id, self.other_company_id = [company.id for company in companies]
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self.engine.dispose()

    def create_source(self) -> dict:
        response = self.client.post(
            f"/companies/{self.company_id}/sources",
            json={
                "name": "Customer interviews",
                "url": "https://example.org/research",
                "category": "customers",
                "reason": "Direct customer feedback.",
                "credibility": 85,
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_create_list_get_and_update_source(self) -> None:
        source = self.create_source()
        self.assertEqual(source["company_id"], self.company_id)
        self.assertEqual(source["status"], "pending_review")
        self.assertFalse(source["is_active"])

        listed = self.client.get(f"/companies/{self.company_id}/sources")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual([item["id"] for item in listed.json()], [source["id"]])

        detail = self.client.get(
            f"/companies/{self.company_id}/sources/{source['id']}"
        )
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()["url"], "https://example.org/research")

        updated = self.client.patch(
            f"/companies/{self.company_id}/sources/{source['id']}",
            json={
                "name": "Verified customer interviews",
                "category": "market",
                "credibility": 92.5,
            },
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["name"], "Verified customer interviews")
        self.assertEqual(updated.json()["category"], "market")
        self.assertEqual(updated.json()["credibility"], 92.5)
        self.assertEqual(updated.json()["status"], "pending_review")

        with self.session_factory() as session:
            stored = session.scalar(
                select(IntelligenceSource).where(IntelligenceSource.id == source["id"])
            )
            self.assertEqual(stored.company_id, self.company_id)
            self.assertEqual(stored.status, "pending_review")

    def test_status_transitions_control_legacy_active_flag(self) -> None:
        operation = self.app.openapi()["paths"][
            "/companies/{company_id}/sources/{source_id}/status"
        ]["patch"]
        request_schema = operation["requestBody"]["content"]["application/json"]["schema"]
        self.assertEqual(request_schema["$ref"], "#/components/schemas/SourceStatusUpdate")
        status_schema = self.app.openapi()["components"]["schemas"]["SourceStatusUpdate"]
        self.assertEqual(set(status_schema["properties"]), {"status"})
        self.assertEqual(
            status_schema["properties"]["status"]["enum"],
            ["pending_review", "approved", "rejected"],
        )

        source = self.create_source()
        source_url = f"/companies/{self.company_id}/sources/{source['id']}/status"
        for status, active in (
            ("approved", True),
            ("rejected", False),
            ("pending_review", False),
        ):
            response = self.client.patch(source_url, json={"status": status})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["status"], status)
            self.assertEqual(response.json()["is_active"], active)

    def test_validation_rejects_bad_url_category_credibility_and_empty_patch(self) -> None:
        base = {
            "name": "Invalid source",
            "url": "https://example.org",
            "category": "market",
        }
        for invalid_fields in (
            {"url": "ftp://example.org/feed"},
            {"url": "https://user:password@example.org/private"},
            {"category": "finance"},
            {"credibility": -0.1},
            {"credibility": 100.1},
        ):
            response = self.client.post(
                f"/companies/{self.company_id}/sources",
                json={**base, **invalid_fields},
            )
            self.assertEqual(response.status_code, 422, response.text)

        source = self.create_source()
        empty_patch = self.client.patch(
            f"/companies/{self.company_id}/sources/{source['id']}", json={}
        )
        self.assertEqual(empty_patch.status_code, 422)
        invalid_status = self.client.patch(
            f"/companies/{self.company_id}/sources/{source['id']}/status",
            json={"status": "active"},
        )
        self.assertEqual(invalid_status.status_code, 422)

    def test_company_isolation_for_reads_and_updates(self) -> None:
        source = self.create_source()
        paths = (
            f"/companies/{self.other_company_id}/sources/{source['id']}",
            f"/companies/{self.other_company_id}/sources/{source['id']}/status",
        )
        detail = self.client.get(paths[0])
        self.assertEqual(detail.status_code, 404)
        update = self.client.patch(paths[0], json={"name": "Cross-company edit"})
        self.assertEqual(update.status_code, 404)
        status_update = self.client.patch(paths[1], json={"status": "approved"})
        self.assertEqual(status_update.status_code, 404)
        other_list = self.client.get(f"/companies/{self.other_company_id}/sources")
        self.assertEqual(other_list.status_code, 200)
        self.assertEqual(other_list.json(), [])


if __name__ == "__main__":
    unittest.main()
