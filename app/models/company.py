"""Company profile model."""

from datetime import datetime, timezone

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    website: Mapped[str | None] = mapped_column(String(2048))
    industry: Mapped[str | None] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    business_context: Mapped[str | None] = mapped_column(Text)
    products_and_services: Mapped[str | None] = mapped_column(Text)
    target_customers: Mapped[str | None] = mapped_column(Text)
    geographic_presence: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    interview_responses: Mapped[list["InterviewResponse"]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )
    interviews: Mapped[list["CompanyInterview"]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )
    intelligence_sources: Mapped[list["IntelligenceSource"]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )
    intelligence_records: Mapped[list["IntelligenceRecord"]] = relationship(
        back_populates="company",
        foreign_keys="IntelligenceRecord.company_id",
        cascade="all, delete-orphan",
    )
    profile_facts: Mapped[list["CompanyProfileFact"]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )
    executive_briefs: Mapped[list["ExecutiveBrief"]] = relationship(
        back_populates="company", cascade="all, delete-orphan",
        order_by="ExecutiveBrief.generated_at.desc()",
    )
    monitoring_runs: Mapped[list["IntelligenceMonitoringRun"]] = relationship(
        back_populates="company", cascade="all, delete-orphan",
        order_by="IntelligenceMonitoringRun.started_at.desc()",
    )
    source_health_audits: Mapped[list["SourceHealthAudit"]] = relationship(
        back_populates="company", cascade="all, delete-orphan",
        order_by="SourceHealthAudit.audited_at.desc()",
    )
    source_portfolio_audits: Mapped[list["SourcePortfolioAudit"]] = relationship(
        back_populates="company", cascade="all, delete-orphan",
        order_by="SourcePortfolioAudit.audited_at.desc()",
    )
    competitor_profiles: Mapped[list["CompetitorProfile"]] = relationship(
        back_populates="company", cascade="all, delete-orphan",
        order_by="CompetitorProfile.name",
    )
    context_assessments: Mapped[list["CompanyContextAssessment"]] = relationship(
        back_populates="company", cascade="all, delete-orphan",
        order_by="CompanyContextAssessment.assessed_at.desc()",
    )
