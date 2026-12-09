"""Evidence-backed profile fields extracted from a company's public website."""

from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


PROFILE_FIELDS = (
    "description",
    "products_and_services",
    "industry",
    "business_model",
    "target_customer_segments",
    "geographic_presence",
)
FACT_STATUSES = ("verified", "inference", "unverified")


class CompanyProfileFact(Base):
    __tablename__ = "company_profile_facts"
    __table_args__ = (
        UniqueConstraint("company_id", "field_name", name="uq_company_profile_fact_field"),
        CheckConstraint(
            "field_name IN ('description', 'products_and_services', 'industry', "
            "'business_model', 'target_customer_segments', 'geographic_presence')",
            name="ck_company_profile_fact_field",
        ),
        CheckConstraint(
            "status IN ('verified', 'inference', 'unverified')",
            name="ck_company_profile_fact_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    field_name: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    value: Mapped[str | None] = mapped_column(Text)
    evidence_url: Mapped[str | None] = mapped_column(String(2048))
    evidence_excerpt: Mapped[str | None] = mapped_column(Text)
    researched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    company: Mapped["Company"] = relationship(back_populates="profile_facts")
    history: Mapped[list["CompanyProfileFactHistory"]] = relationship(
        back_populates="fact",
        cascade="all, delete-orphan",
        order_by="CompanyProfileFactHistory.archived_at",
    )
    supporting_evidence: Mapped[list["CompanyProfileFactEvidence"]] = relationship(
        back_populates="fact",
        cascade="all, delete-orphan",
        order_by="CompanyProfileFactEvidence.id",
    )
