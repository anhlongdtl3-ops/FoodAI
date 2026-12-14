from pydantic import BaseModel, Field, field_validator

from app.api.schemas.semantic_search import SemanticPlaceResult


class RAGConversationState(BaseModel):
    food_item: str | None = Field(default=None, max_length=100)
    requested_count: int = Field(default=5, ge=1, le=50)
    awaiting_food_item: bool = False


class RAGChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=8000)
    conversation_state: RAGConversationState | None = None

    @field_validator("question")
    @classmethod
    def question_must_not_be_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("question must not be blank")
        return normalized


class RAGChatResponse(BaseModel):
    question: str
    answer: str
    retrieved_places: list[SemanticPlaceResult]
    search_time_ms: float
    generation_time_ms: float
    total_time_ms: float
    conversation_state: RAGConversationState | None = None
