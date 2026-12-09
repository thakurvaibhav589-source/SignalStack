"""Integration tests for the adaptive company interview REST API."""

import unittest
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.interviews import router
from app.db.base import Base
from app.db.session import get_db
from app.models import Company, CompanyInterview, InterviewResponse


class CompanyInterviewApiTests(unittest.TestCase):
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
            self.company = Company(name="Interview Test Company", website="https://example.org")
            self.other_company = Company(name="Other Company", website="https://other.example")
            session.add_all([self.company, self.other_company])
            session.commit()
            self.company_id = self.company.id
            self.other_company_id = self.other_company.id
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self.engine.dispose()

    def create_interview(self) -> dict:
        response = self.client.post(f"/companies/{self.company_id}/interviews")
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_creation_asks_one_question_and_persists_to_company(self) -> None:
        interview = self.create_interview()
        self.assertEqual(interview["company_id"], self.company_id)
        self.assertEqual(interview["status"], "in_progress")
        self.assertEqual(interview["progress"]["total_questions"], 10)
        self.assertEqual(interview["progress"]["completed_questions"], 0)
        self.assertEqual(interview["current_question"]["key"], "company_overview")
        self.assertEqual(interview["responses"], [])

        with self.session_factory() as session:
            persisted = session.get(CompanyInterview, interview["id"])
            self.assertIsNotNone(persisted)
            self.assertEqual(persisted.company_id, self.company_id)
        listed = self.client.get(f"/companies/{self.company_id}/interviews")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual([item["id"] for item in listed.json()], [interview["id"]])

    def test_new_interview_snapshots_saved_company_context(self) -> None:
        with self.session_factory() as session:
            company = session.get(Company, self.company_id)
            company.description = "We guide students applying to universities abroad."
            company.products_and_services = "Admissions guidance and visa support"
            company.target_customers = "Students planning international education"
            session.commit()

        created = self.create_interview()
        self.assertEqual(created["progress"]["total_questions"], 10)
        self.assertEqual(created["progress"]["completed_questions"], 0)
        self.assertIn("guide students", created["current_question"]["prompt"])

        with self.session_factory() as session:
            company = session.get(Company, self.company_id)
            company.description = "A later profile edit that should not rewrite interview history."
            session.commit()

        saved = self.client.get(
            f"/companies/{self.company_id}/interviews/{created['id']}"
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["current_question"]["prompt"], created["current_question"]["prompt"])

    def test_two_company_interviews_snapshot_distinct_researched_context(self) -> None:
        with self.session_factory() as session:
            zoho = session.get(Company, self.company_id)
            zoho.name = "Zoho"
            zoho.industry = "Business software / cloud applications"
            zoho.description = "A business software suite for sales, finance and HR."
            zoho.products_and_services = "Zoho One business applications"
            zoho.target_customers = "Businesses of all sizes"
            tata = session.get(Company, self.other_company_id)
            tata.name = "Tata Motors"
            tata.industry = "Automotive / automobile manufacturing"
            tata.description = "Manufacturer of cars, trucks and buses."
            tata.products_and_services = "Cars; trucks; buses; electric sedans"
            tata.target_customers = "Taxi service providers"
            session.commit()

        zoho = self.create_interview()
        tata_response = self.client.post(
            f"/companies/{self.other_company_id}/interviews"
        )
        self.assertEqual(tata_response.status_code, 201, tata_response.text)
        tata = tata_response.json()
        self.assertEqual(zoho["progress"]["completed_questions"], 0)
        self.assertEqual(tata["progress"]["completed_questions"], 0)
        self.assertEqual(zoho["progress"]["total_questions"], 10)
        self.assertEqual(tata["progress"]["total_questions"], 10)
        self.assertEqual(zoho["responses"], [])
        self.assertEqual(tata["responses"], [])

        with self.session_factory() as session:
            zoho_snapshot = session.get(CompanyInterview, zoho["id"]).question_set_json
            tata_snapshot = session.get(CompanyInterview, tata["id"]).question_set_json
        zoho_questions = {q["key"]: q["prompt"] for q in json.loads(zoho_snapshot)}
        tata_questions = {q["key"]: q["prompt"] for q in json.loads(tata_snapshot)}
        self.assertNotEqual(zoho_questions["company_overview"], tata_questions["company_overview"])
        self.assertIn("Zoho One", zoho_questions["offerings"])
        self.assertIn("trucks; buses", tata_questions["offerings"].lower())
        self.assertIn("Businesses of all sizes", zoho_questions["customers"])
        self.assertIn("Taxi service providers", tata_questions["customers"])

    def test_switching_between_interviews_keeps_each_interview_and_progress(self) -> None:
        first = self.create_interview()
        saved = self.client.post(
            f"/companies/{self.company_id}/interviews/{first['id']}/answers",
            json={"answer": "We help independent retailers."},
        )
        self.assertEqual(saved.status_code, 200, saved.text)

        second = self.create_interview()
        history = self.client.get(f"/companies/{self.company_id}/interviews")
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(
            {item["id"] for item in history.json()}, {first["id"], second["id"]}
        )

        selected = self.client.get(
            f"/companies/{self.company_id}/interviews/{second['id']}"
        )
        self.assertEqual(selected.status_code, 200, selected.text)
        self.assertEqual(selected.json()["id"], second["id"])
        self.assertEqual(selected.json()["progress"]["completed_questions"], 0)
        self.assertEqual(selected.json()["current_question"]["key"], "company_overview")

        revisited = self.client.get(
            f"/companies/{self.company_id}/interviews/{first['id']}"
        )
        self.assertEqual(revisited.status_code, 200, revisited.text)
        self.assertEqual(revisited.json()["responses"][0]["answer"], "We help independent retailers.")

    def test_answer_can_request_adaptive_follow_up_then_advances_one_question(self) -> None:
        interview = self.create_interview()
        interview_id = interview["id"]
        response = self.client.post(
            f"/companies/{self.company_id}/interviews/{interview_id}/answers",
            json={"answer": "We help small retailers manage inventory.", "request_follow_up": True},
        )
        self.assertEqual(response.status_code, 200, response.text)
        interview = response.json()
        self.assertEqual(interview["current_question"]["type"], "follow_up")
        self.assertEqual(interview["progress"]["completed_questions"], 1)
        self.assertEqual(len(interview["responses"]), 1)
        base_response_id = interview["responses"][0]["id"]

        response = self.client.post(
            f"/companies/{self.company_id}/interviews/{interview_id}/answers",
            json={"answer": "Stockouts are the biggest issue."},
        )
        self.assertEqual(response.status_code, 200, response.text)
        interview = response.json()
        self.assertEqual(interview["current_question"]["key"], "offerings")
        self.assertEqual(interview["progress"]["follow_up_count"], 1)
        self.assertEqual(interview["responses"][1]["response_type"], "follow_up")
        self.assertEqual(interview["responses"][1]["parent_response_id"], base_response_id)

    def test_skipping_records_status_without_fabricating_an_answer(self) -> None:
        interview = self.create_interview()
        interview_id = interview["id"]
        response = self.client.post(
            f"/companies/{self.company_id}/interviews/{interview_id}/answers",
            json={"skip": True},
        )
        self.assertEqual(response.status_code, 200, response.text)
        interview = response.json()
        self.assertEqual(interview["current_question"]["key"], "offerings")
        self.assertEqual(interview["progress"]["skipped_questions"], 1)
        self.assertEqual(interview["responses"][0]["response_status"], "skipped")
        self.assertEqual(interview["responses"][0]["answer"], "")

        with self.session_factory() as session:
            stored = session.scalar(
                select(InterviewResponse).where(
                    InterviewResponse.interview_id == interview_id
                )
            )
            self.assertEqual(stored.answer, "")
            self.assertEqual(stored.response_status, "skipped")

    def test_edit_archives_old_answer_and_updates_progress(self) -> None:
        interview = self.create_interview()
        interview_id = interview["id"]
        response = self.client.post(
            f"/companies/{self.company_id}/interviews/{interview_id}/answers",
            json={"answer": "We help retailers manage stock."},
        )
        response_id = response.json()["responses"][0]["id"]
        updated = self.client.patch(
            f"/companies/{self.company_id}/interviews/{interview_id}/answers/{response_id}",
            json={"answer": "We help independent retailers avoid stockouts."},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        interview = updated.json()
        edited = interview["responses"][0]
        self.assertEqual(edited["answer"], "We help independent retailers avoid stockouts.")
        self.assertEqual(len(edited["history"]), 1)
        self.assertEqual(edited["history"][0]["answer"], "We help retailers manage stock.")
        self.assertEqual(interview["progress"]["answered_questions"], 1)

        updated = self.client.patch(
            f"/companies/{self.company_id}/interviews/{interview_id}/answers/{response_id}",
            json={"skip": True},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        edited = updated.json()["responses"][0]
        self.assertEqual(edited["response_status"], "skipped")
        self.assertEqual(edited["answer"], "")
        self.assertEqual(len(edited["history"]), 2)

    def test_progress_completion_and_validation(self) -> None:
        interview = self.create_interview()
        interview_id = interview["id"]
        invalid = self.client.post(
            f"/companies/{self.company_id}/interviews/{interview_id}/answers",
            json={"answer": "", "skip": False},
        )
        self.assertEqual(invalid.status_code, 422)
        invalid = self.client.post(
            f"/companies/{self.company_id}/interviews/{interview_id}/answers",
            json={"answer": "Secret", "skip": True},
        )
        self.assertEqual(invalid.status_code, 422)

        for _ in range(10):
            response = self.client.post(
                f"/companies/{self.company_id}/interviews/{interview_id}/answers",
                json={"skip": True},
            )
            self.assertEqual(response.status_code, 200, response.text)
        interview = response.json()
        self.assertEqual(interview["status"], "completed")
        self.assertIsNone(interview["current_question"])
        self.assertEqual(interview["progress"]["completed_questions"], 10)
        self.assertEqual(interview["progress"]["skipped_questions"], 10)
        self.assertEqual(interview["progress"]["percent_complete"], 100)

        after_complete = self.client.post(
            f"/companies/{self.company_id}/interviews/{interview_id}/answers",
            json={"answer": "No more questions."},
        )
        self.assertEqual(after_complete.status_code, 409)

    def test_company_scoping_and_confidential_unknown_answer(self) -> None:
        interview = self.create_interview()
        interview_id = interview["id"]
        wrong_company = self.client.get(
            f"/companies/{self.other_company_id}/interviews/{interview_id}"
        )
        self.assertEqual(wrong_company.status_code, 404)

        response = self.client.post(
            f"/companies/{self.company_id}/interviews/{interview_id}/answers",
            json={"answer": "I do not know this yet.", "request_follow_up": True},
        )
        self.assertEqual(response.status_code, 200, response.text)
        unknown_interview = response.json()
        self.assertEqual(unknown_interview["current_question"]["key"], "offerings")
        self.assertEqual(unknown_interview["responses"][0]["response_status"], "unknown")
        self.assertEqual(unknown_interview["progress"]["unknown_questions"], 1)
        self.assertEqual(unknown_interview["progress"]["answered_questions"], 0)

        confidential = self.create_interview()
        response = self.client.post(
            f"/companies/{self.company_id}/interviews/{confidential['id']}/answers",
            json={"answer": "This is confidential; prefer not to share.", "request_follow_up": True},
        )
        self.assertEqual(response.status_code, 200, response.text)
        confidential_interview = response.json()
        self.assertEqual(
            confidential_interview["responses"][0]["response_status"], "confidential"
        )
        self.assertEqual(confidential_interview["progress"]["confidential_questions"], 1)
        self.assertEqual(confidential_interview["current_question"]["key"], "offerings")


if __name__ == "__main__":
    unittest.main()
