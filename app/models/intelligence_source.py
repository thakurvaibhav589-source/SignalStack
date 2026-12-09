"""Configured source of company intelligence."""

from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class IntelligenceSource(Base):
    __tablename__ = "intelligence_sources"
    __table_args__ = (
        CheckConstraint(
            "category IN ('customers', 'competitors', 'market', 'internal')",
            name="ck_intelligence_sources_category",
        ),
        CheckConstraint(
            "status IN ('pending_review', 'approved', 'rejected')",
            name="ck_intelligence_sources_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    source_type: Mapped[str] = mapped_column(
        String(48), nullable=False, default="unspecified", server_default=text("'unspecified'")
    )
    access_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unknown", server_default=text("'unknown'")
    )
    access_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(Text)
    credibility: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending_review",
        server_default=text("'pending_review'"),
    )
    # Kept for compatibility; source lifecycle status is authoritative.
    is_active: Mapped[bool] = mapped_column(
        default=False, server_default=text("0"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    company: Mapped["Company"] = relationship(back_populates="intelligence_sources")
    intelligence_records: Mapped[list["IntelligenceRecord"]] = relationship(
        back_populates="source", cascade="all, delete-orphan"
    )
    monitoring_results: Mapped[list["IntelligenceMonitoringSourceResult"]] = relationship(
        back_populates="source"
    )
    health_audits: Mapped[list["SourceHealthAudit"]] = relationship(
        back_populates="source", order_by="SourceHealthAudit.audited_at.desc()"
    )
