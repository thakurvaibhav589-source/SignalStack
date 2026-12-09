"""Public response contract for append-only context change reviews."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class CompanyContextAssessmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    company_id: int
    assessed_at: datetime
    trigger: str
    status: str
    previous_context: dict
    current_context: dict
    report: dict
