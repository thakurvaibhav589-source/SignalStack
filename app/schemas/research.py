"""Website research request and response schemas."""

from pydantic import BaseModel, Field

from app.schemas.company import CompanyProfileFactRead


class ResearchRequest(BaseModel):
    max_pages: int = Field(default=8, ge=1, le=10)


class ResearchedPage(BaseModel):
    url: str
    title: str | None
    text: str
    internal_links: list[str]


class ResearchResponse(BaseModel):
    company_id: int
    pages_researched: int
    pages: list[ResearchedPage]
    profile_facts: list[CompanyProfileFactRead]
    warnings: list[str]
