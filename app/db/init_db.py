"""Database schema initialization."""

from sqlalchemy.exc import SQLAlchemyError

from app.db.base import Base
from app.db.migrations.adaptive_interview import apply_adaptive_interview_migration
from app.db.migrations.company_interview_context import apply_company_interview_context_migration
from app.db.migrations.competitor_context_quality import apply_competitor_context_quality_migration
from app.db.migrations.intelligence_analysis import apply_intelligence_analysis_migration
from app.db.migrations.monday_briefs import apply_monday_briefs_migration
from app.db.migrations.monitoring_history import apply_monitoring_history_migration
from app.db.migrations.source_health_audit import apply_source_health_audit_migration
from app.db.migrations.source_portfolio_audit import apply_source_portfolio_audit_migration
from app.db.migrations.source_lifecycle import apply_source_lifecycle_migration
from app.db.session import engine
from app import models  # noqa: F401  Register all model tables on Base.metadata.


def initialize_database() -> None:
    """Create registered tables and apply additive migrations idempotently."""
    try:
        Base.metadata.create_all(bind=engine)
        apply_adaptive_interview_migration(engine)
        apply_source_lifecycle_migration(engine)
        apply_intelligence_analysis_migration(engine)
        apply_monday_briefs_migration(engine)
        apply_monitoring_history_migration(engine)
        apply_source_health_audit_migration(engine)
        apply_company_interview_context_migration(engine)
        apply_source_portfolio_audit_migration(engine)
        apply_competitor_context_quality_migration(engine)
    except SQLAlchemyError as exc:
        raise RuntimeError("Could not initialize the application database") from exc
