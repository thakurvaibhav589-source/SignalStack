"""Request and response schemas for managing company intelligence sources."""

from datetime import datetime
from typing import Literal

from pydantic import AliasPath, AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator, model_validator


SourceCategory = Literal["customers", "competitors", "market", "internal"]
SourceStatus = Literal["pending_review", "approved", "rejected"]
SourceType = Literal[
    "independent_customer_feedback", "public_discussion", "company_published_testimonial",
    "customer_case_study", "official_company_website", "competitor_official_website",
    "regulatory_source", "industry_publication", "research_publication", "review_platform",
    "other", "unspecified",
]


class SourceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    url: AnyHttpUrl
    category: SourceCategory
    source_type: SourceType = "unspecified"
    reason: str | None = Field(default=None, max_length=10000)
    credibility: float | None = Field(default=None, ge=0, le=100)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Source name cannot be blank.")
        return value

    @field_validator("url")
    @classmethod
    def reject_credentials(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        if value.username or value.password:
            raise ValueError("Source URLs cannot contain embedded credentials.")
        return value


class SourceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    url: AnyHttpUrl | None = None
    category: SourceCategory | None = None
    source_type: SourceType | None = None
    is_active: bool | None = None
    reason: str | None = Field(default=None, max_length=10000)
    credibility: float | None = Field(default=None, ge=0, le=100)

    @model_validator(mode="after")
    def validate_updates(self):
        if not self.model_fields_set:
            raise ValueError("Provide at least one source field to update.")
        for field_name in ("name", "url", "category", "is_active"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        if self.name is not None:
            self.name = self.name.strip()
            if not self.name:
                raise ValueError("Source name cannot be blank.")
        if self.url is not None and (self.url.username or self.url.password):
            raise ValueError("Source URLs cannot contain embedded credentials.")
        return self


class SourceStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: SourceStatus


class SourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company_id: int
    name: str
    url: str
    category: SourceCategory
    source_type: SourceType = "unspecified"
    access_status: str = "unknown"
    access_checked_at: datetime | None = None
    last_checked_at: datetime | None = Field(
        default=None, validation_alias=AliasPath("health_audits", 0, "audited_at")
    )
    latest_availability_status: str | None = Field(
        default=None, validation_alias=AliasPath("health_audits", 0, "availability_status")
    )
    latest_robots_access_status: str | None = Field(
        default=None, validation_alias=AliasPath("health_audits", 0, "robots_access_status")
    )
    reason: str | None
    credibility: float | None
    status: SourceStatus
    is_active: bool
    created_at: datetime
