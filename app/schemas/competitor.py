"""Validated, evidence-linked competitor profile API schemas."""

from datetime import datetime
from typing import Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator, model_validator


EvidenceField = Literal[
    "industry", "products_and_services", "target_customers", "geographic_presence",
    "positioning", "competitive_strengths", "potential_weaknesses", "business_area",
]
RelationshipType = Literal["direct", "indirect", "substitute", "unknown"]
VerificationStatus = Literal["verified", "inference", "unverified"]
ReviewStatus = Literal["needs_review", "reviewed", "inactive"]
FACT_FIELDS = (
    "industry", "products_and_services", "target_customers", "geographic_presence",
    "positioning", "competitive_strengths", "potential_weaknesses", "business_area",
)


class CompetitorEvidenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field_name: EvidenceField
    url: AnyHttpUrl
    excerpt: str = Field(min_length=20, max_length=3000)
    evidence_type: Literal["official_company", "independent_publication", "regulatory", "other"]

    @field_validator("url")
    @classmethod
    def no_credentials(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        if value.username or value.password:
            raise ValueError("Evidence URLs cannot contain embedded credentials.")
        return value


class CompetitorProfileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: int | None = Field(default=None, gt=0)
    name: str = Field(min_length=1, max_length=255)
    official_website: AnyHttpUrl
    industry: str | None = Field(default=None, max_length=1000)
    products_and_services: str | None = Field(default=None, max_length=4000)
    target_customers: str | None = Field(default=None, max_length=3000)
    geographic_presence: str | None = Field(default=None, max_length=2000)
    positioning: str | None = Field(default=None, max_length=3000)
    competitive_strengths: str | None = Field(default=None, max_length=3000)
    potential_weaknesses: str | None = Field(default=None, max_length=3000)
    business_area: str | None = Field(default=None, max_length=255)
    relationship_type: RelationshipType = "unknown"
    relevance_reason: str = Field(min_length=12, max_length=3000)
    evidence: list[CompetitorEvidenceInput] = Field(default_factory=list, max_length=30)
    review_status: ReviewStatus = "needs_review"
    researched_at: datetime | None = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Competitor name cannot be blank.")
        return value

    @field_validator("official_website")
    @classmethod
    def no_website_credentials(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        if value.username or value.password:
            raise ValueError("Competitor websites cannot contain embedded credentials.")
        return value

    @model_validator(mode="after")
    def profile_claims_require_field_evidence(self):
        evidence_fields = {item.field_name for item in self.evidence}
        missing = [
            field for field in FACT_FIELDS
            if getattr(self, field) and field not in evidence_fields
        ]
        if missing:
            raise ValueError("Evidence is required for populated profile fields: " + ", ".join(missing))
        return self


class CompetitorProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: int | None = Field(default=None, gt=0)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    official_website: AnyHttpUrl | None = None
    industry: str | None = Field(default=None, max_length=1000)
    products_and_services: str | None = Field(default=None, max_length=4000)
    target_customers: str | None = Field(default=None, max_length=3000)
    geographic_presence: str | None = Field(default=None, max_length=2000)
    positioning: str | None = Field(default=None, max_length=3000)
    competitive_strengths: str | None = Field(default=None, max_length=3000)
    potential_weaknesses: str | None = Field(default=None, max_length=3000)
    business_area: str | None = Field(default=None, max_length=255)
    relationship_type: RelationshipType | None = None
    relevance_reason: str | None = Field(default=None, min_length=12, max_length=3000)
    evidence: list[CompetitorEvidenceInput] | None = Field(default=None, max_length=30)
    review_status: ReviewStatus | None = None
    researched_at: datetime | None = None

    @model_validator(mode="after")
    def nonempty_and_evidence_complete(self):
        if not self.model_fields_set:
            raise ValueError("Provide at least one profile field to update.")
        if "name" in self.model_fields_set and (self.name is None or not self.name.strip()):
            raise ValueError("Competitor name cannot be blank.")
        return self


class CompetitorProfileHistoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    changed_at: datetime
    change_type: str
    snapshot: dict


class CompetitorProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    company_id: int
    source_id: int | None
    name: str
    official_website: str
    industry: str | None
    products_and_services: str | None
    target_customers: str | None
    geographic_presence: str | None
    positioning: str | None
    competitive_strengths: str | None
    potential_weaknesses: str | None
    business_area: str | None
    relationship_type: RelationshipType
    relevance_reason: str
    verification_status: VerificationStatus
    evidence: list[dict]
    review_status: ReviewStatus
    researched_at: datetime | None
    created_at: datetime
    updated_at: datetime
    history: list[CompetitorProfileHistoryRead] = Field(default_factory=list)
