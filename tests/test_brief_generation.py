"""Tests for evidence-linked brief generation, persistence, and retrieval."""

import unittest
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.briefs import router
from app.db.base import Base
from app.db.migrations.monday_briefs import (
    MIGRATION_VERSION,
    apply_monday_briefs_migration,
)
from app.db.session import get_db
from app.models import Company, IntelligenceRecord, IntelligenceSource
from app.services.brief_generation import (
    brief_record_ids,
    generate_company_brief,
    get_company_brief,
    list_company_briefs,
)


START = datetime(2026, 1, 1, tzinfo=timezone.utc)
END = datetime(2026, 1, 8, tzinfo=timezone.utc)


class BriefGenerationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine)
        self.company = Company(name="Brief Company", website="https://company.example")
        self.session.add(self.company)
        self.session.flush()
        self.sources: dict[str, IntelligenceSource] = {}
        for category in ("customers", "competitors", "market", "internal"):
            source = IntelligenceSource(
                company_id=self.company.id,
                name=f"{category.title()} source",
                url=f"https://{category}.example/",
                category=category,
                credibility=65,
                status="approved",
                is_active=True,
            )
            self.session.add(source)
            self.sources[category] = source
        self.session.flush()

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()

    def add_record(
        self,
        category: str,
        *,
        title: str = "Evidence item",
        content: str = "Direct collected evidence excerpt.",
        classification: str = "unknown",
        information_type: str = "unknown",
        evidence_strength: str = "unknown",
        relevance: int | None = None,
        verification: str = "unverified",
        discovered: datetime = datetime(2026, 1, 3, tzinfo=timezone.utc),
    ) -> IntelligenceRecord:
        record = IntelligenceRecord(
            company_id=self.company.id,
            source_id=self.sources[category].id,
            title=title,
            content=content,
            discovered_at=discovered,
            category=category,
            verification_status=verification,
            evidence_url=f"https://{category}.example/{title.lower().replace(' ', '-')}",
            intelligence_classification=classification,
            information_type=information_type,
            evidence_strength=evidence_strength,
            strategic_relevance_score=relevance,
            business_impact_level="medium" if classification in {"opportunity", "threat"} else "unknown",
            urgency_level="unknown",
        )
        self.session.add(record)
        self.session.flush()
        return record

    def generate(self, *, generated_at: datetime = datetime(2026, 1, 9, tzinfo=timezone.utc)):
        return generate_company_brief(
            self.session,
            self.company.id,
            reporting_period_start=START,
            reporting_period_end=END,
            generated_at=generated_at,
        )

    def test_empty_data_states_insufficiency_without_inventing_content(self) -> None:
        brief = self.generate()
        self.assertEqual(brief.content["data_status"], "insufficient")
        self.assertIn("No intelligence records", brief.content["executive_summary"])
        self.assertEqual(brief.content["opportunities"], [])
        self.assertEqual(brief.content["threats_and_risks"], [])
        self.assertEqual(brief.content["recommended_actions"], [])
        self.assertEqual(brief.content["source_appendix"], [])
        self.assertEqual(brief_record_ids(brief), [])

    def test_baseline_only_data_never_becomes_development_claims(self) -> None:
        self.add_record(
            "internal",
            title="Study in Australia",
            content="Static study destination and service guidance.",
            classification="opportunity",  # stale or inconsistent stored label
            information_type="baseline",
            evidence_strength="strong",
            relevance=60,
        )
        brief = self.generate()
        content = brief.content
        self.assertEqual(content["internal_intelligence"][0]["classification"], "neutral")
        self.assertEqual(content["opportunities"], [])
        self.assertEqual(content["threats_and_risks"], [])
        self.assertEqual(content["recommended_actions"], [])
        self.assertEqual(content["data_status"], "insufficient")
        self.assertIn("baseline", content["data_note"].casefold())

    def test_mixed_categories_keep_source_category_separate_from_classification(self) -> None:
        opportunity = self.add_record(
            "customers",
            title="Customer report",
            content="Evidence from a customer report supports a concrete opportunity.",
            classification="opportunity",
            information_type="development",
            evidence_strength="moderate",
            relevance=55,
        )
        threat = self.add_record(
            "competitors",
            title="Competitor report",
            content="Evidence from a competitor report supports a threat.",
            classification="threat",
            information_type="development",
            evidence_strength="strong",
            relevance=50,
            verification="verified",
        )
        self.add_record(
            "market",
            title="Market baseline",
            information_type="baseline",
            classification="neutral",
            evidence_strength="weak",
            relevance=35,
        )
        self.add_record("internal", title="Internal unknown")

        brief = self.generate()
        content = brief.content
        self.assertEqual(len(content["customer_intelligence"]), 1)
        self.assertEqual(len(content["competitor_intelligence"]), 1)
        self.assertEqual(len(content["market_intelligence"]), 1)
        self.assertEqual(len(content["internal_intelligence"]), 1)
        self.assertEqual(content["customer_intelligence"][0]["category"], "customers")
        self.assertEqual(content["customer_intelligence"][0]["classification"], "opportunity")
        self.assertEqual([item["record_id"] for item in content["opportunities"]], [opportunity.id])
        self.assertEqual([item["record_id"] for item in content["threats_and_risks"]], [threat.id])
        self.assertEqual(content["customer_intelligence"][0]["verification_label"], "Unverified")
        self.assertIn("unverified", content["executive_summary"].casefold())

    def test_baseline_unknown_and_weak_classifications_are_excluded_from_claims(self) -> None:
        stale_baseline = self.add_record(
            "market", classification="threat", information_type="baseline",
            evidence_strength="strong", relevance=50,
        )
        unknown = self.add_record(
            "market", classification="opportunity", information_type="unknown",
            evidence_strength="strong", relevance=50,
        )
        weak = self.add_record(
            "market", classification="opportunity", information_type="development",
            evidence_strength="weak", relevance=50,
        )
        brief = self.generate()
        items = brief.content["market_intelligence"]
        by_id = {item["record_id"]: item for item in items}
        self.assertEqual(by_id[stale_baseline.id]["classification"], "neutral")
        self.assertEqual(by_id[unknown.id]["classification"], "unknown")
        self.assertEqual(by_id[weak.id]["classification"], "unknown")
        self.assertEqual(brief.content["opportunities"], [])
        self.assertEqual(brief.content["threats_and_risks"], [])

    def test_evidence_references_and_actions_are_record_traceable(self) -> None:
        record = self.add_record(
            "market",
            title="Policy development",
            content="An evidence-backed development requiring follow-up.",
            classification="threat",
            information_type="development",
            evidence_strength="moderate",
            relevance=55,
            verification="unverified",
        )
        brief = self.generate()
        threat = brief.content["threats_and_risks"][0]
        action = brief.content["recommended_actions"][0]
        appendix = brief.content["source_appendix"][0]
        for item in (threat, appendix):
            self.assertEqual(item["record_id"], record.id)
            self.assertEqual(item["source_id"], record.source_id)
            self.assertEqual(item["evidence_url"], record.evidence_url)
            self.assertEqual(item["verification_status"], "unverified")
            self.assertEqual(item["verification_label"], "Unverified")
        self.assertEqual(action["record_id"], record.id)
        self.assertEqual(action["source_id"], record.source_id)
        self.assertEqual(action["evidence_url"], record.evidence_url)
        self.assertIn("verify", action["action"].casefold())

    def test_brief_generation_history_and_retrieval_are_persistent(self) -> None:
        record = self.add_record("internal", title="History item", information_type="baseline")
        first = self.generate(generated_at=datetime(2026, 1, 9, tzinfo=timezone.utc))
        self.session.commit()
        second = self.generate(generated_at=datetime(2026, 1, 10, tzinfo=timezone.utc))
        self.session.commit()

        history = list_company_briefs(self.session, self.company.id)
        retrieved = get_company_brief(self.session, self.company.id, first.id)
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0].id, second.id)
        self.assertIsNotNone(retrieved)
        self.assertEqual(brief_record_ids(retrieved), [record.id])
        self.assertEqual(retrieved.content["internal_intelligence"][0]["record_id"], record.id)

    def test_records_outside_reporting_period_are_excluded(self) -> None:
        self.add_record(
            "internal",
            title="Outside period",
            information_type="baseline",
            discovered=datetime(2025, 12, 31, tzinfo=timezone.utc),
        )
        brief = self.generate()
        self.assertEqual(brief.content["data_status"], "insufficient")
        self.assertEqual(brief_record_ids(brief), [])


