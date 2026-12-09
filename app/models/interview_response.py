"""Company interview response model."""

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class InterviewResponse(Base):
    __tablename__ = "interview_responses"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    interview_id: Mapped[int | None] = mapped_column(
        ForeignKey("company_interviews.id", ondelete="CASCADE"), index=True
    )
    question_key: Mapped[str | None] = mapped_column(String(100))
    question_order: Mapped[int | None] = mapped_column(Integer)
    sequence_number: Mapped[int | None] = mapped_column(Integer)
    response_type: Mapped[str] = mapped_column(String(16), nullable=False, default="legacy")
    response_status: Mapped[str] = mapped_column(String(16), nullable=False, default="answered")
    parent_response_id: Mapped[int | None] = mapped_column(
        ForeignKey("interview_responses.id", ondelete="SET NULL")
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    company: Mapped["Company"] = relationship(back_populates="interview_responses")
    interview: Mapped["CompanyInterview | None"] = relationship(
        back_populates="responses", foreign_keys=[interview_id]
    )
    parent_response: Mapped["InterviewResponse | None"] = relationship(
        remote_side="InterviewResponse.id", back_populates="follow_up_responses"
    )
    follow_up_responses: Mapped[list["InterviewResponse"]] = relationship(
        back_populates="parent_response"
    )
    history: Mapped[list["InterviewResponseHistory"]] = relationship(
        back_populates="response", cascade="all, delete-orphan", order_by="InterviewResponseHistory.id"
    )
