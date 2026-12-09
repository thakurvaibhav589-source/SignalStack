"""Company request and response schemas."""

from datetime import datetime

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field


class CompanyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    website: AnyHttpUrl
    industry: str | None = Field(default=None, max_length=255)
    description: str | None = None
    products_and_services: str | None = None
    target_customers: str | None = None
    geographic_presence: str | None = None


class CompanyUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    website: AnyHttpUrl | None = None
    industry: str | None = Field(default=None, max_length=255)
    description: str | None = None
    business_context: str | None = None
    products_and_services: str | None = None
    target_customers: str | None = None
    geographic_presence: str | None = None


class CompanyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    website: str | None
    industry: str | None
    description: str | None
    business_context: str | None
    products_and_services: str | None
    target_customers: str | None
    geographic_presence: str | None
    created_at: datetime
    updated_at: datetime


class CompanyProfileFactEvidenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    evidence_url: str
    evidence_excerpt: str
    is_current: bool
    created_at: datetime


class CompanyProfileFactHistoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    status: str
    value: str | None
    evidence_url: str | None
    evidence_excerpt: str | None
    researched_at: datetime | None
    archived_at: datetime


class CompanyProfileFactRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    field_name: str
    status: str
    value: str | None
    evidence_url: str | None
    evidence_excerpt: str | None
    researched_at: datetime
    supporting_evidence: list[CompanyProfileFactEvidenceRead] = Field(default_factory=list)
    history: list[CompanyProfileFactHistoryRead] = Field(default_factory=list)


class CompanyDetail(CompanyRead):
    profile_facts: list[CompanyProfileFactRead] = Field(default_factory=list)
