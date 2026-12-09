"""State for a structured company interview."""

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CompanyInterview(Base):
    __tablename__ = "company_interviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="in_progress")
    current_question_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_sequence_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    pending_follow_up_key: Mapped[str | None] = mapped_column(String(120))
    pending_follow_up_question: Mapped[str | None] = mapped_column(Text)
    pending_follow_up_for_response_id: Mapped[int | None] = mapped_column(
        ForeignKey("interview_responses.id", ondelete="SET NULL")
    )
    question_set_json: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc), nullable=False,
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    company: Mapped["Company"] = relationship(back_populates="interviews")
    responses: Mapped[list["InterviewResponse"]] = relationship(
        back_populates="interview",
        cascade="all, delete-orphan",
        foreign_keys="InterviewResponse.interview_id",
        order_by="InterviewResponse.sequence_number",
    )
