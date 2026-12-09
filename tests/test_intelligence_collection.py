"""Tests for evidence collection and IntelligenceRecord persistence."""

import unittest
from datetime import datetime
from unittest.mock import patch

from bs4 import BeautifulSoup
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.collectors.website import CollectionError, PageData, WebsiteResearchResult, _extract_published_at
from app.db.base import Base
from app.models import Company, IntelligenceRecord, IntelligenceSource
from app.services.intelligence_collection import collect_company_intelligence


class IntelligenceCollectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine)
        self.company = Company(name="Collection Company", website="https://company.example")
        self.other_company = Company(name="Other Company", website="https://other.example")
        self.session.add_all((self.company, self.other_company))
        self.session.flush()

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()

    def add_source(
        self,
        company: Company | None = None,
        *,
        status: str = "approved",
        is_active: bool = True,
        url: str = "https://source.example/article",
    ) -> IntelligenceSource:
        source = IntelligenceSource(
            company_id=(company or self.company).id,
            name="Public research source",
            url=url,
            category="market",
            reason="Public market information",
            status=status,
            is_active=is_active,
        )
        self.session.add(source)
        self.session.flush()
        return source

    @staticmethod
    def page(
        *,
        url: str = "https://source.example/article",
        title: str | None = "Published report",
        text: str = "Original readable evidence, with details.",
        published_at: datetime | None = None,
    ) -> PageData:
        return PageData(
            url=url,
            title=title,
            text=text,
            internal_links=(),
            description=None,
            sections=(),
            published_at=published_at,
        )

    @staticmethod
    def result(*pages: PageData) -> WebsiteResearchResult:
        return WebsiteResearchResult(pages=tuple(pages), warnings=())

    def test_only_approved_active_sources_for_this_company_are_collected(self) -> None:
        eligible = self.add_source()
        self.add_source(status="pending_review", url="https://source.example/pending")
        self.add_source(status="rejected", url="https://source.example/rejected")
        self.add_source(is_active=False, url="https://source.example/inactive")
        self.add_source(
            self.other_company,
            url="https://other.example/secret",
        )
        page = self.page(url=eligible.url)

        with patch(
            "app.services.intelligence_collection.research_website",
            return_value=self.result(page),
        ) as collector:
            summary = collect_company_intelligence(self.session, self.company.id)

        collector.assert_called_once_with(eligible.url, max_pages=8)
        self.assertEqual(summary.sources_checked, 1)
        self.assertEqual(summary.records_created, 1)
        stored = self.session.scalar(select(IntelligenceRecord))
        self.assertEqual(stored.source_id, eligible.id)
        self.assertEqual(stored.company_id, self.company.id)

    def test_evidence_url_content_and_explicit_date_are_preserved(self) -> None:
        source = self.add_source()
        published_at = datetime(2025, 4, 3, 10, 30)
        page = self.page(
            url="https://source.example/report?utm_source=feed",
            text="  Exact extracted content\nwith paragraph spacing.  ",
            published_at=published_at,
        )
        with patch(
            "app.services.intelligence_collection.research_website",
            return_value=self.result(page),
        ):
            summary = collect_company_intelligence(self.session, self.company.id)

        record = summary.records[0]
        self.assertEqual(record.source_id, source.id)
        self.assertEqual(record.evidence_url, page.url)
        self.assertEqual(record.content, page.text)
        self.assertEqual(record.published_at, published_at)
        self.assertEqual(record.verification_status, "unverified")

    def test_optional_source_filter_remains_company_scoped(self) -> None:
        eligible = self.add_source()
        other = self.add_source(self.other_company, url="https://other.example/feed")
        with patch(
            "app.services.intelligence_collection.research_website",
            return_value=self.result(self.page(url=eligible.url)),
        ) as collector:
            summary = collect_company_intelligence(
                self.session,
                self.company.id,
                source_ids=(eligible.id, other.id),
            )

        collector.assert_called_once_with(eligible.url, max_pages=8)
        self.assertEqual(summary.sources_checked, 1)
        self.assertEqual(summary.records[0].company_id, self.company.id)

    def test_publication_date_requires_explicit_published_evidence(self) -> None:
        metadata = BeautifulSoup(
            '<meta property="article:published_time" content="2024-02-01T12:15:00Z">',
            "html.parser",
        )
        self.assertEqual(
            _extract_published_at(metadata, "Report content."),
            datetime.fromisoformat("2024-02-01T12:15:00+00:00"),
        )

        generic_time = BeautifulSoup('<time datetime="2024-02-01">Updated</time>', "html.parser")
        self.assertIsNone(_extract_published_at(generic_time, "Report content."))
        self.assertIsNone(_extract_published_at(BeautifulSoup("", "html.parser"), "No date stated."))
        self.assertEqual(
            _extract_published_at(
                BeautifulSoup("", "html.parser"),
                "Published: February 1, 2024. Report body.",
            ),
            datetime(2024, 2, 1),
        )

    def test_repeated_identical_snapshot_is_skipped(self) -> None:
        self.add_source()
        page = self.page()
        with patch(
            "app.services.intelligence_collection.research_website",
            return_value=self.result(page),
        ):
            first = collect_company_intelligence(self.session, self.company.id)
            self.session.commit()
            second = collect_company_intelligence(self.session, self.company.id)

        self.assertEqual(first.records_created, 1)
        self.assertEqual(second.records_created, 0)
        self.assertEqual(second.duplicates_skipped, 1)
        self.assertEqual(len(self.session.scalars(select(IntelligenceRecord)).all()), 1)

    def test_changed_content_at_same_url_creates_historical_snapshot(self) -> None:
        self.add_source()
        first_page = self.page(text="First published version.")
        revised_page = self.page(text="Revised published version.")
        with patch(
            "app.services.intelligence_collection.research_website",
            side_effect=(self.result(first_page), self.result(revised_page)),
        ):
            first = collect_company_intelligence(self.session, self.company.id)
            self.session.commit()
            second = collect_company_intelligence(self.session, self.company.id)
            self.session.commit()

        stored = self.session.scalars(
            select(IntelligenceRecord).order_by(IntelligenceRecord.id)
        ).all()
        self.assertEqual(first.records_created, 1)
        self.assertEqual(second.records_created, 1)
        self.assertEqual([record.content for record in stored], [first_page.text, revised_page.text])

    def test_access_denied_and_robots_disallowed_pages_are_not_stored(self) -> None:
        self.add_source()
        for reason in (
            "The website denied access (HTTP 403); collection stopped.",
            "Access was not permitted by robots.txt or robots.txt could not be checked.",
        ):
            with self.subTest(reason=reason), patch(
                "app.services.intelligence_collection.research_website",
                side_effect=CollectionError(reason),
            ):
                summary = collect_company_intelligence(self.session, self.company.id)
                self.assertEqual(summary.records_created, 0)
                self.assertEqual(summary.pages_collected, 0)
                self.assertTrue(summary.errors)
                self.assertEqual(len(self.session.scalars(select(IntelligenceRecord)).all()), 0)

    def test_failed_or_incomplete_collection_does_not_create_records(self) -> None:
        self.add_source()
        incomplete_page = self.page(title=None)
        with patch(
            "app.services.intelligence_collection.research_website",
            side_effect=(self.result(incomplete_page), CollectionError("request timed out")),
        ):
            incomplete = collect_company_intelligence(self.session, self.company.id)
            failed = collect_company_intelligence(self.session, self.company.id)

        self.assertEqual(incomplete.records_created, 0)
        self.assertEqual(failed.records_created, 0)
        self.assertEqual(len(self.session.scalars(select(IntelligenceRecord)).all()), 0)
        self.assertEqual(len(incomplete.errors), 1)
        self.assertEqual(len(failed.errors), 1)


if __name__ == "__main__":
    unittest.main()
