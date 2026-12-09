"""Focused tests for website link discovery and profile fact quality."""

import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup
import httpx

from app.collectors.website import (
    PageData,
    RobotsPolicy,
    _extract_sections,
    _fetch_page,
    _relevant_links,
    research_website,
)
from app.services.company_research import extract_profile_facts


class CompanyResearchExtractionTests(unittest.TestCase):
    def test_html_declared_legacy_charset_preserves_evidence_punctuation(self) -> None:
        url = "https://zoho.example/"
        html = (
            '<!doctype html><html><head><meta charset="windows-1252">'
            "<title>Zoho platform</title></head><body><main>"
            "<h1>Zoho One</h1><p>Zoho One is Zoho's unified platform — "
            "with 50+ applications for business operations and teams.</p>"
            "<p>It covers sales, finance, customer support, and collaboration. "
            "The platform serves organizations of different sizes worldwide.</p>"
            "</main></body></html>"
        ).encode("cp1252")
        with patch("app.collectors.website._robots_allows", return_value=True), patch(
            "app.collectors.website._read_response",
            return_value=(200, httpx.Headers({"content-type": "text/html"}), html, url),
        ):
            page = _fetch_page(object(), url, {})

        self.assertIn("—", page.text)
        self.assertNotIn("�", page.text)

    def test_discovers_business_pages_and_ignores_generic_cta_route(self) -> None:
        html = """
        <nav>
          <a href="/about-us">About</a>
          <a href="/services">Services</a>
          <a href="/products">Products</a>
          <a href="/courses">Courses</a>
          <a href="/contact">Contact</a>
          <a href="/immigration">Immigration</a>
          <a href="/study_in_uk">Study in UK</a>
          <a href="/ivy">Ivy</a>
          <a href="/get-started">Get Started</a>
          <a href="https://external.example/courses">Courses</a>
          <a href="/privacy-policy">Privacy</a>
        </nav>
        """

        links = _relevant_links(
            BeautifulSoup(html, "html.parser"), "https://meetuniversity.example/"
        )
        paths = {link.removeprefix("https://meetuniversity.example") for link in links}

        self.assertTrue(
            {
                "/about-us",
                "/services",
                "/products",
                "/courses",
                "/contact",
                "/immigration",
                "/study_in_uk",
                "/ivy",
            }
            <= paths
        )
        self.assertNotIn("/get-started", paths)
        self.assertNotIn("/privacy-policy", paths)
        self.assertFalse(any("external.example" in link for link in links))

    def test_skips_support_account_and_documentation_paths(self) -> None:
        html = """
        <nav><a href="/products">Products</a><a href="/ae/books/help/manage-clients">Help</a>
        <a href="/accounts/contact">Accounts</a><a href="/about">About</a></nav>
        """
        links = _relevant_links(BeautifulSoup(html, "html.parser"), "https://zoho.example/")
        self.assertIn("https://zoho.example/products", links)
        self.assertIn("https://zoho.example/about", links)
        self.assertFalse(any("/help/" in link or "/accounts/" in link for link in links))

    def test_corporate_products_and_global_pages_rank_above_recruitment_pages(self) -> None:
        from app.collectors.website import _link_relevance_score

        root = "https://www.tatamotors.com/"
        business = _link_relevance_score(root + "commercial-vehicles/", root)
        careers = _link_relevance_score(root + "careers/early-careers/", root)
        self.assertGreater(business, careers)
        self.assertEqual(_link_relevance_score(root + "faq/services/", root), 0)

    def test_research_follows_discovered_relevant_pages_within_page_limit(self) -> None:
        root = "https://meetuniversity.example/"
        targets = tuple(
            f"https://meetuniversity.example/{path}"
            for path in ("about-us", "services", "products", "courses", "contact")
        )

        def page_for(_client: object, url: str, _robots_cache: object) -> PageData:
            links = targets if url == root else ()
            return PageData(
                url=url,
                title="Test page",
                text="Informational content for this page.",
                internal_links=links,
                description=None,
                sections=(),
            )

        with (
            patch("app.collectors.website._validate_public_url"),
            patch(
                "app.collectors.website._robots_policy",
                return_value=RobotsPolicy(True, None, ()),
            ),
            patch("app.collectors.website._fetch_page", side_effect=page_for),
        ):
            result = research_website(root, max_pages=6)

        self.assertEqual(len(result.pages), 6)
        self.assertEqual({page.url for page in result.pages}, {root, *targets})
        self.assertTrue(any("no further relevant public pages" in warning for warning in result.warnings))

    def test_known_internal_urls_are_skipped_before_fetching(self) -> None:
        root = "https://meetuniversity.example/"
        known = "https://meetuniversity.example/about"
        new = "https://meetuniversity.example/services"
        fetched: list[str] = []

        def page_for(_client: object, url: str, _robots_cache: object) -> PageData:
            fetched.append(url)
            return PageData(
                url=url,
                title="Test page",
                text="Informational content for this page.",
                internal_links=(known, new) if url == root else (),
                description=None,
                sections=(),
            )

        with (
            patch("app.collectors.website._validate_public_url"),
            patch(
                "app.collectors.website._robots_policy",
                return_value=RobotsPolicy(True, None, ()),
            ),
            patch("app.collectors.website._fetch_page", side_effect=page_for),
        ):
            result = research_website(root, max_pages=3, skip_urls={root, known})

        self.assertEqual(fetched, [root, new])
        self.assertEqual({page.url for page in result.pages}, {root, new})

    def test_advertised_sitemap_pages_are_discovered_and_page_limit_is_enforced(self) -> None:
        root = "https://meetuniversity.example/"
        sitemap = "https://meetuniversity.example/sitemap.xml"
        sitemap_pages = tuple(
            f"https://meetuniversity.example/{path}"
            for path in ("about-us", "services", "products", "courses", "contact")
        )

        def page_for(_client: object, url: str, _robots_cache: object) -> PageData:
            return PageData(
                url=url,
                title="Test page",
                text="Informational content for this page.",
                internal_links=(),
                description=None,
                sections=(),
            )

        with (
            patch("app.collectors.website._validate_public_url"),
            patch(
                "app.collectors.website._robots_policy",
                return_value=RobotsPolicy(True, None, (sitemap,)),
            ),
            patch("app.collectors.website._fetch_page", side_effect=page_for),
            patch(
                "app.collectors.website._read_sitemap",
                return_value=("pages", sitemap_pages),
            ) as read_sitemap,
        ):
            result = research_website(root, max_pages=3)

        self.assertEqual(len(result.pages), 3)
        self.assertEqual(read_sitemap.call_count, 1)
        self.assertIn("page limit of 3", result.warnings[-1])

    def test_sitemap_parser_reads_urlset_locations(self) -> None:
        from app.collectors.website import _parse_sitemap

        sitemap = b"""<?xml version="1.0"?>
        <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
          <url><loc>https://meetuniversity.example/courses</loc></url>
          <url><loc>https://meetuniversity.example/contact</loc></url>
        </urlset>"""

        sitemap_type, entries = _parse_sitemap(sitemap)

        self.assertEqual(sitemap_type, "pages")
        self.assertEqual(
            entries,
            (
                "https://meetuniversity.example/courses",
                "https://meetuniversity.example/contact",
            ),
        )

    def test_robots_404_allows_pages_without_guessing_a_sitemap(self) -> None:
        from app.collectors.website import _robots_policy

        with patch(
            "app.collectors.website._read_response",
            return_value=(404, {"content-type": "text/html"}, b"<html>404</html>", ""),
        ) as read_response:
            policy = _robots_policy(
                object(), "https://meetuniversity.example/", {}
            )

        self.assertTrue(policy.allows("https://meetuniversity.example/about"))
        self.assertEqual(policy.sitemap_urls, ())
        read_response.assert_called_once()

    def test_cta_and_navigation_text_do_not_become_products_or_services(self) -> None:
        html = """
        <h2>Services</h2>
        <p>Get Started</p>
        <button>Get Started</button>
        <nav><a href="/get-started">Get Started</a></nav>
        """
        sections = _extract_sections(BeautifulSoup(html, "html.parser"))
        page = PageData(
            url="https://meetuniversity.example/services",
            title="Services",
            text="Get Started",
            internal_links=(),
            description=None,
            sections=sections,
        )

        facts = extract_profile_facts((page,))

        self.assertNotIn("products_and_services", facts)

    def test_meaningful_service_section_keeps_its_evidence(self) -> None:
        html = """
        <h2>Services</h2>
        <p>MeetUniversity provides personalized university admission counselling
        and application guidance to students.</p>
        <button>Get Started</button>
        <nav><a href="/get-started">Get Started</a></nav>
        """
        page_url = "https://meetuniversity.example/services"
        sections = _extract_sections(BeautifulSoup(html, "html.parser"))
        page = PageData(
            url=page_url,
            title="Services",
            text="MeetUniversity provides personalized university admission counselling.",
            internal_links=(),
            description=None,
            sections=sections,
        )

        fact = extract_profile_facts((page,))["products_and_services"]

        self.assertIn("personalized university admission counselling", fact.value)
        self.assertEqual(fact.evidence_url, page_url)
        self.assertIn("personalized university admission counselling", fact.evidence_excerpt)
        self.assertNotIn("Get Started", fact.value)

    def test_research_extracts_company_specific_software_and_automotive_context(self) -> None:
        from app.collectors.website import PageData

        zoho = PageData(
            url="https://www.zoho.com/",
            title="Zoho cloud software",
            text="Zoho offers a cloud software suite for businesses. Zoho supports organizations of all sizes.",
            internal_links=(), description="Cloud software suite for businesses.",
            sections=(
                ("Products", "Zoho offers CRM, finance, HR and collaboration applications."),
                ("Customers", "Zoho supports organizations of all sizes."),
            ),
        )
        tata = PageData(
            url="https://www.tatamotors.com/",
            title="Tata Motors",
            text="Tata Motors is a leading global automobile manufacturer of cars and trucks.",
            internal_links=(),
            description="Tata Motors is a leading global automobile manufacturer of cars and trucks.",
            sections=(),
        )

        zoho_facts = extract_profile_facts((zoho,), company_name="Zoho")
        tata_facts = extract_profile_facts((tata,), company_name="Tata Motors")

        self.assertEqual(zoho_facts["industry"].value, "Business software / cloud applications")
        self.assertIn("CRM", zoho_facts["products_and_services"].value)
        self.assertEqual(zoho_facts["target_customer_segments"].value, "Organizations Of All Sizes")
        self.assertEqual(tata_facts["industry"].value, "Automotive / automobile manufacturing")
        self.assertIn("Tata Motors", tata_facts["description"].value)

    def test_industry_evidence_excludes_adjacent_cloud_service_copy(self) -> None:
        page = PageData(
            url="https://www.zoho.com/",
            title="Zoho",
            text=(
                "These data centres support secure cloud services for the region.\n"
                "Zoho is a software suite for businesses, covering sales, finance and HR."
            ),
            internal_links=(),
            description=None,
            sections=(),
        )

        fact = extract_profile_facts((page,), company_name="Zoho")["industry"]

        self.assertEqual(fact.value, "Business software / cloud applications")
        self.assertIn("software suite for businesses", fact.evidence_excerpt)
        self.assertNotIn("data centres", fact.evidence_excerpt)

    def test_explicit_vehicle_customer_segment_is_extracted(self) -> None:
        page = PageData(
            url="https://www.tatamotors.com/",
            title="Tata Motors",
            text="Tata Motors provides thousands of all-electric sedans to leading taxi service providers.",
            internal_links=(),
            description=None,
            sections=(),
        )

        facts = extract_profile_facts((page,), company_name="Tata Motors")

        self.assertIn("taxi service providers", facts["target_customer_segments"].value.lower())
        self.assertEqual(facts["target_customer_segments"].evidence_url, page.url)

    def test_business_model_is_not_inferred_from_a_pricing_page_link(self) -> None:
        from app.collectors.website import PageData

        page = PageData(
            url="https://zoho.example/",
            title="Zoho",
            text="Visit our pricing page to check availability in your plan.",
            internal_links=(), description="Business software for organizations.",
            sections=(),
        )
        self.assertNotIn("business_model", extract_profile_facts((page,), company_name="Zoho"))

    def test_meetuniversity_facts_use_field_specific_crawled_evidence(self) -> None:
        about_url = "https://www.meetuniversity.com/about"
        immigration_url = "https://www.meetuniversity.com/immigration"
        contact_url = "https://www.meetuniversity.com/contact"
        ivy_url = "https://www.meetuniversity.com/ivy"
        mission = (
            "At Meet University, we empower students to achieve their dreams of "
            "studying abroad by offering "
            "comprehensive, technology-driven educational guidance. We strive to "
            "simplify the university search, application, and admission process."
        )
        immigration = (
            "At Meet University, our comprehensive immigration guidance services "
            "simplify the process of obtaining visas and permits to study abroad."
        )
        visa_assistance = (
            "Visa Application Assistance: Our immigration specialists provide "
            "step-by-step guidance for selecting a visa category and preparing "
            "the required application documents."
        )
        student_profile = (
            "At Meet University, we help students craft extraordinary profiles that "
            "stand out to Ivy League and other top global universities. We guide "
            "students from Grade 8 onward through academic and extracurricular planning."
        )
        pages = (
            PageData(
                url=about_url,
                title="About Us | Meet University",
                text=f"Our Mission {mission}",
                internal_links=(),
                description=(
                    "At Meet University, we are passionate about making global "
                    "education reachable for every aspiring student."
                ),
                sections=(("Our Mission", mission),),
            ),
            PageData(
                url=immigration_url,
                title="Immigration | Meet University",
                text=f"{immigration} {visa_assistance}",
                internal_links=(),
                description=None,
                sections=(
                    ("Immigration Guidance", immigration),
                    ("1. Visa Application Assistance", visa_assistance),
                ),
            ),
            PageData(
                url=contact_url,
                title="Contact Us | Meet University",
                text=(
                    "Meet University B-4, First Floor, B Block, Sector 63, Noida, "
                    "Uttar Pradesh 201301. Ground Floor, Chromium, Jogeshwari - "
                    "Vikhroli Link Road, Mumbai, Maharashtra 400076."
                ),
                internal_links=(),
                description=None,
                sections=(
                    (
                        "Our Address",
                        "Meet University B-4, First Floor, B Block, Sector 63, Noida, "
                        "Uttar Pradesh 201301",
                    ),
                    (
                        "Our Address",
                        "Ground Floor, Chromium, Jogeshwari - Vikhroli Link Road, "
                        "Mumbai, Maharashtra 400076",
                    ),
                ),
            ),
            PageData(
                url=ivy_url,
                title="Ivy Profile Building | Meet University",
                text=student_profile,
                internal_links=(),
                description=None,
                sections=(
                    ("Comprehensive & Personalized Approach", "A tailored roadmap."),
                ),
            ),
        )

        facts = extract_profile_facts(pages)

        self.assertEqual(
            facts["industry"].value,
            "International education services / study-abroad guidance",
        )
        self.assertIn("educational guidance", facts["industry"].evidence_excerpt.lower())
        self.assertEqual(facts["industry"].evidence_url, about_url)

        services = facts["products_and_services"].value.lower()
        self.assertIn("immigration guidance", services)
        self.assertIn("visa application assistance", services)
        self.assertIn("university search, application, and admission guidance", services)
        self.assertIn("ivy league", services)
        self.assertLess(len(facts["products_and_services"].value), 250)
        self.assertLess(len(facts["products_and_services"].evidence_excerpt), 1000)
        product_evidence = {
            facts["products_and_services"].evidence_url,
            *(item.evidence_url for item in facts["products_and_services"].supporting_evidence),
        }
        self.assertTrue({about_url, immigration_url, ivy_url} <= product_evidence)

        target = facts["target_customer_segments"]
        self.assertIn("students", target.value.lower())
        self.assertIn("grade 8 onward", target.value.lower())
        self.assertLess(len(target.value), 100)
        self.assertEqual(target.evidence_url, about_url)
        self.assertTrue(any(item.evidence_url == ivy_url for item in target.supporting_evidence))

        geography = facts["geographic_presence"]
        self.assertIn("noida", geography.value.lower())
        self.assertIn("mumbai", geography.value.lower())
        self.assertEqual(geography.evidence_url, contact_url)
        self.assertNotIn("business_model", facts)

    def test_unrelated_descriptions_do_not_verify_industry_or_geography(self) -> None:
        page = PageData(
            url="https://example.org/about",
            title="About",
            text="We have a global network and support many customers.",
            internal_links=(),
            description="A company with a global presence and excellent service.",
            sections=(
                ("Global Network & Resources", "Access to internships and mentorship."),
                ("Immigration Guidance", "We help customers travel for new opportunities."),
            ),
        )

        facts = extract_profile_facts((page,))

        self.assertNotIn("industry", facts)
        self.assertNotIn("geographic_presence", facts)


if __name__ == "__main__":
    unittest.main()
