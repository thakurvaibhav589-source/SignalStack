"""Response schemas for collected intelligence evidence."""

from datetime import datetime

from pydantic import AliasPath, BaseModel, ConfigDict, Field


class IntelligenceRecordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company_id: int
    source_id: int
    title: str
    content: str
    published_at: datetime | None
    discovered_at: datetime
    category: str
    relevance_score: float | None
    impact_level: str | None
    verification_status: str
    evidence_url: str
    intelligence_classification: str
    information_type: str
    strategic_relevance_score: int | None
    business_impact_level: str
    urgency_level: str
    evidence_strength: str
    analysis_explanation: str | None
    analysis_updated_at: datetime | None
    novelty_status: str = "unknown"
    event_summary: str | None = None
    business_area: str | None = None
    recency_score: int | None = None
    recommended_action: str | None = None
    source_name: str | None = Field(default=None, validation_alias=AliasPath("source", "name"))
    source_type: str | None = Field(default=None, validation_alias=AliasPath("source", "source_type"))
    source_credibility: float | None = Field(default=None, validation_alias=AliasPath("source", "credibility"))


class IntelligenceCollectionResponse(BaseModel):
    company_id: int
    sources_checked: int
    pages_collected: int
    records_created: int
    duplicates_skipped: int
    monitoring_run_id: int
    run_status: str
    failure_count: int
    records: list[IntelligenceRecordRead]
    errors: list[str]


class IntelligenceAnalysisResponse(BaseModel):
    company_id: int
    records_analyzed: int
    records: list[IntelligenceRecordRead]
