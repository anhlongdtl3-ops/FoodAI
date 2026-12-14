from dataclasses import asdict

from fastapi import APIRouter, HTTPException

from app.api.schemas.rag_chat import (
    RAGChatRequest,
    RAGChatResponse,
    RAGConversationState as RAGConversationStateSchema,
)
from app.api.schemas.semantic_search import SemanticPlaceResult
from app.services.hybrid_search import HybridSearchUnavailableError
from app.services.rag_service import RAGConversationState, rag_service

router = APIRouter()


@router.post(
    "/chat/rag",
    response_model=RAGChatResponse,
    response_model_exclude_none=False,
)
async def rag_chat(request: RAGChatRequest) -> RAGChatResponse:
    try:
        state = (
            RAGConversationState(**request.conversation_state.model_dump())
            if request.conversation_state
            else None
        )
        result = await rag_service.answer(request.question, state)
    except HybridSearchUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    return RAGChatResponse(
        question=result.question,
        answer=result.answer,
        retrieved_places=[
            SemanticPlaceResult.model_validate(asdict(place))
            for place in result.retrieved_places
        ],
        search_time_ms=result.search_time_ms,
        generation_time_ms=result.generation_time_ms,
        total_time_ms=result.total_time_ms,
        conversation_state=(
            RAGConversationStateSchema(
                **asdict(result.conversation_state)
            )
            if result.conversation_state
            else None
        ),
    )
