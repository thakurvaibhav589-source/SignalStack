"""Tests for persistent collection monitoring runs and source outcomes."""

import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.monitoring import router
from app.collectors.website import CollectionError, PageData, WebsiteResearchResult
from app.db.base import Base
from app.db.migrations.monitoring_history import (
    MIGRATION_VERSION,
    apply_monitoring_history_migration,
)
from app.db.session import get_db
from app.models import (
    Company,
    IntelligenceMonitoringRun,
    IntelligenceMonitoringSourceResult,
    IntelligenceRecord,
    IntelligenceSource,
)
from app.services.intelligence_collection import collect_company_intelligence


class MonitoringHistoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine, expire_on_commit=False)
        self.company = Company(name="Monitoring Company")
        self.other_company = Company(name="Another Company")
        self.session.add_all((self.company, self.other_company))
        self.session.flush()

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()

    def add_source(
        self,
        *,
        company: Company | None = None,
        url: str = "https://source.example/",
        status: str = "approved",
        is_active: bool = True,
    ) -> IntelligenceSource:
        source = IntelligenceSource(
            company_id=(company or self.company).id,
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
    def page(url: str = "https://source.example/page", text_value: str = "Collected evidence.") -> PageData:
        return PageData(
            url=url,
            title="Evidence page",
            text=text_value,
            internal_links=(),
            description=None,
            sections=(),
        )

    @staticmethod
    def result(*pages: PageData, warnings: tuple[str, ...] = ()) -> WebsiteResearchResult:
        return WebsiteResearchResult(pages=tuple(pages), warnings=warnings)

    def test_successful_collection_persists_run_and_per_source_counters(self) -> None:
        source = self.add_source()
        page = self.page()
        with patch(
            "app.services.intelligence_collection.research_website",
            return_value=self.result(page),
        ):
            summary = collect_company_intelligence(self.session, self.company.id)
        self.session.commit()

        run = self.session.get(IntelligenceMonitoringRun, summary.monitoring_run_id)
        record = self.session.scalar(select(IntelligenceRecord))
        result = self.session.scalar(select(IntelligenceMonitoringSourceResult))
        self.assertEqual(run.run_type, "manual")
        self.assertEqual(run.status, "completed")
        self.assertIsNotNone(run.completed_at)
        self.assertEqual(run.sources_checked, 1)
        self.assertEqual(run.pages_collected, 1)
        self.assertEqual(run.new_records_created, 1)
        self.assertEqual(run.duplicates_skipped, 0)
        self.assertEqual(run.failure_count, 0)
        self.assertEqual(record.source_id, source.id)
        self.assertEqual(record.content, page.text)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.pages_checked, 1)
        self.assertEqual(result.new_records_created, 1)
        self.assertEqual(result.details, [])
        self.assertIsNotNone(result.checked_at)

    def test_partial_failure_keeps_successful_source_records_and_all_outcomes(self) -> None:
        success_source = self.add_source(url="https://good.example/")
        failed_source = self.add_source(url="https://blocked.example/")
        successful_page = self.page("https://good.example/story", "Successful source evidence.")
        failure_warning = "https://good.example/restricted: Access denied (HTTP 403)."
        with patch(
            "app.services.intelligence_collection.research_website",
            side_effect=(
                self.result(successful_page, warnings=(failure_warning,)),
                CollectionError("robots.txt denied access"),
            ),
        ):
            summary = collect_company_intelligence(self.session, self.company.id)
        self.session.commit()

        run = self.session.get(IntelligenceMonitoringRun, summary.monitoring_run_id)
        results = self.session.scalars(
            select(IntelligenceMonitoringSourceResult)
            .where(IntelligenceMonitoringSourceResult.monitoring_run_id == run.id)
            .order_by(IntelligenceMonitoringSourceResult.source_id)
        ).all()
        records = self.session.scalars(select(IntelligenceRecord)).all()
        self.assertEqual(run.status, "partial")
        self.assertEqual(run.sources_checked, 2)
        self.assertEqual(run.pages_collected, 1)
        self.assertEqual(run.new_records_created, 1)
        self.assertEqual(run.failure_count, 2)
        self.assertEqual([result.status for result in results], ["partial", "failed"])
        self.assertEqual(results[0].source_id, success_source.id)
        self.assertEqual(results[0].pages_checked, 2)
        self.assertEqual(results[0].new_records_created, 1)
        self.assertIn(failure_warning, results[0].details)
        self.assertEqual(results[1].source_id, failed_source.id)
        self.assertEqual(results[1].pages_checked, 0)
        self.assertIn("robots.txt denied access", results[1].details[0])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].content, successful_page.text)

    def test_all_source_failures_persist_failed_run_without_records(self) -> None:
        self.add_source()
        with patch(
            "app.services.intelligence_collection.research_website",
            side_effect=CollectionError("website unavailable"),
        ):
            summary = collect_company_intelligence(self.session, self.company.id)
        self.session.commit()

        run = self.session.get(IntelligenceMonitoringRun, summary.monitoring_run_id)
        source_result = self.session.scalar(select(IntelligenceMonitoringSourceResult))
        self.assertEqual(run.status, "failed")
        self.assertEqual(run.failure_count, 1)
        self.assertEqual(run.new_records_created, 0)
        self.assertEqual(source_result.status, "failed")
        self.assertEqual(self.session.scalars(select(IntelligenceRecord)).all(), [])

    def test_unapproved_and_inactive_sources_have_no_monitoring_result(self) -> None:
        self.add_source(status="pending_review", url="https://pending.example/")
        self.add_source(is_active=False, url="https://inactive.example/")
        with patch("app.services.intelligence_collection.research_website") as collector:
            summary = collect_company_intelligence(self.session, self.company.id)
        collector.assert_not_called()
        self.assertEqual(summary.run_status, "completed")
        self.assertEqual(summary.sources_checked, 0)
        self.assertEqual(summary.failure_count, 0)
        run = self.session.get(IntelligenceMonitoringRun, summary.monitoring_run_id)
        self.assertEqual(run.source_results, [])


