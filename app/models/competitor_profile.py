"""Evidence-backed competitor and substitute profiles scoped to one company."""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class CompetitorProfile(Base):
    __tablename__ = "competitor_profiles"
    __table_args__ = (
        CheckConstraint(
            "relationship_type IN ('direct', 'indirect', 'substitute', 'unknown')",
            name="ck_competitor_profiles_relationship_type",
        ),
        CheckConstraint(
            "verification_status IN ('verified', 'inference', 'unverified')",
            name="ck_competitor_profiles_verification_status",
        ),
        CheckConstraint(
            "review_status IN ('needs_review', 'reviewed', 'inactive')",
            name="ck_competitor_profiles_review_status",
        ),
        Index("ix_competitor_profiles_company_name", "company_id", "name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("intelligence_sources.id", ondelete="SET NULL"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    official_website: Mapped[str] = mapped_column(String(2048), nullable=False)
    industry: Mapped[str | None] = mapped_column(Text)
    products_and_services: Mapped[str | None] = mapped_column(Text)
    target_customers: Mapped[str | None] = mapped_column(Text)
    geographic_presence: Mapped[str | None] = mapped_column(Text)
    positioning: Mapped[str | None] = mapped_column(Text)
    competitive_strengths: Mapped[str | None] = mapped_column(Text)
    potential_weaknesses: Mapped[str | None] = mapped_column(Text)
    business_area: Mapped[str | None] = mapped_column(String(255))
    relationship_type: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    relevance_reason: Mapped[str] = mapped_column(Text, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unverified")
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    review_status: Mapped[str] = mapped_column(String(16), nullable=False, default="needs_review")
    researched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    company: Mapped["Company"] = relationship(back_populates="competitor_profiles")
    source: Mapped["IntelligenceSource | None"] = relationship()
    history: Mapped[list["CompetitorProfileHistory"]] = relationship(
        back_populates="profile", cascade="all, delete-orphan", order_by="CompetitorProfileHistory.id"
    )


class CompetitorProfileHistory(Base):
    __tablename__ = "competitor_profile_history"
    __table_args__ = (Index("ix_competitor_history_profile", "competitor_profile_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    competitor_profile_id: Mapped[int] = mapped_column(
        ForeignKey("competitor_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    change_type: Mapped[str] = mapped_column(String(16), nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)

    profile: Mapped[CompetitorProfile] = relationship(back_populates="history")
