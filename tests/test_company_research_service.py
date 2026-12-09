"""Integration tests for company research persistence using an isolated DB."""

import unittest
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.collectors.website import PageData, WebsiteResearchResult
from app.db.base import Base
from app.models import Company, CompanyProfileFact
from app.services.company_research import research_company


class CompanyResearchServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine)

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()

    def test_old_cta_fact_is_downgraded_without_losing_history(self) -> None:
        company = Company(
            name="MeetUniversity",
            website="https://www.meetuniversity.com/",
        )
        self.session.add(company)
        self.session.flush()

        historical_fact = CompanyProfileFact(
            company_id=company.id,
            field_name="products_and_services",
            status="verified",
            value="Get Started",
            evidence_url="https://www.meetuniversity.com/about",
            evidence_excerpt="Get Started",
        )
        self.session.add(historical_fact)
        self.session.commit()
        historical_id = historical_fact.id

        collected = WebsiteResearchResult(
            pages=(
                PageData(
                    url="https://www.meetuniversity.com/",
                    title="Meet University",
                    text="Public page text with no labeled products or services.",
                    internal_links=(),
                    description=None,
                    sections=(),
                ),
            ),
            warnings=(),
        )
        with patch(
            "app.services.company_research.research_website",
            return_value=collected,
        ) as collector:
            _result, facts = research_company(self.session, company, max_pages=8)

        collector.assert_called_once_with(company.website, max_pages=8)
        stored_fact = self.session.scalar(
            select(CompanyProfileFact).where(CompanyProfileFact.id == historical_id)
        )
        self.assertIsNotNone(stored_fact)
        self.assertEqual(stored_fact.status, "unverified")
        self.assertIsNone(stored_fact.value)
        self.assertIsNone(stored_fact.evidence_url)
        self.assertIsNone(stored_fact.evidence_excerpt)
        self.assertIn(stored_fact, facts)
        self.assertEqual(len(stored_fact.history), 1)
        history = stored_fact.history[0]
        self.assertEqual(history.value, "Get Started")
        self.assertEqual(
            history.evidence_url, "https://www.meetuniversity.com/about"
        )
        self.assertEqual(history.evidence_excerpt, "Get Started")

        current_detail_facts = {
            fact.field_name: fact for fact in self.session.scalars(
                select(CompanyProfileFact).where(CompanyProfileFact.company_id == company.id)
            )
        }
        self.assertEqual(current_detail_facts["products_and_services"].status, "unverified")
        self.assertTrue(
            all(
                fact.status == "unverified"
                for field_name, fact in current_detail_facts.items()
                if field_name != "products_and_services"
            )
        )

    def test_research_persists_supported_fields_and_archives_replaced_values(self) -> None:
        company = Company(
            name="MeetUniversity",
            website="https://www.meetuniversity.com/",
            industry="Our Mission: we help students study abroad.",
        )
        self.session.add(company)
        self.session.flush()
        stale = {
            "products_and_services": (
                "unverified",
                "A large duplicated products dump that is now unsupported.",
                "https://www.meetuniversity.com/old-products",
            ),
            "geographic_presence": (
                "verified",
                "Immigration guidance helps students obtain visas and permits overseas.",
                "https://www.meetuniversity.com/immigration",
            ),
            "industry": (
                "unverified",
                "Our Mission: we help students study abroad.",
                "https://www.meetuniversity.com/about",
            ),
        }
        stale_facts = {}
        for field_name, (status, value, evidence_url) in stale.items():
            fact = CompanyProfileFact(
                company_id=company.id,
                field_name=field_name,
                status=status,
                value=value,
                evidence_url=evidence_url,
                evidence_excerpt=value,
            )
            self.session.add(fact)
            stale_facts[field_name] = fact
        self.session.commit()

        pages = (
            PageData(
                url="https://www.meetuniversity.com/about",
                title="About",
                text=(
                    "At Meet University, we provide overseas education guidance to "
                    "students planning to study abroad. We help students from Grade 8 "
                    "onward and simplify university search, application, and admission."
                ),
                internal_links=(),
                description=None,
                sections=(
                    (
                        "Our Mission",
                        "At Meet University, we provide overseas education guidance to "
                        "students planning to study abroad. We help students from Grade 8 "
                        "onward and simplify university search, application, and admission.",
                    ),
                ),
            ),
            PageData(
                url="https://www.meetuniversity.com/immigration",
                title="Immigration Guidance",
                text=(
                    "At Meet University we provide immigration guidance and visa "
                    "application assistance to students."
                ),
                internal_links=(),
                description=None,
                sections=(
                    (
                        "Immigration Guidance",
                        "At Meet University we provide immigration guidance and visa "
                        "application assistance to students.",
                    ),
                ),
            ),
            PageData(
                url="https://www.meetuniversity.com/ivy",
                title="Ivy Profile Building",
                text="At Meet University, we help students build profiles for Ivy League admissions.",
                internal_links=(),
                description=None,
                sections=(
                    (
                        "Ivy League Profile Building",
                        "At Meet University, we help students build profiles for Ivy League admissions.",
                    ),
                ),
            ),
            PageData(
                url="https://www.meetuniversity.com/contact",
                title="Contact",
                text="Meet University, Sector 63, Noida, India 201301.",
                internal_links=(),
                description=None,
                sections=(
                    (
                        "Our Address",
                        "Meet University, Sector 63, Noida, India 201301.",
                    ),
                ),
            ),
        )
        collected = WebsiteResearchResult(pages=pages, warnings=())
        with patch(
            "app.services.company_research.research_website",
            return_value=collected,
        ):
            _result, facts = research_company(self.session, company, max_pages=8)

        current = {fact.field_name: fact for fact in facts}
        self.assertEqual(
            current["industry"].value,
            "International education services / study-abroad guidance",
        )
        self.assertEqual(company.industry, current["industry"].value)
        self.assertIn("Grade 8", current["target_customer_segments"].value)
        products = current["products_and_services"]
        self.assertEqual(company.products_and_services, products.value)
        self.assertIn("Immigration guidance", products.value)
        self.assertIn("Visa application assistance", products.value)
        self.assertIn("University search, application, and admission guidance", products.value)
        self.assertIn("Ivy League profile building", products.value)
        self.assertLess(len(products.value), 250)
        self.assertEqual(current["geographic_presence"].status, "verified")
        self.assertIn("Noida", current["geographic_presence"].value)
        self.assertNotIn("Immigration guidance helps students", current["geographic_presence"].value)
        self.assertEqual(current["business_model"].status, "unverified")
        self.assertIsNone(current["business_model"].value)
        for field_name in stale:
            history = stale_facts[field_name].history
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0].value, stale[field_name][1])
            self.assertEqual(history[0].evidence_url, stale[field_name][2])


if __name__ == "__main__":
    unittest.main()
