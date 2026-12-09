"""Structured request and response schemas for Monday Morning Briefs."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


SourceCategory = Literal["customers", "competitors", "market", "internal"]


class BriefGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reporting_period_start: datetime | None = None
    reporting_period_end: datetime | None = None

    @model_validator(mode="after")
    def validate_period(self):
        if (self.reporting_period_start is None) != (self.reporting_period_end is None):
            raise ValueError("Provide both reporting period bounds or neither.")
        if self.reporting_period_start is not None and self.reporting_period_end is not None:
            start = self.reporting_period_start
            end = self.reporting_period_end
            start = start.replace(tzinfo=timezone.utc) if start.tzinfo is None else start
            end = end.replace(tzinfo=timezone.utc) if end.tzinfo is None else end
            if start >= end:
                raise ValueError("reporting_period_start must be before reporting_period_end.")
        return self


class BriefIntelligenceItem(BaseModel):
    record_id: int
    source_id: int
    source_name: str
    category: SourceCategory
    title: str
    information_type: str
    classification: str
    verification_status: str
    verification_label: Literal["Verified", "Unverified"]
    evidence_url: str
    evidence_excerpt: str
    published_at: datetime | None
    discovered_at: datetime
    strategic_relevance_score: int | None
    business_impact_level: str
    urgency_level: str
    evidence_strength: str
    analysis_explanation: str | None
    novelty_status: str = "unknown"
    event_summary: str | None = None
    business_area: str | None = None
    recency_score: int | None = None
    source_type: str = "unspecified"
    source_credibility: float | None = None
    recommended_action: str | None = None
    rank_score: int | None = None
    rank_explanation: str | None = None


class RecommendedAction(BaseModel):
    action: str
    rationale: str
    record_id: int
    source_id: int
    evidence_url: str
    verification_status: str


class BriefSourceAppendixEntry(BaseModel):
    record_id: int
    source_id: int
    source_name: str
    source_category: SourceCategory
    source_url: str
    evidence_url: str
    verification_status: str
    verification_label: Literal["Verified", "Unverified"]
    credibility: float | None
    source_type: str = "unspecified"
    access_status: str = "unknown"
    last_checked_at: datetime | None = None
    latest_availability_status: str | None = None
    latest_robots_access_status: str | None = None


class BriefCompetitorProfile(BaseModel):
    competitor_id: int
    name: str
    official_website: str
    relationship_type: str
    business_area: str | None
    verification_status: str
    review_status: str
    relevance_reason: str
    evidence: list[dict]


class BriefContent(BaseModel):
    executive_summary: str
    customer_intelligence: list[BriefIntelligenceItem]
    competitor_intelligence: list[BriefIntelligenceItem]
    market_intelligence: list[BriefIntelligenceItem]
    internal_intelligence: list[BriefIntelligenceItem]
    opportunities: list[BriefIntelligenceItem]
    threats_and_risks: list[BriefIntelligenceItem]
    recommended_actions: list[RecommendedAction]
    watch_list: list[BriefIntelligenceItem]
    source_appendix: list[BriefSourceAppendixEntry]
    data_status: Literal["sufficient", "insufficient"]
    data_note: str
    top_signals: list[BriefIntelligenceItem] = Field(default_factory=list)
    competitor_profiles: list[BriefCompetitorProfile] = Field(default_factory=list)


class ExecutiveBriefRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company_id: int
    generated_at: datetime
    reporting_period_start: datetime
    reporting_period_end: datetime
    content: BriefContent
    record_ids: list[int]


class ExecutiveBriefSummary(BaseModel):
    id: int
    company_id: int
    generated_at: datetime
    reporting_period_start: datetime
    reporting_period_end: datetime
    record_count: int
