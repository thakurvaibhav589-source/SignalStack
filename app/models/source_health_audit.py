"""Append-only per-source outcomes from monthly health audits."""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class SourceHealthAudit(Base):
    __tablename__ = "source_health_audits"
    __table_args__ = (
        CheckConstraint(
            "availability_status IN ('available', 'unavailable', 'blocked', 'challenge', 'error')",
            name="ck_source_health_audits_availability",
        ),
        CheckConstraint(
            "robots_access_status IN ('allowed', 'disallowed', 'unavailable', 'not_checked')",
            name="ck_source_health_audits_robots_status",
        ),
        CheckConstraint(
            "consecutive_failure_count >= 0",
            name="ck_source_health_audits_failure_count",
        ),
        Index("ix_source_health_source_audited", "source_id", "audited_at"),
        Index("ix_source_health_company_audited", "company_id", "audited_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("intelligence_sources.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    audited_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    availability_status: Mapped[str] = mapped_column(String(16), nullable=False)
    http_status_code: Mapped[int | None] = mapped_column(Integer)
    robots_access_status: Mapped[str] = mapped_column(String(16), nullable=False)
    error_details: Mapped[str | None] = mapped_column(Text)
    consecutive_failure_count: Mapped[int] = mapped_column(Integer, nullable=False)
    last_successful_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    company: Mapped["Company"] = relationship(back_populates="source_health_audits")
    source: Mapped["IntelligenceSource"] = relationship(back_populates="health_audits")
