"""Append-only impact assessments created when company context changes."""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, JSON, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CompanyContextAssessment(Base):
    __tablename__ = "company_context_assessments"
    __table_args__ = (
        CheckConstraint("status IN ('completed', 'failed')", name="ck_context_assessment_status"),
        Index("ix_context_assessment_company_date", "company_id", "assessed_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    assessed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="completed")
    previous_context: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    current_context: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    report: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)

    company: Mapped["Company"] = relationship(back_populates="context_assessments")
