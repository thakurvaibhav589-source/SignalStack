"""Tests for conservative intelligence analysis and additive migration safety."""

import unittest
from datetime import datetime, timezone

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.migrations.intelligence_analysis import (
    ADDED_COLUMNS,
    MIGRATION_VERSION,
    apply_intelligence_analysis_migration,
)
from app.models import Company, CompanyProfileFact, IntelligenceRecord, IntelligenceSource
from app.services.intelligence_analysis import (
    _verified_context_phrases,
    analyze_company_intelligence,
    analyze_record,
)


class IntelligenceAnalysisTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine)
        self.company = Company(name="MeetUniversity", website="https://company.example")
        self.session.add(self.company)
        self.session.flush()
        self.source = IntelligenceSource(
            company_id=self.company.id,
            name="Education market source",
            url="https://news.example/",
            category="market",
            credibility=5,
            status="approved",
            is_active=True,
        )
        self.session.add(self.source)
        self.session.flush()
        self.profile_facts = [
            CompanyProfileFact(
                company_id=self.company.id,
                field_name="products_and_services",
                status="verified",
                value=(
                    "Immigration guidance; Visa application assistance; University search, "
                    "application, and admission guidance; Ivy League profile building"
                ),
            ),
            CompanyProfileFact(
                company_id=self.company.id,
                field_name="industry",
                status="verified",
                value="International education services / study-abroad guidance",
            ),
            CompanyProfileFact(
                company_id=self.company.id,
                field_name="target_customer_segments",
                status="verified",
                value="Students pursuing study abroad; Students from Grade 8 onward",
            ),
        ]
        self.session.add_all(self.profile_facts)
        self.session.flush()
        self.verified_context = _verified_context_phrases(self.profile_facts)

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()

    def add_record(
        self,
        title: str,
        content: str,
        *,
        url: str = "https://news.example/news/story",
        published_at: datetime | None = None,
        verification_status: str = "unverified",
    ) -> IntelligenceRecord:
        record = IntelligenceRecord(
            company_id=self.company.id,
            source_id=self.source.id,
            title=title,
            content=content,
            published_at=published_at,
            category="market",
            verification_status=verification_status,
            evidence_url=url,
        )
        self.session.add(record)
        self.session.flush()
        return record

    def test_opportunity_classification_has_content_based_explanation(self) -> None:
        record = self.add_record(
            "Education consultancy announces partnership",
            "MeetUniversity announced a partnership with an international university to expand "
            "education guidance for students seeking overseas admission. The partnership begins "
            "this academic year and includes new student advising sessions.",
            published_at=datetime(2026, 1, 10, tzinfo=timezone.utc),
        )
        analysis = analyze_record(record, company_name=self.company.name)
        self.assertEqual(analysis.intelligence_classification, "opportunity")
        self.assertEqual(analysis.information_type, "development")
        self.assertIn("partnership", analysis.analysis_explanation.casefold())
        self.assertIn("evidence", analysis.analysis_explanation.casefold())

    def test_threat_classification_and_impact_are_supported_by_text(self) -> None:
        record = self.add_record(
            "Regulator fines education consultancy",
            "The regulator fined MeetUniversity after an investigation into its "
            "student visa advice. The penalty requires the firm to stop providing the affected service.",
        )
        analysis = analyze_record(record, company_name=self.company.name)
        self.assertEqual(analysis.intelligence_classification, "threat")
        self.assertEqual(analysis.business_impact_level, "high")
        self.assertIn("fined", analysis.analysis_explanation.casefold())

    def test_neutral_development_does_not_become_opportunity_or_threat(self) -> None:
        record = self.add_record(
            "Education group appoints a new director",
            "MeetUniversity appointed a new director to lead its international admissions "
            "team. The announcement gives the appointment date and the director's prior role.",
        )
        analysis = analyze_record(record, company_name=self.company.name)
        self.assertEqual(analysis.intelligence_classification, "neutral")
        self.assertEqual(analysis.information_type, "development")
        self.assertEqual(analysis.business_impact_level, "low")

    def test_insufficient_evidence_stays_unknown(self) -> None:
        record = self.add_record(
            "General article",
            "A short page describes a topic without a clear event, company connection, or sector detail.",
        )
        analysis = analyze_record(record)
        self.assertEqual(analysis.intelligence_classification, "unknown")
        self.assertIsNone(analysis.strategic_relevance_score)
        self.assertEqual(analysis.business_impact_level, "unknown")
        self.assertEqual(analysis.urgency_level, "unknown")
        self.assertIn("unknown", analysis.analysis_explanation.casefold())

    def test_unrelated_event_is_not_assigned_to_the_company(self) -> None:
        record = self.add_record(
            "Restaurant chain launches a new menu",
            "A restaurant chain launched a new menu for its customers this week. The company "
            "said the menu will be available in its locations.",
        )
        analysis = analyze_record(record, company_name=self.company.name)
        self.assertEqual(analysis.intelligence_classification, "unknown")
        self.assertEqual(analysis.information_type, "development")
        self.assertIn("does not connect", analysis.analysis_explanation)

    def test_static_profile_or_service_page_is_baseline_not_opportunity(self) -> None:
        record = self.add_record(
            "Our Services",
            "MeetUniversity offers student admission guidance, visa support, and study abroad "
            "services. The page says it launches personalized planning for students and lists "
            "its education services and international university options. Applicants must meet "
            "a deadline by March 1.",
            url="https://company.example/services/",
        )
        analysis = analyze_record(record, company_name=self.company.name)
        self.assertEqual(analysis.information_type, "baseline")
        self.assertEqual(analysis.intelligence_classification, "neutral")
        self.assertLessEqual(analysis.strategic_relevance_score or 0, 45)
        self.assertNotEqual(analysis.intelligence_classification, "opportunity")
        self.assertNotEqual(analysis.intelligence_classification, "threat")
        self.assertEqual(analysis.urgency_level, "unknown")
        self.assertIn("baseline", analysis.analysis_explanation.casefold())

    def test_score_is_bounded_and_never_uses_source_credibility(self) -> None:
        record = self.add_record(
            "MeetUniversity launches international education programs",
            ("MeetUniversity launched new international education programs for students at "
             "universities and colleges. The student admission program includes visa and study "
             "abroad guidance for students. " * 8),
            published_at=datetime(2026, 3, 2, tzinfo=timezone.utc),
        )
        first_analysis = analyze_record(
            record,
            company_name=self.company.name,
            verified_context=self.verified_context,
        )
        self.source.credibility = 100
        second_analysis = analyze_record(
            record,
            company_name=self.company.name,
            verified_context=self.verified_context,
        )
        self.assertGreaterEqual(first_analysis.strategic_relevance_score, 0)
        self.assertLessEqual(first_analysis.strategic_relevance_score, 100)
        self.assertEqual(
            first_analysis.strategic_relevance_score,
            second_analysis.strategic_relevance_score,
        )

    def test_immigration_service_generic_deadline_language_is_not_urgent(self) -> None:
        record = self.add_record(
            "Immigration | Meet University",
            "Our comprehensive immigration guidance services help with visa applications. "
            "Immigration policies are constantly evolving and we keep you informed so you "
            "never miss a crucial update or deadline.",
            url="https://company.example/immigration",
        )
        analysis = analyze_record(
            record,
            company_name=self.company.name,
            verified_context=self.verified_context,
        )
        self.assertEqual(analysis.information_type, "baseline")
        self.assertEqual(analysis.urgency_level, "unknown")

    def test_explicit_time_bound_action_can_be_urgent(self) -> None:
        record = self.add_record(
            "Education regulator publishes a new report",
            "The education regulator published its report. Universities must submit the "
            "required response by March 20, 2027.",
        )
        analysis = analyze_record(
            record,
            company_name=self.company.name,
            verified_context=self.verified_context,
        )
        self.assertEqual(analysis.information_type, "development")
        self.assertEqual(analysis.urgency_level, "high")

    def test_ivy_profile_building_service_page_is_baseline(self) -> None:
        record = self.add_record(
            "Ivy Profile Building | Meet University",
            "At Meet University, we help students craft extraordinary profiles that stand out "
            "to Ivy League and other top global universities. We guide students from Grade 8 onward.",
            url="https://company.example/ivy",
        )
        analysis = analyze_record(
            record,
            company_name=self.company.name,
            verified_context=self.verified_context,
        )
        self.assertEqual(analysis.information_type, "baseline")
        self.assertEqual(analysis.intelligence_classification, "neutral")

    def test_country_guidance_pages_are_baseline(self) -> None:
        examples = (
            (
                "Study In Australia | Meet University",
                "Australia is a top destination for international students, offering world-class "
                "education and universities. Students receive visa guidance and study options.",
                "https://company.example/study_in_australia",
            ),
            (
                "Study In Canada | Meet University",
                "A Guaranteed Investment Certificate (GIC) is required as proof of funds for "
                "international students. This page provides study-abroad and visa guidance.",
                "https://company.example/study_in_canada",
            ),
            (
                "Study In Germany | Meet University",
                "Germany is a top destination for international students. This guide describes "
                "education, visa steps, and study options in Germany.",
                "https://company.example/study_in_germany",
            ),
        )
        for title, content, url in examples:
            with self.subTest(title=title):
                record = self.add_record(title, content, url=url)
                analysis = analyze_record(
                    record,
                    company_name=self.company.name,
                    verified_context=self.verified_context,
                )
                self.assertEqual(analysis.information_type, "baseline")
                self.assertEqual(analysis.intelligence_classification, "neutral")

    def test_relevance_requires_specific_verified_business_context_not_length_or_keywords(self) -> None:
        contact = self.add_record(
            "Contact Us | Meet University",
            "Meet University B-4, Sector 63, Noida. Call us today. We are passionate about "
            "student success and provide world-class education opportunities. " * 15,
            url="https://company.example/contact",
        )
        analysis = analyze_record(
            contact,
            company_name=self.company.name,
            verified_context=self.verified_context,
        )
        self.assertIsNone(analysis.strategic_relevance_score)

        relevant = self.add_record(
            "Immigration assistance",
            "MeetUniversity provides immigration guidance and visa application assistance to "
            "students seeking overseas education.",
        )
        relevant_analysis = analyze_record(
            relevant,
            company_name=self.company.name,
            verified_context=self.verified_context,
        )
        self.assertEqual(relevant_analysis.strategic_relevance_score, 55)
        self.assertIn("products and services", relevant_analysis.analysis_explanation)

    def test_reanalysis_preserves_original_evidence_category_and_verification(self) -> None:
        record = self.add_record(
            "Education partnership announced",
            "MeetUniversity announced a partnership with an international education provider "
            "for students seeking university admission.",
            verification_status="unverified",
        )
        original = (
            record.title,
            record.content,
            record.evidence_url,
            record.published_at,
            record.discovered_at,
            record.category,
            record.verification_status,
        )
        first = analyze_company_intelligence(self.session, self.company.id)
        explanation = first.records[0].analysis_explanation
        second = analyze_company_intelligence(self.session, self.company.id)
        refreshed = second.records[0]
        self.assertEqual(second.records_analyzed, 1)
        self.assertEqual(refreshed.analysis_explanation, explanation)
        self.assertEqual(
            (
                refreshed.title,
                refreshed.content,
                refreshed.evidence_url,
                refreshed.published_at,
                refreshed.discovered_at,
                refreshed.category,
                refreshed.verification_status,
            ),
            original,
        )
        self.assertIsNotNone(refreshed.analysis_updated_at)


