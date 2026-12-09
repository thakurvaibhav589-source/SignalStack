"""Tests for scheduled weekly collection (all collection HTTP calls are mocked)."""

import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine

from app.api.scheduler import router as scheduler_router
from app.collectors.website import PageData, WebsiteHealthProbe, WebsiteResearchResult
from app.db.base import Base
from app.models import (
    Company,
    ExecutiveBrief,
    IntelligenceMonitoringRun,
    IntelligenceMonitoringSourceResult,
    IntelligenceRecord,
    IntelligenceSource,
    SourceHealthAudit,
    SourcePortfolioAudit,
)
from app.scheduler import weekly_monitoring as weekly
from app.services.intelligence_collection import collect_company_intelligence as collect_company
from app.services.source_health_audit import audit_company_sources as audit_company_health


class WeeklyMonitoringJobTests(unittest.TestCase):
    def setUp(self) -> None:
        weekly.stop_weekly_monitoring_scheduler()
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.session = self.factory()
        self.first = Company(name="First company")
        self.second = Company(name="Second company")
        self.session.add_all((self.first, self.second))
        self.session.flush()
        self.first_source = self._source(self.first, "https://first.example/")
        self.second_source = self._source(self.second, "https://second.example/")
        self.session.commit()
        self.session.close()
        self.session_patch = patch.object(weekly, "SessionLocal", self.factory)
        self.session_patch.start()

    def tearDown(self) -> None:
        weekly.stop_weekly_monitoring_scheduler()
        self.session_patch.stop()
        self.engine.dispose()

    def _source(self, company: Company, url: str) -> IntelligenceSource:
        source = IntelligenceSource(
            company_id=company.id,
            name=f"Source for {company.name}",
            url=url,
            category="market",
            status="approved",
            is_active=True,
        )
        self.session.add(source)
        self.session.flush()
        return source

    @staticmethod
    def _website_result(url: str, content: str) -> WebsiteResearchResult:
        return WebsiteResearchResult(
            pages=(PageData(
                url=url + "news",
                title="Evidence update",
                text=content,
                internal_links=(),
                description=None,
                sections=(),
            ),),
            warnings=(),
        )

    def test_weekly_execution_isolates_companies_and_persists_run_type(self) -> None:
        real_collect = collect_company

        def collect_or_fail(session: Session, company_id: int, *, run_type: str):
            if company_id == self.first.id:
                raise RuntimeError("isolated company failure")
            return real_collect(session, company_id, run_type=run_type)

        with (
            patch.object(weekly, "collect_company_intelligence", side_effect=collect_or_fail),
            patch(
                "app.services.intelligence_collection.research_website",
                return_value=self._website_result("https://second.example/", "Preserved evidence."),
            ),
        ):
            summary = weekly.run_weekly_monitoring()

        self.assertEqual(
            summary,
            {
                "companies_checked": 2,
                "completed": 1,
                "partial": 0,
                "failed": 1,
                "analysis_completed": 1,
                "briefs_generated": 1,
                "post_collection_failures": 0,
            },
        )
        with self.factory() as session:
            runs = session.scalars(
                select(IntelligenceMonitoringRun).order_by(IntelligenceMonitoringRun.company_id)
            ).all()
            records = session.scalars(select(IntelligenceRecord)).all()
            results = session.scalars(select(IntelligenceMonitoringSourceResult)).all()
            self.assertEqual([run.run_type for run in runs], ["weekly", "weekly"])
            self.assertEqual([run.status for run in runs], ["failed", "completed"])
            self.assertEqual(runs[0].failure_count, 1)
            self.assertEqual(runs[1].new_records_created, 1)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].company_id, self.second.id)
            self.assertEqual(records[0].source_id, self.second_source.id)
            self.assertEqual(records[0].content, "Preserved evidence.")
            self.assertEqual(len(results), 2)
            self.assertTrue(all(result.status in {"failed", "completed"} for result in results))
            self.assertEqual(
                session.scalar(select(ExecutiveBrief.company_id)), self.second.id
            )

    def test_weekly_post_collection_failure_keeps_collection_and_continues(self) -> None:
        with (
            patch(
                "app.services.intelligence_collection.research_website",
                return_value=self._website_result("https://first.example/", "First evidence."),
            ),
            patch(
                "app.scheduler.weekly_monitoring.generate_company_brief",
                side_effect=[RuntimeError("brief failed"), SimpleNamespace(id=99)],
            ),
        ):
            summary = weekly.run_weekly_monitoring()

        self.assertEqual(summary["companies_checked"], 2)
        self.assertEqual(summary["post_collection_failures"], 1)
        self.assertEqual(summary["briefs_generated"], 1)
        with self.factory() as session:
            self.assertEqual(
                session.scalars(
                    select(IntelligenceRecord.company_id).order_by(IntelligenceRecord.company_id)
                ).all(),
                [self.first.id, self.second.id],
            )
            self.assertEqual(
                session.scalar(select(IntelligenceMonitoringRun.status).where(
                    IntelligenceMonitoringRun.company_id == self.first.id
                )),
                "completed",
            )

    def test_scheduler_registers_once_reports_next_run_and_shuts_down(self) -> None:
        first = weekly.start_weekly_monitoring_scheduler()
        second = weekly.start_weekly_monitoring_scheduler()
        self.assertIs(first, second)
        self.assertEqual(len(first.get_jobs()), 2)
        self.assertEqual(first.get_job(weekly.JOB_ID).name, "Weekly intelligence monitoring")
        monthly_job = first.get_job(weekly.MONTHLY_JOB_ID)
        self.assertEqual(monthly_job.name, "Monthly source health audit")
        self.assertIsNotNone(monthly_job.next_run_time)
        status = weekly.get_weekly_scheduler_status()
        self.assertTrue(status["running"])
        self.assertIsNotNone(status["next_run_time"])
        self.assertEqual(status["schedule"]["day"], "mon")
        monthly_status = status["monthly_source_health_audit"]
        self.assertTrue(monthly_status["running"])
        self.assertEqual(
            monthly_status["schedule"],
            {"day": 1, "hour": 6, "minute": 30, "timezone": "UTC"},
        )
        weekly.stop_weekly_monitoring_scheduler()
        weekly.stop_weekly_monitoring_scheduler()
        self.assertFalse(weekly.get_weekly_scheduler_status()["running"])

    def test_monthly_audit_runs_per_company_and_isolates_company_failure(self) -> None:
        real_audit = audit_company_health

        def audit_or_fail(session: Session, company_id: int):
            if company_id == self.first.id:
                raise RuntimeError("isolated audit failure")
            return real_audit(session, company_id)

        with (
            patch.object(weekly, "audit_company_sources", side_effect=audit_or_fail),
            patch(
                "app.services.source_health_audit.probe_website_health",
                return_value=WebsiteHealthProbe("available", 200, "allowed"),
            ),
        ):
            summary = weekly.run_monthly_source_health_audit()

        self.assertEqual(
            summary,
            {
                "companies_checked": 2,
                "sources_checked": 1,
                "available": 1,
                "failed": 0,
                "company_failures": 1,
                "portfolio_reports_created": 1,
                "portfolio_failures": 1,
            },
        )
        with self.factory() as session:
            audits = session.scalars(select(SourceHealthAudit)).all()
            self.assertEqual(len(audits), 1)
            self.assertEqual(audits[0].company_id, self.second.id)
            self.assertEqual(audits[0].source_id, self.second_source.id)
            portfolio = session.scalars(select(SourcePortfolioAudit)).all()
            self.assertEqual(len(portfolio), 2)
            self.assertEqual(
                {item.status for item in portfolio}, {"completed", "failed"}
            )


