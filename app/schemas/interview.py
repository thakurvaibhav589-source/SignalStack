"""Request and response contracts for company interviews."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class InterviewAnswerSubmit(BaseModel):
    answer: str | None = Field(default=None, max_length=10000)
    skip: bool = False
    request_follow_up: bool = False

    @model_validator(mode="after")
    def validate_answer_choice(self):
        normalized = self.answer.strip() if self.answer else ""
        if self.skip:
            if normalized:
                raise ValueError("Provide either an answer or skip the question, not both.")
            if self.request_follow_up:
                raise ValueError("A skipped question cannot request a follow-up.")
        elif not normalized:
            raise ValueError("An answer is required unless the question is skipped.")
        self.answer = normalized or None
        return self


class InterviewAnswerEdit(BaseModel):
    answer: str | None = Field(default=None, max_length=10000)
    skip: bool = False

    @model_validator(mode="after")
    def validate_answer_choice(self):
        normalized = self.answer.strip() if self.answer else ""
        if self.skip:
            if normalized:
                raise ValueError("Provide either an answer or skip the question, not both.")
        elif not normalized:
            raise ValueError("An answer is required unless the question is skipped.")
        self.answer = normalized or None
        return self


class InterviewQuestionRead(BaseModel):
    key: str
    prompt: str
    order: int
    type: Literal["base", "follow_up"]
    confidential: bool = False


class InterviewResponseHistoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    answer: str
    response_status: str
    archived_at: datetime


class InterviewResponseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    question_key: str | None
    question_order: int | None
    sequence_number: int | None
    response_type: str
    response_status: str
    parent_response_id: int | None
    question: str
    answer: str
    created_at: datetime
    history: list[InterviewResponseHistoryRead] = Field(default_factory=list)


class InterviewProgressRead(BaseModel):
    completed_questions: int
    total_questions: int = 10
    answered_questions: int
    skipped_questions: int
    confidential_questions: int
    unknown_questions: int
    follow_up_count: int
    percent_complete: int


class InterviewRead(BaseModel):
    id: int
    company_id: int
    status: Literal["in_progress", "completed"]
    progress: InterviewProgressRead
    current_question: InterviewQuestionRead | None
    responses: list[InterviewResponseRead]
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class InterviewCreatedRead(InterviewRead):
    pass
