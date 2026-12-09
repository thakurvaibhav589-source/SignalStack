"""Company-scoped competitor CRUD with field-level evidence and version history."""

from datetime import datetime, timezone
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Company, CompetitorProfile, CompetitorProfileHistory, IntelligenceSource
from app.services.source_management import CompanyMissingError


class CompetitorProfileMissingError(Exception):
    """No matching competitor profile belongs to the requested company."""


class CompetitorProfileDuplicateError(Exception):
    """A competitor with the same normalized website is already tracked."""


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").casefold().removeprefix("www.")


def _snapshot(profile: CompetitorProfile) -> dict:
    return {
        key: getattr(profile, key)
        for key in (
            "source_id", "name", "official_website", "industry", "products_and_services",
            "target_customers", "geographic_presence", "positioning", "competitive_strengths",
            "potential_weaknesses", "business_area", "relationship_type", "relevance_reason",
            "verification_status", "evidence", "review_status", "researched_at",
        )
    } | {"researched_at": profile.researched_at.isoformat() if profile.researched_at else None}


def _verify_profile_claims(values: dict) -> str:
    evidence_fields = {item.get("field_name") for item in values.get("evidence", [])}
    claimed_fields = [
        field for field in (
            "industry", "products_and_services", "target_customers", "geographic_presence",
            "positioning", "competitive_strengths", "potential_weaknesses", "business_area",
        ) if values.get(field)
    ]
    unsupported = [field for field in claimed_fields if field not in evidence_fields]
    if unsupported:
        raise ValueError("Evidence is required for populated profile fields: " + ", ".join(unsupported))
    return "verified" if claimed_fields else "unverified"


def list_competitors(session: Session, company_id: int) -> list[CompetitorProfile]:
    if session.get(Company, company_id) is None:
        raise CompanyMissingError
    return list(session.scalars(
        select(CompetitorProfile)
        .options(selectinload(CompetitorProfile.history))
        .where(CompetitorProfile.company_id == company_id)
        .order_by(CompetitorProfile.name, CompetitorProfile.id)
    ).all())


def get_competitor(
    session: Session, company_id: int, profile_id: int
) -> CompetitorProfile:
    profile = session.scalar(
        select(CompetitorProfile)
        .options(selectinload(CompetitorProfile.history))
        .where(CompetitorProfile.company_id == company_id, CompetitorProfile.id == profile_id)
    )
    if profile is None:
        raise CompetitorProfileMissingError
    return profile


def _validate_source(session: Session, company_id: int, source_id: int | None) -> None:
    if source_id is None:
        return
    source = session.get(IntelligenceSource, source_id)
    if source is None or source.company_id != company_id:
        raise ValueError("source_id must belong to the requested company.")
    if source.category != "competitors":
        raise ValueError("A competitor profile can only link to a competitor-category source.")


def create_competitor(
    session: Session, company_id: int, values: dict
) -> CompetitorProfile:
    if session.get(Company, company_id) is None:
        raise CompanyMissingError
    values = dict(values)
    values["official_website"] = str(values["official_website"])
    values["name"] = values["name"].strip()
    values["evidence"] = [
        {**item, "url": str(item["url"])} for item in values.get("evidence", [])
    ]
    _validate_source(session, company_id, values.get("source_id"))
    normalized_host = _host(values["official_website"])
    existing = session.scalars(
        select(CompetitorProfile).where(CompetitorProfile.company_id == company_id)
    ).all()
    if any(_host(item.official_website) == normalized_host for item in existing):
        raise CompetitorProfileDuplicateError
    values["verification_status"] = _verify_profile_claims(values)
    profile = CompetitorProfile(company_id=company_id, **values)
    session.add(profile)
    session.flush()
    session.add(CompetitorProfileHistory(
        competitor_profile_id=profile.id,
        change_type="created",
        snapshot=_snapshot(profile),
    ))
    return profile


def update_competitor(
    session: Session, profile: CompetitorProfile, updates: dict
) -> CompetitorProfile:
    updates = dict(updates)
    if "official_website" in updates and updates["official_website"] is not None:
        updates["official_website"] = str(updates["official_website"])
        normalized_host = _host(updates["official_website"])
        peers = session.scalars(select(CompetitorProfile).where(
            CompetitorProfile.company_id == profile.company_id,
            CompetitorProfile.id != profile.id,
        )).all()
        if any(_host(item.official_website) == normalized_host for item in peers):
            raise CompetitorProfileDuplicateError
    if "evidence" in updates and updates["evidence"] is not None:
        updates["evidence"] = [
            {**item, "url": str(item["url"])} for item in updates["evidence"]
        ]
    if "source_id" in updates:
        _validate_source(session, profile.company_id, updates["source_id"])

    before = _snapshot(profile)
    merged = dict(before)
    merged.update(updates)
    merged["verification_status"] = _verify_profile_claims(merged)
    for key, value in updates.items():
        setattr(profile, key, value)
    profile.verification_status = merged["verification_status"]
    profile.updated_at = datetime.now(timezone.utc)
    session.add(CompetitorProfileHistory(
        competitor_profile_id=profile.id,
        change_type="updated",
        snapshot=before,
    ))
    session.flush()
    session.expire(profile, ["history"])
    return profile
