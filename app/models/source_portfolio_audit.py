"""Append-only reports from the monthly Signal Stack source portfolio audit."""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class SourcePortfolioAudit(Base):
    __tablename__ = "source_portfolio_audits"
    __table_args__ = (
        CheckConstraint(
            "status IN ('completed', 'partial', 'failed')",
            name="ck_source_portfolio_audits_status",
        ),
        Index("ix_source_portfolio_company_audited", "company_id", "audited_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    audited_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    sources_reviewed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicates_found: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    inactive_sources: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unhealthy_sources: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    relevance_review_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_sources_since_previous: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    report: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    errors: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    company: Mapped["Company"] = relationship(back_populates="source_portfolio_audits")
