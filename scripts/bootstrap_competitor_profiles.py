"""Create reviewable competitor profiles from existing company-scoped sources.

This command performs no network requests. It uses only saved competitor source
URLs and collected evidence. Fields without a suitable excerpt remain empty.
New profiles stay in `needs_review`; they do not change source approval status.
"""

from __future__ import annotations

import re
from sqlalchemy import select

from app.db.session import SessionLocal
from app.models import Company, CompetitorProfile, IntelligenceRecord, IntelligenceSource
from app.services.competitor_profiles import create_competitor


FACT_FIELDS = {
    "products_and_services": re.compile(
        r"\b(?:CRM|software|platform|application|admissions?|counsel(?:l)?ing|"
        r"guidance|trucks?|buses|vehicles?|SUVs?|sedans?|cars?)\b", re.I
    ),
    "target_customers": re.compile(
        r"\b(?:students?|business(?:es)?|customers?|fleet operators?|"
        r"transit agencies|international applicants?)\b", re.I
    ),
}


def _sentences(content: str) -> list[str]:
    return [
        " ".join(part.split()).strip()
        for part in re.split(r"(?<=[.!?])\s+|[\r\n]+", content or "")
        if len(" ".join(part.split()).strip()) >= 30
    ]


def _evidence_value(
    field: str,
    records: list[IntelligenceRecord],
    source: IntelligenceSource,
) -> tuple[str | None, list[dict]]:
    pattern = FACT_FIELDS[field]
    for record in reversed(records):
        for sentence in _sentences(record.content):
            if pattern.search(sentence):
                excerpt = sentence[:1000]
                value = excerpt[:1000]
                return value, [{
                    "field_name": field,
                    "url": record.evidence_url,
                    "excerpt": excerpt,
                    "evidence_type": "official_company",
                }]
    return None, []


def _relationship(reason: str) -> str:
    text = (reason or "").casefold()
    if "substitute" in text or "alternative" in text:
        return "substitute"
    if "indirect" in text or "adjacent" in text:
        return "indirect"
    if "compet" in text or "overlap" in text:
        return "direct"
    return "unknown"


def bootstrap() -> dict[str, int]:
    session = SessionLocal()
    created: dict[str, int] = {}
    try:
        companies = session.scalars(select(Company).order_by(Company.id)).all()
        for company in companies:
            sources = session.scalars(select(IntelligenceSource).where(
                IntelligenceSource.company_id == company.id,
                IntelligenceSource.category == "competitors",
            ).order_by(IntelligenceSource.id)).all()
            count = 0
            for source in sources:
                normalized = (source.url.split("//")[-1].split("/")[0]
                              .casefold().removeprefix("www."))
                existing = session.scalars(select(CompetitorProfile).where(
                    CompetitorProfile.company_id == company.id
                )).all()
                if any(item.official_website.split("//")[-1].split("/")[0]
                       .casefold().removeprefix("www.") == normalized for item in existing):
                    continue
                records = session.scalars(select(IntelligenceRecord).where(
                    IntelligenceRecord.company_id == company.id,
                    IntelligenceRecord.source_id == source.id,
                ).order_by(IntelligenceRecord.id)).all()
                products, product_evidence = _evidence_value("products_and_services", records, source)
                customers, customer_evidence = _evidence_value("target_customers", records, source)
                evidence = product_evidence + customer_evidence
                profile = create_competitor(session, company.id, {
                    "source_id": source.id,
                    "name": source.name,
                    "official_website": source.url,
                    "products_and_services": products,
                    "target_customers": customers,
                    "relationship_type": _relationship(source.reason or ""),
                    "relevance_reason": source.reason or (
                        "This source was already categorized under competitors; human review is required."
                    ),
                    "evidence": evidence,
                    "review_status": "needs_review",
                    "researched_at": max((record.discovered_at for record in records), default=None),
                })
                session.flush()
                count += 1
            session.commit()
            created[company.name] = count
        return created
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


if __name__ == "__main__":
    print(bootstrap())
