"""Read schemas for persistent intelligence monitoring history."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


MonitoringRunType = Literal["manual", "weekly", "monthly_audit"]
MonitoringRunStatus = Literal["running", "completed", "partial", "failed"]
SourceMonitoringStatus = Literal["completed", "partial", "failed"]


class MonitoringSourceResultRead(BaseModel):
    id: int
    monitoring_run_id: int
    source_id: int
    source_name: str
    status: SourceMonitoringStatus
    pages_checked: int
    new_records_created: int
    details: list[str]
    checked_at: datetime


class MonitoringRunSummary(BaseModel):
    id: int
    company_id: int
    run_type: MonitoringRunType
    started_at: datetime
    completed_at: datetime | None
    status: MonitoringRunStatus
    sources_checked: int
    pages_collected: int
    new_records_created: int
    duplicates_skipped: int
    failure_count: int


class MonitoringRunRead(MonitoringRunSummary):
    source_results: list[MonitoringSourceResultRead]

    model_config = ConfigDict(from_attributes=True)
