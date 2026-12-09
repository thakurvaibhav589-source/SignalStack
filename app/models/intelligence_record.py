"""Evidence-backed intelligence item model."""

from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class IntelligenceRecord(Base):
    __tablename__ = "intelligence_records"
    __table_args__ = (
        CheckConstraint(
            "intelligence_classification IN ('opportunity', 'threat', 'neutral', 'unknown')",
            name="ck_intelligence_records_classification",
        ),
        CheckConstraint(
            "strategic_relevance_score IS NULL OR strategic_relevance_score BETWEEN 0 AND 100",
            name="ck_intelligence_records_strategic_relevance",
        ),
        CheckConstraint(
            "business_impact_level IN ('low', 'medium', 'high', 'unknown')",
            name="ck_intelligence_records_business_impact",
        ),
        CheckConstraint(
            "urgency_level IN ('low', 'medium', 'high', 'unknown')",
            name="ck_intelligence_records_urgency",
        ),
        CheckConstraint(
            "evidence_strength IN ('weak', 'moderate', 'strong', 'unknown')",
            name="ck_intelligence_records_evidence_strength",
        ),
        CheckConstraint(
            "information_type IN ('baseline', 'development', 'unknown')",
            name="ck_intelligence_records_information_type",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("intelligence_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    relevance_score: Mapped[float | None] = mapped_column(Float)
    impact_level: Mapped[str | None] = mapped_column(String(64))
    verification_status: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    intelligence_classification: Mapped[str] = mapped_column(
        String(16), nullable=False, default="unknown", server_default=text("'unknown'")
    )
    strategic_relevance_score: Mapped[int | None] = mapped_column(Integer)
    business_impact_level: Mapped[str] = mapped_column(
        String(16), nullable=False, default="unknown", server_default=text("'unknown'")
    )
    urgency_level: Mapped[str] = mapped_column(
        String(16), nullable=False, default="unknown", server_default=text("'unknown'")
    )
    evidence_strength: Mapped[str] = mapped_column(
        String(16), nullable=False, default="unknown", server_default=text("'unknown'")
    )
    information_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="unknown", server_default=text("'unknown'")
    )
    analysis_explanation: Mapped[str | None] = mapped_column(Text)
    analysis_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    novelty_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unknown", server_default=text("'unknown'")
    )
    event_summary: Mapped[str | None] = mapped_column(Text)
    business_area: Mapped[str | None] = mapped_column(String(255))
    recency_score: Mapped[int | None] = mapped_column(Integer)
    recommended_action: Mapped[str | None] = mapped_column(Text)

    company: Mapped["Company"] = relationship(
        back_populates="intelligence_records", foreign_keys=[company_id]
    )
    source: Mapped["IntelligenceSource"] = relationship(back_populates="intelligence_records")
