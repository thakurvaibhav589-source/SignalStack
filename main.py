"""Application entry point for SIGNAL STACK."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.db.init_db import initialize_database
from app.api.companies import router as companies_router
from app.api.interviews import router as interviews_router
from app.api.sources import router as sources_router
from app.api.intelligence import router as intelligence_router
from app.api.briefs import router as briefs_router
from app.api.monitoring import router as monitoring_router
from app.api.scheduler import router as scheduler_router
from app.api.competitors import router as competitors_router
from app.scheduler.weekly_monitoring import (
    start_weekly_monitoring_scheduler,
    stop_weekly_monitoring_scheduler,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize persistent storage before serving requests."""
    initialize_database()
    start_weekly_monitoring_scheduler()
    try:
        yield
    finally:
        stop_weekly_monitoring_scheduler()

app = FastAPI(
    title=settings.APP_NAME,
    description="Company Intelligence & Executive Briefing Engine.",
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)
app.include_router(companies_router)
app.include_router(competitors_router)
app.include_router(interviews_router)
app.include_router(sources_router)
app.include_router(intelligence_router)
app.include_router(briefs_router)
app.include_router(monitoring_router)
app.include_router(scheduler_router)

STATIC_DIR = Path(__file__).resolve().parent / "app" / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
async def dashboard() -> FileResponse:
    """Serve the Signal Stack browser workspace."""
    return FileResponse(
        STATIC_DIR / "index.html",
        media_type="text/html; charset=utf-8",
    )


@app.get("/health", tags=["health"])
async def health_check() -> JSONResponse:
    """Report that the API process is running."""
    return JSONResponse(
        content={"status": "healthy", "application": settings.APP_NAME}
    )
