"""Additional evidence sources supporting a multi-source profile fact."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CompanyProfileFactEvidence(Base):
    __tablename__ = "company_profile_fact_evidence"

    id: Mapped[int] = mapped_column(primary_key=True)
    fact_id: Mapped[int] = mapped_column(
        ForeignKey("company_profile_facts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    evidence_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    evidence_excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    fact: Mapped["CompanyProfileFact"] = relationship(back_populates="supporting_evidence")
