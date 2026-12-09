"""Summary contract for public source discovery."""

from pydantic import BaseModel, Field

from app.schemas.source import SourceRead


class SourceDiscoveryResponse(BaseModel):
    company_id: int
    raw_provider_results: int = Field(
        description="Normalized external provider result rows received before relevance filtering."
    )
    rejected_for_relevance: int = Field(
        description="Provider result rows rejected by scholarly or company-context relevance checks."
    )
    candidates_discovered: int = Field(
        description="Relevant, URL-deduplicated candidates before access verification and saving."
    )
    rejected_for_access: int = Field(
        description="Relevant candidates for which no provider-listed URL was publicly accessible."
    )
    new_candidates_saved: int
    duplicates_skipped: int
    sources: list[SourceRead] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