class BriefApiTests(unittest.TestCase):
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
            company = Company(name="API Brief Company")
            session.add(company)
            session.flush()
            source = IntelligenceSource(
                company_id=company.id,
                name="API market source",
                url="https://market.example",
                category="market",
                status="approved",
                is_active=True,
            )
            session.add(source)
            session.flush()
            session.add(IntelligenceRecord(
                company_id=company.id,
                source_id=source.id,
                title="Market report",
                content="Evidence excerpt from a market report.",
                discovered_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
                category="market",
                verification_status="unverified",
                evidence_url="https://market.example/report",
                intelligence_classification="unknown",
                information_type="unknown",
                evidence_strength="unknown",
                strategic_relevance_score=None,
                business_impact_level="unknown",
                urgency_level="unknown",
            ))
            session.commit()
            self.company_id = company.id
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self.engine.dispose()

    def test_generate_list_and_get_brief_endpoints(self) -> None:
        generated = self.client.post(
            f"/companies/{self.company_id}/briefs/generate",
            json={
                "reporting_period_start": START.isoformat(),
                "reporting_period_end": END.isoformat(),
            },
        )
        self.assertEqual(generated.status_code, 201, generated.text)
        brief = generated.json()
        self.assertEqual(brief["content"]["data_status"], "insufficient")
        self.assertEqual(len(brief["record_ids"]), 1)
        self.assertEqual(
            brief["content"]["market_intelligence"][0]["evidence_url"],
            "https://market.example/report",
        )

        history = self.client.get(f"/companies/{self.company_id}/briefs")
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.json()[0]["id"], brief["id"])
        retrieved = self.client.get(f"/companies/{self.company_id}/briefs/{brief['id']}")
        self.assertEqual(retrieved.status_code, 200)
        self.assertEqual(retrieved.json()["record_ids"], brief["record_ids"])


