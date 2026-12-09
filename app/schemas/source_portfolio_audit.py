"""Response contract for append-only source portfolio audit history."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class SourcePortfolioAuditRead(BaseModel):
    id: int
    company_id: int
    audited_at: datetime
    status: str
    sources_reviewed: int
    duplicates_found: int
    inactive_sources: int
    unhealthy_sources: int
    relevance_review_count: int
    new_sources_since_previous: int
    report: dict
    errors: list[str]

    model_config = ConfigDict(from_attributes=True)
