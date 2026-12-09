"""Integration tests for source discovery, safety, and pending review."""

import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.sources import router
from app.collectors.public_search import (
    PublicSearchResult,
    search_duckduckgo,
    search_crossref,
    search_gdelt,
    search_openalex,
    search_configured_rss,
    search_public_web,
)
from app.collectors.website import CollectionError, PageData, RobotsPolicy, WebsiteResearchResult
from app.db.base import Base
from app.db.session import get_db
from app.models import (
    Company,
    CompanyInterview,
    CompanyProfileFact,
    IntelligenceSource,
    InterviewResponse,
)
from app.services.source_discovery import normalize_source_url


class SourceDiscoveryApiTests(unittest.TestCase):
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
            self.company = Company(
                name="Acme Inventory",
                website="https://acme.example/",
                industry="retail inventory software",
                description="Inventory workflow software for retailers.",
            )
            session.add(self.company)
            session.flush()
            completed = CompanyInterview(
                company_id=self.company.id,
                status="completed",
                current_question_index=10,
            )
            incomplete = CompanyInterview(
                company_id=self.company.id,
                status="in_progress",
                current_question_index=2,
            )
            session.add_all([completed, incomplete])
            session.flush()
            session.add_all(
                [
                    InterviewResponse(
                        company_id=self.company.id,
                        interview_id=completed.id,
                        question_key="offerings",
                        question_order=9,
                        sequence_number=10,
                        response_type="base",
                        response_status="answered",
                        question="What is a company priority?",
                        answer="Store replenishment cadence is an operational priority.",
                    ),
                    InterviewResponse(
                        company_id=self.company.id,
                        interview_id=incomplete.id,
                        question_key="business_model",
                        question_order=4,
                        sequence_number=5,
                        response_type="base",
                        response_status="answered",
                        question="What is confidential?",
                        answer="Unpublished Secret Orchid initiative.",
                    ),
                    IntelligenceSource(
                        company_id=self.company.id,
                        name="Existing official site",
                        url="https://acme.example/",
                        category="internal",
                        status="pending_review",
                        is_active=False,
                    ),
                ]
            )
            session.commit()
            self.company_id = self.company.id
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self.engine.dispose()

    def test_discovery_uses_all_categories_deduplicates_and_saves_pending(self) -> None:
        customer_url = "https://news.example/case-studies/acme-retail"
        results_by_category = {
            "customers": (
                PublicSearchResult(
                    "Acme Inventory customer case study",
                    customer_url,
                    "Customer case study about retail inventory forecasting.",
                ),
                PublicSearchResult(
                    "Acme Inventory customer case study mirror",
                    "https://www.news.example/case-studies/acme-retail/?utm_source=search#story",
                    "Customer success story for retail inventory software.",
                ),
            ),
            "competitors": (
                PublicSearchResult(
                    "Acme Inventory competitor comparison",
                    "https://alternatives.example/acme-competitor-comparison",
                    "Competitor comparison of retail inventory platforms.",
                ),
            ),
            "market": (
                PublicSearchResult(
                    "Retail inventory market trends report",
                    "https://research.example/reports/retail-inventory-trends",
                    "Market analysis and trends in retail inventory software.",
                ),
            ),
        }

        def search(query: str, limit: int = 6, category: str | None = None, result_filter=None, metrics=None):
            lowered = query.casefold()
            if "customer reviews" in lowered:
                results = results_by_category["customers"][:limit]
            elif "competitors alternatives" in lowered:
                results = results_by_category["competitors"][:limit]
            elif "trends report research" in lowered:
                results = results_by_category["market"][:limit]
            else:
                results = ()
            if metrics is not None:
                metrics.raw_provider_results += len(results)
            return results

        internal_pages = WebsiteResearchResult(
            pages=(
                PageData(
                    "https://acme.example/",
                    "Acme Inventory",
                    "Official company home page.",
                    (),
                    None,
                    (),
                ),
                PageData(
                    "https://acme.example/about",
                    "About Acme Inventory",
                    "Company details and product information.",
                    (),
                    None,
                    (),
                ),
            ),
            warnings=(),
        )

        def research(url: str, max_pages: int = 8, *, skip_urls=None):
            if url == self.company.website:
                return internal_pages
            return WebsiteResearchResult(
                pages=(
                    PageData(url, f"Public source: {urlsplit_host(url)}", "Public HTML source.", (), None, ()),
                ),
                warnings=(),
            )

        with (
            patch("app.services.source_discovery.search_public_web", side_effect=search) as search_mock,
            patch("app.services.source_discovery.research_website", side_effect=research) as research_mock,
        ):
            response = self.client.post(f"/companies/{self.company_id}/sources/discover")

        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["raw_provider_results"], 4)
        self.assertEqual(payload["rejected_for_relevance"], 0)
        self.assertEqual(payload["candidates_discovered"], 4)
        self.assertEqual(payload["rejected_for_access"], 0)
        self.assertEqual(payload["new_candidates_saved"], 4)
        self.assertEqual(payload["duplicates_skipped"], 1)
        self.assertEqual(payload["errors"], [])
        self.assertEqual(search_mock.call_count, 3)
        self.assertEqual(len({call.args[0] for call in search_mock.call_args_list}), 3)
        self.assertEqual(
            {call.kwargs["category"] for call in search_mock.call_args_list},
            {"customers", "competitors", "market"},
        )
        self.assertEqual(
            {source["category"] for source in payload["sources"]},
            {"customers", "competitors", "market", "internal"},
        )
        self.assertTrue(all(source["status"] == "pending_review" for source in payload["sources"]))
        self.assertTrue(all(source["is_active"] is False for source in payload["sources"]))
        self.assertTrue(all(source["credibility"] is None for source in payload["sources"]))
        self.assertTrue(all(source["reason"] for source in payload["sources"]))
        self.assertNotIn("Secret Orchid", " ".join(call.args[0] for call in search_mock.call_args_list))
        self.assertEqual(normalize_source_url(customer_url), normalize_source_url(results_by_category["customers"][1].url))
        self.assertEqual(
            research_mock.call_args_list[0].kwargs["skip_urls"],
            {"https://acme.example/"},
        )

        with self.session_factory() as session:
            saved = session.scalars(
                select(IntelligenceSource).where(IntelligenceSource.company_id == self.company_id)
            ).all()
            self.assertEqual(len(saved), 5)  # one existing row plus four new candidates
            self.assertTrue(all(source.status == "pending_review" for source in saved))
            self.assertTrue(all(not source.is_active for source in saved))

    def test_company_isolation_returns_404_without_discovery(self) -> None:
        with patch("app.services.source_discovery.search_public_web") as search, patch(
            "app.services.source_discovery.research_website"
        ) as research:
            response = self.client.post("/companies/9999/sources/discover")
        self.assertEqual(response.status_code, 404)
        search.assert_not_called()
        research.assert_not_called()

    def test_completed_interview_context_filters_candidates_locally(self) -> None:
        candidate = PublicSearchResult(
            "Customer case study: store replenishment",
            "https://stories.example/customer-replenishment",
            "Customer case study describing store replenishment workflows.",
        )

        def search(query: str, limit: int = 6, category: str | None = None, result_filter=None, metrics=None):
            if "customer" in query:
                if metrics is not None:
                    metrics.raw_provider_results += 1
                return (candidate,)
            return ()

        root_result = WebsiteResearchResult(
            pages=(PageData(self.company.website, "Acme", "Official page", (), None, ()),),
            warnings=(),
        )
        with self.session_factory() as session:
            session.add(
                CompanyProfileFact(
                    company_id=self.company_id,
                    field_name="products_and_services",
                    status="verified",
                    value="University admission guidance for international students and visa applications.",
                    evidence_url="https://acme.example/services",
                    evidence_excerpt="University admission guidance for international students.",
                )
            )
            session.add(
                CompanyProfileFact(
                    company_id=self.company_id,
                    field_name="industry",
                    status="unverified",
                    value="Unverified Green Tulip sector",
                )
            )
            session.commit()

        def research(url: str, max_pages: int = 8, *, skip_urls=None):
            if url == self.company.website:
                return root_result
            return WebsiteResearchResult(
                pages=(PageData(url, "Customer replenishment case study", "Public source.", (), None, ()),),
                warnings=(),
            )

        with patch("app.services.source_discovery.search_public_web", side_effect=search) as search_mock, patch(
            "app.services.source_discovery.research_website", side_effect=research
        ):
            response = self.client.post(f"/companies/{self.company_id}/sources/discover")

        self.assertEqual(response.status_code, 200, response.text)
        customers = [
            source for source in response.json()["sources"]
            if source["category"] == "customers"
        ]
        self.assertEqual(len(customers), 1)
        self.assertIn("Customer case study", customers[0]["reason"])
        customer_query = next(
            call.args[0]
            for call in search_mock.call_args_list
            if "customer" in call.args[0].casefold()
        )
        self.assertIn("international", customer_query)
        self.assertIn("replenishment", customer_query)
        self.assertNotIn("workflow", customer_query)
        self.assertNotIn("Green Tulip", " ".join(call.args[0] for call in search_mock.call_args_list))
        self.assertNotIn("Secret Orchid", " ".join(call.args[0] for call in search_mock.call_args_list))

    def test_inaccessible_candidate_is_reported_and_not_saved(self) -> None:
        result = PublicSearchResult(
            "Trends and Developments in Education Abroad",
            "https://doi.org/10.4324/9780429290893-01",
            None,
            provider="OpenAlex",
            publication_type="book-chapter",
            publication_date="2020-12-18",
            publisher="Routledge",
        )

        def search(query: str, limit: int = 6, category: str | None = None, result_filter=None, metrics=None):
            results = (result,) if category == "market" else ()
            if metrics is not None:
                metrics.raw_provider_results += len(results)
            return results

        root_result = WebsiteResearchResult(
            pages=(PageData(self.company.website, "Acme", "Official page", (), None, ()),),
            warnings=(),
        )
        with self.session_factory() as session:
            session.add(CompanyProfileFact(
                company_id=self.company_id,
                field_name="industry",
                status="verified",
                value="Education abroad advisory",
                evidence_url="https://acme.example/about",
                evidence_excerpt="Education abroad advisory services.",
            ))
            session.commit()

        def research(url: str, max_pages: int = 8, *, skip_urls=None):
            if url == self.company.website:
                return root_result
            return WebsiteResearchResult(
                pages=(),
                warnings=("The website denied access (HTTP 403); collection stopped.",),
            )

        with patch("app.services.source_discovery.search_public_web", side_effect=search), patch(
            "app.services.source_discovery.research_website", side_effect=research
        ):
            response = self.client.post(f"/companies/{self.company_id}/sources/discover")

        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["raw_provider_results"], 1)
        self.assertEqual(payload["rejected_for_access"], 1)
        self.assertEqual(payload["new_candidates_saved"], 0)
        self.assertTrue(any("HTTP 403" in error for error in payload["errors"]))
        with self.session_factory() as session:
            self.assertIsNone(
                session.scalar(
                    select(IntelligenceSource).where(
                        IntelligenceSource.url == result.url,
                        IntelligenceSource.company_id == self.company_id,
                    )
                )
            )

    def test_provider_listed_publisher_landing_page_is_tried_after_doi_403(self) -> None:
        doi_url = "https://doi.org/10.9999/international-student-policy"
        publisher_url = "https://publisher.example/chapters/international-student-policy"
        result = PublicSearchResult(
            "International student enrollment policy",
            doi_url,
            "International education policy and student enrollment.",
            alternate_urls=(publisher_url,),
            provider="OpenAlex",
            publication_type="article",
            publication_date="2025-04-10",
            publisher="Example University Press",
        )
        with self.session_factory() as session:
            session.add(CompanyProfileFact(
                company_id=self.company_id,
                field_name="industry",
                status="verified",
                value="International education consulting",
                evidence_url="https://acme.example/about",
                evidence_excerpt="International education consulting services.",
            ))
            session.commit()

        def search(query: str, limit: int = 6, category: str | None = None, result_filter=None, metrics=None):
            results = (result,) if category == "market" else ()
            if metrics is not None:
                metrics.raw_provider_results += len(results)
            return results

        root_result = WebsiteResearchResult(
            pages=(PageData(self.company.website, "Acme", "Official page", (), None, ()),),
            warnings=(),
        )
        def research(url: str, max_pages: int = 8, *, skip_urls=None):
            if url == self.company.website:
                return root_result
            if url == doi_url:
                return WebsiteResearchResult(
                    pages=(), warnings=("The website denied access (HTTP 403); collection stopped.",)
                )
            self.assertEqual(url, publisher_url)
            return WebsiteResearchResult(
                pages=(PageData(url, "International student enrollment policy", "Policy text", (), None, ()),),
                warnings=(),
            )

        with patch("app.services.source_discovery.search_public_web", side_effect=search), patch(
            "app.services.source_discovery.research_website", side_effect=research
        ):
            response = self.client.post(f"/companies/{self.company_id}/sources/discover")

        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["raw_provider_results"], 1)
        self.assertEqual(payload["candidates_discovered"], 1)
        self.assertEqual(payload["rejected_for_access"], 0)
        self.assertEqual(payload["new_candidates_saved"], 1)
        self.assertTrue(any("provider-listed alternate" in error for error in payload["errors"]))
        self.assertEqual(payload["sources"][0]["url"], publisher_url)
        self.assertEqual(payload["sources"][0]["status"], "pending_review")
        self.assertFalse(payload["sources"][0]["is_active"])
        with self.session_factory() as session:
            persisted = session.scalar(
                select(IntelligenceSource).where(
                    IntelligenceSource.company_id == self.company_id,
                    IntelligenceSource.url == publisher_url,
                )
            )
            self.assertIsNotNone(persisted)
            self.assertEqual(persisted.status, "pending_review")
            self.assertFalse(persisted.is_active)

    def test_search_provider_unavailability_is_reported_for_each_category(self) -> None:
        root_result = WebsiteResearchResult(
            pages=(PageData(self.company.website, "Acme", "Official page", (), None, ()),),
            warnings=(),
        )
        with patch(
            "app.services.source_discovery.search_public_web",
            side_effect=CollectionError("Public search unavailable: challenge"),
        ) as search_mock, patch(
            "app.services.source_discovery.research_website",
            return_value=root_result,
        ):
            response = self.client.post(f"/companies/{self.company_id}/sources/discover")

        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["candidates_discovered"], 0)
        self.assertEqual(payload["new_candidates_saved"], 0)
        self.assertEqual(len(payload["errors"]), 3)
        self.assertTrue(all("search unavailable" in error for error in payload["errors"]))
        self.assertEqual(search_mock.call_count, 3)