class BriefMigrationTests(unittest.TestCase):
    def test_brief_migration_is_additive_and_idempotent(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        try:
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE companies (id INTEGER PRIMARY KEY)"))
                connection.execute(text("CREATE TABLE intelligence_records (id INTEGER PRIMARY KEY)"))
                connection.execute(text(
                    "ALTER TABLE intelligence_records ADD COLUMN title VARCHAR(512)"
                ))
                connection.execute(text("ALTER TABLE intelligence_records ADD COLUMN content TEXT"))
                connection.execute(text("ALTER TABLE intelligence_records ADD COLUMN verification_status VARCHAR(64)"))
                connection.execute(text("ALTER TABLE intelligence_records ADD COLUMN evidence_url VARCHAR(2048)"))
                connection.execute(text(
                    "INSERT INTO intelligence_records "
                    "(id, title, content, verification_status, evidence_url) "
                    "VALUES (1, 'Existing evidence', 'Do not rewrite', 'unverified', 'https://evidence.example')"
                ))

            apply_monday_briefs_migration(engine)
            apply_monday_briefs_migration(engine)
            with engine.connect() as connection:
                tables = set(inspect(connection).get_table_names())
                row = connection.execute(text(
                    "SELECT title, content, verification_status, evidence_url FROM intelligence_records"
                )).mappings().one()
                migrations = connection.execute(text(
                    "SELECT COUNT(*) FROM app_schema_migrations WHERE version = :version"
                ), {"version": MIGRATION_VERSION}).scalar_one()
            self.assertIn("executive_briefs", tables)
            self.assertIn("executive_brief_record_references", tables)
            self.assertEqual(migrations, 1)
            self.assertEqual(dict(row), {
                "title": "Existing evidence",
                "content": "Do not rewrite",
                "verification_status": "unverified",
                "evidence_url": "https://evidence.example",
            })
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