class SchedulerStatusApiTests(unittest.TestCase):
    def test_status_endpoint_exposes_schedule_and_next_run(self) -> None:
        app = FastAPI()
        app.include_router(scheduler_router)
        next_run = datetime(2030, 1, 7, 6, tzinfo=timezone.utc)
        with patch(
            "app.api.scheduler.get_weekly_scheduler_status",
            return_value={
                "running": True,
                "job_id": "weekly-intelligence-monitoring",
                "next_run_time": next_run,
                "schedule": {"day": "mon", "hour": 6, "minute": 0, "timezone": "UTC"},
                "monthly_source_health_audit": {
                    "running": True,
                    "job_id": "monthly-source-health-audit",
                    "next_run_time": next_run,
                    "schedule": {
                        "day": 1,
                        "hour": 6,
                        "minute": 30,
                        "timezone": "UTC",
                    },
                },
            },
        ):
            with TestClient(app) as client:
                response = client.get("/monitoring/scheduler/status")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["running"])
        self.assertEqual(body["schedule"]["day"], "mon")
        self.assertEqual(body["schedule"]["hour"], 6)
        self.assertIsNotNone(body["next_run_time"])
        monthly = body["monthly_source_health_audit"]
        self.assertTrue(monthly["running"])
        self.assertEqual(monthly["job_id"], "monthly-source-health-audit")
        self.assertEqual(monthly["schedule"]["day"], 1)
        self.assertEqual(monthly["schedule"]["minute"], 30)
        self.assertIsNotNone(monthly["next_run_time"])


if __name__ == "__main__":
    unittest.main()
