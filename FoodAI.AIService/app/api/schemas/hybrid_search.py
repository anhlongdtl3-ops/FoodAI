from pydantic import BaseModel, Field, field_validator

from app.api.schemas.semantic_search import SemanticPlaceResult


class HybridSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=50)

    @field_validator("query")
    @classmethod
    def query_must_not_be_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("query must not be blank")
        return normalized


class HybridSearchResponse(BaseModel):
    query: str
    top_k: int
    search_time_ms: float
    detected_area: str | None
    place_type: str | None
    keywords: list[str]
    sql_address_matches: int | None
    address_mentions: int | None
    area_evidence_status: str | None
    semantic_candidates: int
    results: list[SemanticPlaceResult]
