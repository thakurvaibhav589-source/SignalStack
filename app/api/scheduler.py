"""Read-only scheduler inspection API."""

from fastapi import APIRouter

from app.schemas.scheduler import SchedulerStatusRead
from app.scheduler.weekly_monitoring import get_weekly_scheduler_status


router = APIRouter(prefix="/monitoring/scheduler", tags=["monitoring scheduler"])


@router.get("/status", response_model=SchedulerStatusRead)
def scheduler_status() -> SchedulerStatusRead:
    """Report weekly monitoring and monthly source audit schedules."""
    return SchedulerStatusRead(**get_weekly_scheduler_status())
