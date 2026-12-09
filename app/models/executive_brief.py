"""Persisted executive briefs and their immutable intelligence record references."""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, JSON, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ExecutiveBrief(Base):
    __tablename__ = "executive_briefs"
    __table_args__ = (
        Index("ix_executive_briefs_company_generated", "company_id", "generated_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reporting_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reporting_period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)

    company: Mapped["Company"] = relationship(back_populates="executive_briefs")
    record_references: Mapped[list["ExecutiveBriefRecordReference"]] = relationship(
        back_populates="brief", cascade="all, delete-orphan"
    )


class ExecutiveBriefRecordReference(Base):
    __tablename__ = "executive_brief_record_references"
    __table_args__ = (
        UniqueConstraint("brief_id", "record_id", name="uq_brief_record_reference"),
        Index("ix_brief_record_references_record", "record_id"),
    )

    brief_id: Mapped[int] = mapped_column(
        ForeignKey("executive_briefs.id", ondelete="CASCADE"), primary_key=True
    )
    record_id: Mapped[int] = mapped_column(
        ForeignKey("intelligence_records.id", ondelete="RESTRICT"), primary_key=True
    )

    brief: Mapped[ExecutiveBrief] = relationship(back_populates="record_references")
    record: Mapped["IntelligenceRecord"] = relationship()
