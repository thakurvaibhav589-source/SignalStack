"""Response schema for the in-process monitoring scheduler status."""

from datetime import datetime
from pydantic import BaseModel, ConfigDict


class WeeklyScheduleRead(BaseModel):
    day: str
    hour: int
    minute: int
    timezone: str


class MonthlyScheduleRead(BaseModel):
    day: int
    hour: int
    minute: int
    timezone: str


class ScheduledJobRead(BaseModel):
    running: bool
    job_id: str
    next_run_time: datetime | None
    schedule: MonthlyScheduleRead


class SchedulerStatusRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    running: bool
    job_id: str
    next_run_time: datetime | None
    schedule: WeeklyScheduleRead
    monthly_source_health_audit: ScheduledJobRead
