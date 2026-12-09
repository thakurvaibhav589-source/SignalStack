"""Add competitor profiles, profile history, and company context assessments."""

from datetime import datetime, timezone

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.models.competitor_profile import CompetitorProfile, CompetitorProfileHistory
from app.models.company_context_assessment import CompanyContextAssessment

MIGRATION_VERSION = "0010_competitor_context_quality"


def apply_competitor_context_quality_migration(engine: Engine) -> None:
    """Idempotently add new tables and source labels without rewriting records."""
    with engine.begin() as connection:
        inspector = inspect(connection)
        tables = set(inspector.get_table_names())
        required = {"companies", "intelligence_sources", "intelligence_records"}
        if not required.issubset(tables):
            raise RuntimeError("Company and source tables are required before migration 0010.")

        columns = {column["name"] for column in inspector.get_columns("intelligence_sources")}
        if "source_type" not in columns:
            connection.execute(text(
                "ALTER TABLE intelligence_sources ADD COLUMN source_type "
                "VARCHAR(48) NOT NULL DEFAULT 'unspecified'"
            ))
        if "access_status" not in columns:
            connection.execute(text(
                "ALTER TABLE intelligence_sources ADD COLUMN access_status "
                "VARCHAR(32) NOT NULL DEFAULT 'unknown'"
            ))
        if "access_checked_at" not in columns:
            connection.execute(text(
                "ALTER TABLE intelligence_sources ADD COLUMN access_checked_at DATETIME"
            ))

        record_columns = {column["name"] for column in inspect(connection).get_columns("intelligence_records")}
        record_additions = {
            "novelty_status": "VARCHAR(32) NOT NULL DEFAULT 'unknown'",
            "event_summary": "TEXT",
            "business_area": "VARCHAR(255)",
            "recency_score": "INTEGER",
            "recommended_action": "TEXT",
        }
        for column_name, column_definition in record_additions.items():
            if column_name not in record_columns:
                connection.execute(text(
                    f"ALTER TABLE intelligence_records ADD COLUMN {column_name} {column_definition}"
                ))

        CompetitorProfile.__table__.create(bind=connection, checkfirst=True)
        CompetitorProfileHistory.__table__.create(bind=connection, checkfirst=True)
        CompanyContextAssessment.__table__.create(bind=connection, checkfirst=True)

        # Label only rows whose type is directly clear from their category/name.
        # Everything else retains the explicit `unspecified` value.
        connection.execute(text(
            "UPDATE intelligence_sources SET source_type='public_discussion' "
            "WHERE category='customers' AND lower(name) LIKE '%reddit%' "
            "AND source_type='unspecified'"
        ))
        connection.execute(text(
            "UPDATE intelligence_records SET novelty_status='general_company_information' "
            "WHERE information_type='baseline' AND novelty_status='unknown'"
        ))
        connection.execute(text(
            "UPDATE intelligence_sources SET source_type='review_platform' "
            "WHERE category='customers' AND (lower(name) LIKE '%g2%' OR lower(name) LIKE '%gartner%') "
            "AND source_type='unspecified'"
        ))
        connection.execute(text(
            "UPDATE intelligence_sources SET source_type='competitor_official_website' "
            "WHERE category='competitors' AND source_type='unspecified'"
        ))
        connection.execute(text(
            "UPDATE intelligence_sources SET source_type='company_published_testimonial' "
            "WHERE category='internal' AND source_type='unspecified' "
            "AND (lower(name) LIKE '%testimonial%' OR lower(name) LIKE '%customer stor%')"
        ))
        connection.execute(text(
            "UPDATE intelligence_sources SET source_type='customer_case_study' "
            "WHERE category='internal' AND source_type='unspecified' "
            "AND lower(name) LIKE '%case stud%'"
        ))
        connection.execute(text(
            "UPDATE intelligence_sources SET source_type='official_company_website' "
            "WHERE category='internal' AND source_type='unspecified'"
        ))
        connection.execute(text(
            "UPDATE intelligence_sources SET source_type='regulatory_source' "
            "WHERE category='market' AND source_type='unspecified' "
            "AND (lower(url) LIKE '%.gov%' OR lower(name) LIKE '%ministry%' "
            "OR lower(name) LIKE '%government%' OR lower(name) LIKE '%department%' "
            "OR lower(name) LIKE '%immigration%' OR lower(name) LIKE '%regulat%')"
        ))
        connection.execute(text(
            "UPDATE intelligence_sources SET source_type='research_publication' "
            "WHERE category='market' AND source_type='unspecified' "
            "AND (lower(url) LIKE '%doi.org%' OR lower(url) LIKE '%openalex%')"
        ))
        connection.execute(text(
            "UPDATE intelligence_sources SET source_type='industry_publication' "
            "WHERE category='market' AND source_type='unspecified'"
        ))
        # Existing successful health rows are safe evidence that access was
        # permitted at that particular audit time. Some supported legacy
        # schemas predate source-health auditing, so only backfill when its
        # history table exists. Never infer current access after a failed check.
        if "source_health_audits" in set(inspect(connection).get_table_names()):
            connection.execute(text(
                "UPDATE intelligence_sources SET access_status='public_access_confirmed', "
                "access_checked_at=(SELECT h.audited_at FROM source_health_audits h "
                "WHERE h.source_id=intelligence_sources.id "
                "ORDER BY h.audited_at DESC,h.id DESC LIMIT 1) "
                "WHERE access_status='unknown' AND EXISTS (SELECT 1 FROM source_health_audits h "
                "WHERE h.id=(SELECT latest.id FROM source_health_audits latest "
                "WHERE latest.source_id=intelligence_sources.id "
                "ORDER BY latest.audited_at DESC,latest.id DESC LIMIT 1) "
                "AND h.availability_status='available' AND h.robots_access_status='allowed')"
            ))

        connection.execute(text(
            "CREATE TABLE IF NOT EXISTS app_schema_migrations "
            "(version VARCHAR(100) PRIMARY KEY, applied_at DATETIME NOT NULL)"
        ))
        connection.execute(
            text("INSERT OR IGNORE INTO app_schema_migrations (version, applied_at) "
                 "VALUES (:version, :applied_at)"),
            {"version": MIGRATION_VERSION, "applied_at": datetime.now(timezone.utc).isoformat()},
        )
