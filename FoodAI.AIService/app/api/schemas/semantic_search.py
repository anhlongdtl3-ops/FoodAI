from pydantic import BaseModel, ConfigDict, Field, field_validator


class SemanticSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=50)

    @field_validator("query")
    @classmethod
    def query_must_not_be_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("query must not be blank")
        return normalized


class SemanticPlaceResult(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: int = Field(alias="Id")
    place_id: str = Field(alias="PlaceId")
    name: str = Field(alias="Name")
    address: str = Field(alias="Address")
    category: str | None = Field(alias="Category")
    latitude: float | None = Field(alias="Latitude")
    longitude: float | None = Field(alias="Longitude")
    opening_hours: str | None = Field(alias="OpeningHours")
    distance: float


class SemanticSearchResponse(BaseModel):
    query: str
    top_k: int
    search_time_ms: float
    results: list[SemanticPlaceResult]