class PublicSearchSafetyTests(unittest.TestCase):
    def setUp(self) -> None:
        from app.collectors import public_search

        public_search._PROVIDER_COOLDOWNS.clear()

    def test_public_result_link_is_unwrapped_and_parsed(self) -> None:
        from app.collectors.public_search import _parse_duckduckgo_results

        html = b"""<div class='result'>
          <a class='result__a' href='//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Freport'>
            Public market report
          </a>
          <a class='result__snippet'>Market report excerpt</a>
        </div>"""
        with patch("app.collectors.public_search._validate_public_url"):
            parsed = _parse_duckduckgo_results(html, "https://html.duckduckgo.com/html/", 5)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0].url, "https://example.org/report")
        self.assertEqual(parsed[0].title, "Public market report")

    def test_search_respects_robots_denial(self) -> None:
        policy = RobotsPolicy(allow_all=False, parser=None, sitemap_urls=())
        with patch("app.collectors.public_search._validate_public_url"), patch(
            "app.collectors.public_search._robots_policy", return_value=policy
        ), patch("app.collectors.public_search._read_response") as read_response:
            with self.assertRaises(CollectionError):
                search_duckduckgo("Acme customer case study")
        read_response.assert_not_called()

    def test_search_stops_on_anti_bot_challenge(self) -> None:
        policy = RobotsPolicy(allow_all=True, parser=None, sitemap_urls=())
        response = (
            200,
            {"content-type": "text/html"},
            b"<html><body>Verify you are human before continuing.</body></html>",
            "https://html.duckduckgo.com/html/",
        )
        with patch("app.collectors.public_search._validate_public_url"), patch(
            "app.collectors.public_search._robots_policy", return_value=policy
        ), patch("app.collectors.public_search._read_response", return_value=response):
            with self.assertRaisesRegex(CollectionError, "anti-bot or human-verification challenge"):
                search_duckduckgo("Acme customer case study")

    def test_http_202_human_verification_is_provider_error(self) -> None:
        policy = RobotsPolicy(allow_all=True, parser=None, sitemap_urls=())
        response = (
            202,
            {"content-type": "text/html"},
            b"Unfortunately, bots use DuckDuckGo too. Select all squares containing a duck.",
            "https://html.duckduckgo.com/html/",
        )
        with patch("app.collectors.public_search._validate_public_url"), patch(
            "app.collectors.public_search._robots_policy", return_value=policy
        ), patch("app.collectors.public_search._read_response", return_value=response):
            with self.assertRaisesRegex(CollectionError, "HTTP 202"):
                search_duckduckgo("Acme customer case study")

    def test_gdelt_http_202_is_provider_error(self) -> None:
        policy = RobotsPolicy(allow_all=True, parser=None, sitemap_urls=())
        response = (
            202,
            {"content-type": "text/html"},
            b"Please verify that this request is human.",
            "https://api.gdeltproject.org/api/v2/doc/doc",
        )
        with patch("app.collectors.public_search._validate_public_url"), patch(
            "app.collectors.public_search._robots_policy", return_value=policy
        ), patch("app.collectors.public_search._read_response", return_value=response):
            with self.assertRaisesRegex(CollectionError, "HTTP 202"):
                search_gdelt("education market")

    def test_empty_duckduckgo_page_is_not_a_successful_empty_search(self) -> None:
        policy = RobotsPolicy(allow_all=True, parser=None, sitemap_urls=())
        response = (
            200,
            {"content-type": "text/html"},
            b"<html><title>Search</title><body>No result links here.</body></html>",
            "https://html.duckduckgo.com/html/",
        )
        with patch("app.collectors.public_search._validate_public_url"), patch(
            "app.collectors.public_search._robots_policy", return_value=policy
        ), patch("app.collectors.public_search._read_response", return_value=response):
            with self.assertRaisesRegex(CollectionError, "no genuine search result links"):
                search_duckduckgo("Acme customer case study")

    def test_gdelt_results_are_used_and_duckduckgo_is_not_called(self) -> None:
        result = PublicSearchResult("Education market report", "https://news.example/report", None)
        with patch("app.collectors.public_search.search_openalex", return_value=()), patch(
            "app.collectors.public_search.search_crossref", return_value=()
        ), patch(
            "app.collectors.public_search.search_gdelt", return_value=(result,)
        ), patch(
            "app.collectors.public_search.search_duckduckgo"
        ) as duckduckgo:
            self.assertEqual(search_public_web("education market report"), (result,))
        duckduckgo.assert_not_called()

    def test_scholarly_indexes_are_not_used_for_customer_review_discovery(self) -> None:
        result = PublicSearchResult("International student satisfaction study", "https://doi.org/10.1234/test", None)
        with patch(
            "app.collectors.public_search.search_crossref", return_value=(result,)
        ) as crossref, patch(
            "app.collectors.public_search.search_openalex"
        ) as openalex, patch(
            "app.collectors.public_search.search_gdelt"
        ) as gdelt, patch(
            "app.collectors.public_search.search_duckduckgo",
            side_effect=CollectionError("no genuine result links"),
        ) as duckduckgo:
            with self.assertRaises(CollectionError):
                search_public_web("student experience", category="customers")
        crossref.assert_not_called()
        openalex.assert_not_called()
        gdelt.assert_not_called()
        duckduckgo.assert_called_once()

    def test_scholarly_results_are_only_market_candidates(self) -> None:
        irrelevant = PublicSearchResult("Unrelated paper", "https://doi.org/10.1234/other", None)
        with patch("app.collectors.public_search.search_openalex", return_value=(irrelevant,)), patch(
            "app.collectors.public_search.search_crossref", return_value=()
        ) as crossref, patch("app.collectors.public_search.search_gdelt", return_value=()), patch(
            "app.collectors.public_search.search_duckduckgo", side_effect=CollectionError("no results")
        ):
            with self.assertRaises(CollectionError):
                search_public_web(
                    "education industry report",
                    category="market",
                    result_filter=lambda result: "market" in result.title.casefold(),
                )
        crossref.assert_called_once()

    def test_gdelt_article_results_preserve_only_returned_fields(self) -> None:
        import json
        from app.collectors.public_search import _parse_gdelt_results

        payload = {
            "articles": [
                {
                    "title": "Public education market report",
                    "url": "https://news.example/education-report",
                    "snippet": "Exact excerpt returned by the provider.",
                },
                {"title": "Missing URL is not a source"},
            ]
        }
        with patch("app.collectors.public_search._validate_public_url"):
            results = _parse_gdelt_results(json.dumps(payload).encode(), limit=5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].url, "https://news.example/education-report")
        self.assertEqual(results[0].snippet, "Exact excerpt returned by the provider.")

    def test_gdelt_uses_documented_public_doc_api_request(self) -> None:
        import json
        from urllib.parse import parse_qs, urlsplit

        payload = {"articles": []}
        with patch("app.collectors.public_search._validate_public_url"), patch(
            "app.collectors.public_search._respect_gdelt_rate_limit"
        ), patch(
            "app.collectors.public_search._get_public_response",
            return_value=(200, {"content-type": "application/json"}, json.dumps(payload).encode(), "https://api.gdeltproject.org/api/v2/doc/doc"),
        ) as read_response:
            self.assertEqual(search_gdelt("education market", limit=4), ())
        request_url = read_response.call_args.args[1]
        parsed = urlsplit(request_url)
        self.assertEqual(
            f"{parsed.scheme}://{parsed.netloc}{parsed.path}",
            "https://api.gdeltproject.org/api/v2/doc/doc",
        )
        params = parse_qs(parsed.query)
        self.assertEqual(params["query"], ["education market"])
        self.assertEqual(params["mode"], ["artlist"])
        self.assertEqual(params["format"], ["json"])
        self.assertEqual(params["maxrecords"], ["4"])

    def test_crossref_work_results_preserve_provider_title_and_url(self) -> None:
        import json
        from app.collectors.public_search import _parse_crossref_results

        payload = {
            "status": "ok",
            "message": {
                "items": [
                    {
                        "title": ["Student experience in international education"],
                        "URL": "https://doi.org/10.1234/student-experience",
                        "abstract": "<jats:p>International student enrollment policy research.</jats:p>",
                        "type": "journal-article",
                        "publisher": "Example Publisher",
                        "published": {"date-parts": [[2025, 4, 10]]},
                        "resource": {"primary": {"URL": "https://publisher.example/student-experience"}},
                    },
                    {"title": ["Missing URL is not a candidate"]},
                ]
            },
        }
        with patch("app.collectors.public_search._validate_public_url"):
            results = _parse_crossref_results(json.dumps(payload).encode(), limit=5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].title, "Student experience in international education")
        self.assertEqual(results[0].url, "https://doi.org/10.1234/student-experience")
        self.assertEqual(results[0].alternate_urls, ("https://publisher.example/student-experience",))
        self.assertEqual(results[0].snippet, "International student enrollment policy research.")
        self.assertEqual(results[0].publisher, "Example Publisher")
        self.assertEqual(results[0].publication_date, "2025-4-10")

    def test_crossref_uses_documented_public_works_query(self) -> None:
        import json
        from urllib.parse import parse_qs, urlsplit

        payload = {"status": "ok", "message": {"items": []}}
        with patch("app.collectors.public_search._validate_public_url"), patch(
            "app.collectors.public_search._robots_policy",
            return_value=RobotsPolicy(allow_all=True, parser=None, sitemap_urls=()),
        ), patch("app.collectors.public_search._respect_crossref_rate_limit"), patch(
            "app.collectors.public_search._read_response",
            return_value=(200, {"content-type": "application/json"}, json.dumps(payload).encode(), "https://api.crossref.org/works"),
        ) as read_response:
            self.assertEqual(search_crossref("student satisfaction", limit=4), ())
        request_url = read_response.call_args.args[1]
        parsed = urlsplit(request_url)
        self.assertEqual(f"{parsed.scheme}://{parsed.netloc}{parsed.path}", "https://api.crossref.org/works")
        self.assertEqual(parse_qs(parsed.query)["query.bibliographic"], ["student satisfaction"])
        self.assertEqual(parse_qs(parsed.query)["rows"], ["4"])
        self.assertIn("resource", parse_qs(parsed.query)["select"][0])

    def test_crossref_uses_descriptive_user_agent_and_optional_contact(self) -> None:
        import json
        from contextlib import nullcontext
        from urllib.parse import parse_qs, urlsplit
        from app.collectors import public_search

        payload = {"status": "ok", "message": {"items": []}}
        fake_client = object()
        with patch.object(public_search.settings, "CROSSREF_MAILTO", "research@example.org"), patch(
            "app.collectors.public_search._client", return_value=nullcontext(fake_client)
        ) as client_factory, patch(
            "app.collectors.public_search._validate_public_url"
        ), patch(
            "app.collectors.public_search._robots_policy",
            return_value=RobotsPolicy(allow_all=True, parser=None, sitemap_urls=()),
        ), patch("app.collectors.public_search._respect_crossref_rate_limit"), patch(
            "app.collectors.public_search._read_response",
            return_value=(200, {"content-type": "application/json"}, json.dumps(payload).encode(), public_search.CROSSREF_ENDPOINT),
        ) as response_mock:
            search_crossref("education policy")
        self.assertIn("mailto:research@example.org", client_factory.call_args.args[0])
        self.assertEqual(
            parse_qs(urlsplit(response_mock.call_args.args[1]).query)["mailto"],
            ["research@example.org"],
        )

    def test_crossref_429_sets_retry_after_cooldown_and_reports_provider_error(self) -> None:
        from app.collectors import public_search

        with patch("app.collectors.public_search._validate_public_url"), patch(
            "app.collectors.public_search._robots_policy",
            return_value=RobotsPolicy(allow_all=True, parser=None, sitemap_urls=()),
        ), patch("app.collectors.public_search._respect_crossref_rate_limit"), patch(
            "app.collectors.public_search._read_response",
            return_value=(429, {"Retry-After": "17"}, b"rate limited", public_search.CROSSREF_ENDPOINT),
        ), patch("app.collectors.public_search._set_crossref_cooldown", return_value="Retry-After=17s") as cooldown:
            with self.assertRaisesRegex(CollectionError, "HTTP 429.*Retry-After=17s"):
                search_crossref("education policy")
        cooldown.assert_called_once_with("17")

    def test_provider_failure_cooldown_avoids_repeating_challenged_search(self) -> None:
        with patch(
            "app.collectors.public_search.search_duckduckgo",
            side_effect=CollectionError("HTTP 202 human-verification challenge"),
        ) as duckduckgo:
            with self.assertRaisesRegex(CollectionError, "Public search unavailable"):
                search_public_web("student customer reviews", category="customers")
            with self.assertRaisesRegex(CollectionError, "temporarily skipped.*cooldown"):
                search_public_web("study abroad consultant competitors", category="competitors")
        duckduckgo.assert_called_once()

    def test_crossref_rate_limiter_spaces_requests(self) -> None:
        from app.collectors import public_search

        old_last = public_search._LAST_CROSSREF_REQUEST
        old_cooldown = public_search._CROSSREF_COOLDOWN_UNTIL
        try:
            public_search._LAST_CROSSREF_REQUEST = 19.5
            public_search._CROSSREF_COOLDOWN_UNTIL = 0
            with patch("app.collectors.public_search.time.monotonic", side_effect=(20.0, 20.0, 20.0)), patch(
                "app.collectors.public_search.time.sleep"
            ) as sleep:
                public_search._respect_crossref_rate_limit()
            sleep.assert_called_once_with(0.5)
        finally:
            public_search._LAST_CROSSREF_REQUEST = old_last
            public_search._CROSSREF_COOLDOWN_UNTIL = old_cooldown

    def test_openalex_public_api_result_parsing_and_query(self) -> None:
        import json
        from urllib.parse import parse_qs, urlsplit
        from app.collectors import public_search

        payload = {"results": [{
            "title": "International student enrollment policy",
            "doi": "https://doi.org/10.5555/enrollment",
            "abstract_inverted_index": {"International": [0], "student": [1], "enrollment": [2], "policy": [3]},
            "type": "article",
            "publication_date": "2025-04-10",
            "primary_location": {
                "landing_page_url": "https://publisher.example/article",
                "source": {"display_name": "Example Press"},
            },
            "locations": [{"landing_page_url": "https://publisher.example/article"}],
        }]}
        with patch("app.collectors.public_search._validate_public_url"), patch(
            "app.collectors.public_search._robots_policy",
            return_value=RobotsPolicy(allow_all=True, parser=None, sitemap_urls=()),
        ), patch("app.collectors.public_search._respect_openalex_rate_limit"), patch(
            "app.collectors.public_search._read_response",
            return_value=(200, {"content-type": "application/json"}, json.dumps(payload).encode(), public_search.OPENALEX_ENDPOINT),
        ) as read_response:
            results = search_openalex("international education enrollment", limit=4)
        self.assertEqual(results[0].url, "https://doi.org/10.5555/enrollment")
        self.assertEqual(results[0].alternate_urls, ("https://publisher.example/article",))
        self.assertEqual(results[0].snippet, "International student enrollment policy")
        self.assertEqual(results[0].publication_type, "article")
        self.assertEqual(results[0].publication_date, "2025-04-10")
        self.assertEqual(results[0].publisher, "Example Press")
        params = parse_qs(urlsplit(read_response.call_args.args[1]).query)
        self.assertEqual(params["search"], ["international education enrollment"])
        self.assertEqual(params["per-page"], ["4"])
        self.assertIn("abstract_inverted_index", params["select"][0])

    def test_generic_education_abroad_chapter_is_rejected_as_irrelevant(self) -> None:
        from app.collectors import public_search

        record = PublicSearchResult(
            "Trends and Developments in Education Abroad",
            "https://doi.org/10.4324/9780429290893-01",
            None,
            provider="OpenAlex",
            publication_type="book-chapter",
            publication_date="2020-12-18",
            publisher="Routledge",
        )
        metrics = public_search.PublicSearchMetrics()
        with patch("app.collectors.public_search.search_openalex", return_value=(record,)), patch(
            "app.collectors.public_search.search_crossref", return_value=()
        ), patch("app.collectors.public_search.search_gdelt", return_value=()), patch(
            "app.collectors.public_search.search_duckduckgo",
            side_effect=CollectionError("provider unavailable"),
        ):
            with self.assertRaises(CollectionError):
                search_public_web(
                    "MeetUniversity study abroad market trends",
                    category="market",
                    result_filter=lambda _result: True,
                    metrics=metrics,
                )
        self.assertEqual(metrics.raw_provider_results, 1)
        self.assertEqual(metrics.rejected_for_relevance, 1)

    def test_crossref_scholarly_result_is_also_rejected_without_student_market_evidence(self) -> None:
        from app.collectors import public_search

        record = PublicSearchResult(
            "Trends and Developments in Education Abroad",
            "https://doi.org/10.4324/9780429290893-01",
            None,
            provider="Crossref",
            publication_type="book-part",
            publisher="Routledge",
        )
        metrics = public_search.PublicSearchMetrics()
        with patch("app.collectors.public_search.search_openalex", return_value=()), patch(
            "app.collectors.public_search.search_crossref", return_value=(record,)
        ), patch("app.collectors.public_search.search_gdelt", return_value=()), patch(
            "app.collectors.public_search.search_duckduckgo",
            side_effect=CollectionError("provider unavailable"),
        ):
            with self.assertRaises(CollectionError):
                search_public_web(
                    "MeetUniversity study abroad market trends",
                    category="market",
                    result_filter=lambda _result: True,
                    metrics=metrics,
                )
        self.assertEqual(metrics.raw_provider_results, 1)
        self.assertEqual(metrics.rejected_for_relevance, 1)

    def test_configured_rss_entries_require_query_match_and_real_link(self) -> None:
        from app.collectors import public_search

        xml = b"""<rss><channel><item><title>International education market outlook</title>
          <link>https://news.example/market-outlook</link><description>Study abroad market trends</description></item>
          <item><title>Unrelated sports results</title><link>https://news.example/sports</link></item>
        </channel></rss>"""
        policy = RobotsPolicy(allow_all=True, parser=None, sitemap_urls=())
        response = (200, {"content-type": "application/rss+xml"}, xml, "https://feeds.example/education.xml")
        with patch.object(public_search.settings, "MARKET_RSS_FEEDS", "https://feeds.example/education.xml"), patch(
            "app.collectors.public_search._validate_public_url"
        ), patch("app.collectors.public_search._robots_policy", return_value=policy), patch(
            "app.collectors.public_search._read_response", return_value=response
        ):
            results = search_configured_rss("international education market", "market")
        self.assertEqual([result.url for result in results], ["https://news.example/market-outlook"])

    def test_duckduckgo_fallback_requires_genuine_results(self) -> None:
        result = PublicSearchResult("Acme reviews", "https://reviews.example/acme", "Student review page")
        with patch("app.collectors.public_search.search_openalex", return_value=()), patch(
            "app.collectors.public_search.search_crossref", return_value=()
        ), patch(
            "app.collectors.public_search.search_gdelt", return_value=()
        ), patch(
            "app.collectors.public_search.search_duckduckgo", return_value=(result,)
        ) as duckduckgo:
            self.assertEqual(search_public_web("Acme student reviews"), (result,))
        duckduckgo.assert_called_once_with("Acme student reviews", 6)

    def test_duckduckgo_fallback_runs_when_gdelt_is_unavailable(self) -> None:
        result = PublicSearchResult("Acme student reviews", "https://reviews.example/acme", None)
        with patch("app.collectors.public_search.search_openalex", return_value=()), patch(
            "app.collectors.public_search.search_crossref", return_value=()
        ), patch(
            "app.collectors.public_search.search_gdelt",
            side_effect=CollectionError("robots.txt could not be checked"),
        ), patch(
            "app.collectors.public_search.search_duckduckgo", return_value=(result,)
        ):
            self.assertEqual(search_public_web("Acme student reviews"), (result,))

    def test_provider_failure_is_not_reported_as_an_empty_success(self) -> None:
        with patch(
            "app.collectors.public_search.search_openalex",
            side_effect=CollectionError("robots.txt unavailable"),
        ), patch(
            "app.collectors.public_search.search_crossref",
            side_effect=CollectionError("robots.txt unavailable"),
        ), patch(
            "app.collectors.public_search.search_gdelt",
            side_effect=CollectionError("robots.txt unavailable"),
        ), patch(
            "app.collectors.public_search.search_duckduckgo",
            side_effect=CollectionError("human-verification challenge"),
        ):
            with self.assertRaisesRegex(CollectionError, "Public search unavailable"):
                search_public_web("Acme student reviews")

    def test_query_construction_prioritizes_verified_profile_and_relevant_answers(self) -> None:
        from app.services.source_discovery import _search_queries

        company = Company(
            name="Example Education",
            description="GENERIC DESCRIPTION MUST NOT ENTER SEARCH TERMS",
        )
        queries = _search_queries(
            company,
            {
                "products_and_services": "Visa application assistance and university admission guidance",
                "target_customer_segments": "Students planning overseas education from Grade 8 onward",
                "industry": "International education consulting",
                "description": "Unverified profile description that must be ignored",
            },
            {
                "offerings": "Mentoring students through visa applications",
                "customers": "School and undergraduate student applicants",
                "alternatives": "Independent education consultants and direct university applications",
                "markets": "United States Canada United Kingdom",
            },
        )
        self.assertEqual(set(queries), {"customers", "competitors", "market"})
        self.assertIn("visa", queries["customers"])
        self.assertIn("grade", queries["customers"])
        self.assertIn("mentoring", queries["customers"])
        self.assertIn("consultants", queries["competitors"])
        self.assertIn("canada", queries["market"])
        combined = " ".join(queries.values()).casefold()
        self.assertNotIn("generic", combined)
        self.assertNotIn("unverified", combined)


def urlsplit_host(url: str) -> str:
    from urllib.parse import urlsplit

    return urlsplit(url).hostname or "Public source"


if __name__ == "__main__":
    unittest.main()