class MonitoringHistoryApiTests(unittest.TestCase):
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
            first, second = Company(name="First company"), Company(name="Second company")
            session.add_all((first, second))
            session.flush()
            source = IntelligenceSource(
                company_id=first.id,
                name="Monitoring source",
                url="https://monitor.example",
                category="market",
                status="approved",
                is_active=True,
            )
            session.add(source)
            session.flush()
            run = IntelligenceMonitoringRun(
                company_id=first.id,
                run_type="manual",
                started_at=datetime.now(timezone.utc),
                completed_at=datetime.now(timezone.utc),
                status="completed",
                sources_checked=1,
                pages_collected=1,
                new_records_created=0,
                duplicates_skipped=1,
                failure_count=0,
            )
            session.add(run)
            session.flush()
            session.add(IntelligenceMonitoringSourceResult(
                monitoring_run_id=run.id,
                source_id=source.id,
                status="completed",
                pages_checked=1,
                new_records_created=0,
                details=["Already-seen identical snapshot."],
                checked_at=run.started_at,
            ))
            session.commit()
            self.company_id, self.other_company_id, self.run_id = first.id, second.id, run.id
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self.engine.dispose()

    def test_history_list_and_details_return_source_results(self) -> None:
        history = self.client.get(f"/companies/{self.company_id}/monitoring/runs")
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(history.json()[0]["id"], self.run_id)
        self.assertEqual(history.json()[0]["duplicates_skipped"], 1)

        detail = self.client.get(
            f"/companies/{self.company_id}/monitoring/runs/{self.run_id}"
        )
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()["source_results"][0]["source_name"], "Monitoring source")
        self.assertEqual(detail.json()["source_results"][0]["details"], ["Already-seen identical snapshot."])

    def test_history_is_company_scoped(self) -> None:
        wrong_company = self.client.get(
            f"/companies/{self.other_company_id}/monitoring/runs/{self.run_id}"
        )
        unknown_company = self.client.get("/companies/99999/monitoring/runs")
        self.assertEqual(wrong_company.status_code, 404)
        self.assertEqual(unknown_company.status_code, 404)


class MonitoringHistoryMigrationTests(unittest.TestCase):
    def test_migration_adds_tables_idempotently_and_preserves_existing_rows(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        try:
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE companies (id INTEGER PRIMARY KEY)"))
                connection.execute(text("CREATE TABLE intelligence_sources (id INTEGER PRIMARY KEY)"))
                connection.execute(text("CREATE TABLE intelligence_records (id INTEGER PRIMARY KEY, content TEXT)"))
                connection.execute(text("INSERT INTO intelligence_records VALUES (1, 'keep this evidence')"))

            apply_monitoring_history_migration(engine)
            apply_monitoring_history_migration(engine)
            with engine.connect() as connection:
                tables = set(inspect(connection).get_table_names())
                evidence = connection.execute(text("SELECT content FROM intelligence_records WHERE id=1")).scalar_one()
                migration_count = connection.execute(
                    text("SELECT COUNT(*) FROM app_schema_migrations WHERE version=:version"),
                    {"version": MIGRATION_VERSION},
                ).scalar_one()

            self.assertTrue({"intelligence_monitoring_runs", "intelligence_monitoring_source_results"} <= tables)
            self.assertEqual(evidence, "keep this evidence")
            self.assertEqual(migration_count, 1)
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
