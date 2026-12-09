"""Read schemas for current source health and audit history."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


AvailabilityStatus = Literal[
    "available", "unavailable", "blocked", "challenge", "error"
]
RobotsAccessStatus = Literal["allowed", "disallowed", "unavailable", "not_checked"]


class SourceHealthRead(BaseModel):
    source_id: int
    source_name: str
    url: str
    source_status: str
    audited_at: datetime | None
    availability_status: AvailabilityStatus | None
    http_status_code: int | None
    robots_access_status: RobotsAccessStatus | None
    error_details: str | None
    consecutive_failure_count: int | None
    last_successful_check_at: datetime | None


class SourceHealthHistoryRead(BaseModel):
    id: int
    company_id: int
    source_id: int
    audited_at: datetime
    availability_status: AvailabilityStatus
    http_status_code: int | None
    robots_access_status: RobotsAccessStatus
    error_details: str | None
    consecutive_failure_count: int
    last_successful_check_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class SourceHealthAuditResultRead(BaseModel):
    audit_id: int
    source_id: int
    source_name: str
    audited_at: datetime
    availability_status: AvailabilityStatus
    http_status_code: int | None
    robots_access_status: RobotsAccessStatus
    error_details: str | None
    consecutive_failure_count: int
    last_successful_check_at: datetime | None


class SourceHealthAuditResponse(BaseModel):
    company_id: int
    sources_checked: int
    available: int
    failed: int
    results: list[SourceHealthAuditResultRead]
    errors: list[str]