class IntelligenceAnalysisMigrationTests(unittest.TestCase):
    def test_migration_is_additive_idempotent_and_preserves_existing_record(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        try:
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE companies (id INTEGER PRIMARY KEY)"))
                connection.execute(text("CREATE TABLE intelligence_sources (id INTEGER PRIMARY KEY)"))
                connection.execute(text(
                    "CREATE TABLE intelligence_records ("
                    "id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL, source_id INTEGER NOT NULL, "
                    "title VARCHAR(512) NOT NULL, content TEXT NOT NULL, published_at DATETIME, "
                    "discovered_at DATETIME NOT NULL, category VARCHAR(64) NOT NULL, "
                    "relevance_score FLOAT, impact_level VARCHAR(64), "
                    "verification_status VARCHAR(64) NOT NULL, evidence_url VARCHAR(2048) NOT NULL)"
                ))
                connection.execute(text(
                    "INSERT INTO intelligence_records VALUES "
                    "(1, 7, 9, 'Original title', 'Original evidence body', NULL, "
                    "'2026-01-01T00:00:00', 'market', NULL, NULL, 'unverified', "
                    "'https://evidence.example/item')"
                ))

            apply_intelligence_analysis_migration(engine)
            apply_intelligence_analysis_migration(engine)
            with engine.connect() as connection:
                row = connection.execute(
                    text("SELECT * FROM intelligence_records WHERE id = 1")
                ).mappings().one()
                columns = {column["name"] for column in inspect(connection).get_columns("intelligence_records")}
                migration_count = connection.execute(
                    text("SELECT COUNT(*) FROM app_schema_migrations WHERE version = :version"),
                    {"version": MIGRATION_VERSION},
                ).scalar_one()

            self.assertEqual(set(ADDED_COLUMNS).issubset(columns), True)
            self.assertEqual(migration_count, 1)
            self.assertEqual(row["title"], "Original title")
            self.assertEqual(row["content"], "Original evidence body")
            self.assertEqual(row["evidence_url"], "https://evidence.example/item")
            self.assertEqual(row["verification_status"], "unverified")
            self.assertEqual(row["category"], "market")
            self.assertEqual(row["intelligence_classification"], "unknown")
            self.assertEqual(row["information_type"], "unknown")
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
