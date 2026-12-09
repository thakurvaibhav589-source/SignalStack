"""Persistent collection-run and per-source monitoring history."""

from datetime import datetime
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class IntelligenceMonitoringRun(Base):
    __tablename__ = "intelligence_monitoring_runs"
    __table_args__ = (
        CheckConstraint(
            "run_type IN ('manual', 'weekly', 'monthly_audit')",
            name="ck_intelligence_monitoring_runs_type",
        ),
        CheckConstraint(
            "status IN ('running', 'completed', 'partial', 'failed')",
            name="ck_intelligence_monitoring_runs_status",
        ),
        Index("ix_monitoring_runs_company_started", "company_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_type: Mapped[str] = mapped_column(String(24), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="running", server_default=text("'running'")
    )
    sources_checked: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    pages_collected: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    new_records_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    duplicates_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    company: Mapped["Company"] = relationship(back_populates="monitoring_runs")
    source_results: Mapped[list["IntelligenceMonitoringSourceResult"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="IntelligenceMonitoringSourceResult.id"
    )


class IntelligenceMonitoringSourceResult(Base):
    __tablename__ = "intelligence_monitoring_source_results"
    __table_args__ = (
        CheckConstraint(
            "status IN ('completed', 'partial', 'failed')",
            name="ck_intelligence_monitoring_source_results_status",
        ),
        Index("ix_monitoring_source_results_run", "monitoring_run_id"),
        Index("ix_monitoring_source_results_source", "source_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    monitoring_run_id: Mapped[int] = mapped_column(
        ForeignKey("intelligence_monitoring_runs.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("intelligence_sources.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    pages_checked: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    new_records_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    details: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    run: Mapped[IntelligenceMonitoringRun] = relationship(back_populates="source_results")
    source: Mapped["IntelligenceSource"] = relationship(back_populates="monitoring_results")
