"""Application configuration, kept separate from application logic."""

import os


class Settings:
    """Environment-backed settings for the initial application scaffold."""

    APP_NAME: str = os.getenv("APP_NAME", "Signal Stack")
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./data/signal_stack.db")
    # Optional contact identity for Crossref's polite pool. Do not invent one.
    CROSSREF_MAILTO: str = os.getenv("CROSSREF_MAILTO", "").strip()
    # Optional semicolon-separated RSS feed URLs, sourced/approved by deployment.
    CUSTOMER_RSS_FEEDS: str = os.getenv("CUSTOMER_RSS_FEEDS", "")
    COMPETITOR_RSS_FEEDS: str = os.getenv("COMPETITOR_RSS_FEEDS", "")
    MARKET_RSS_FEEDS: str = os.getenv("MARKET_RSS_FEEDS", "")
    # Weekly monitoring uses the server-side scheduler timezone. Defaults to
    # Monday at 06:00 UTC; configure via the corresponding environment values.
    WEEKLY_MONITORING_DAY: str = os.getenv("WEEKLY_MONITORING_DAY", "mon").strip().lower()
    WEEKLY_MONITORING_HOUR: int = int(os.getenv("WEEKLY_MONITORING_HOUR", "6"))
    WEEKLY_MONITORING_MINUTE: int = int(os.getenv("WEEKLY_MONITORING_MINUTE", "0"))
    WEEKLY_MONITORING_TIMEZONE: str = os.getenv("WEEKLY_MONITORING_TIMEZONE", "UTC").strip()
    # Monthly source health audit defaults to the first day at 06:30 UTC.
    MONTHLY_SOURCE_AUDIT_DAY: int = int(os.getenv("MONTHLY_SOURCE_AUDIT_DAY", "1"))
    MONTHLY_SOURCE_AUDIT_HOUR: int = int(os.getenv("MONTHLY_SOURCE_AUDIT_HOUR", "6"))
    MONTHLY_SOURCE_AUDIT_MINUTE: int = int(os.getenv("MONTHLY_SOURCE_AUDIT_MINUTE", "30"))
    MONTHLY_SOURCE_AUDIT_TIMEZONE: str = os.getenv(
        "MONTHLY_SOURCE_AUDIT_TIMEZONE", "UTC"
    ).strip()


settings = Settings()
