from dataclasses import asdict

from fastapi import APIRouter, HTTPException

from app.api.schemas.semantic_search import (
    SemanticPlaceResult,
    SemanticSearchRequest,
    SemanticSearchResponse,
)
from app.services.semantic_search import (
    SemanticSearchUnavailableError,
    semantic_search_service,
)

router = APIRouter()


@router.post("/search/semantic", response_model=SemanticSearchResponse)
def semantic_search(
    request: SemanticSearchRequest,
) -> SemanticSearchResponse:
    try:
        search_result = semantic_search_service.search(
            request.query,
            top_k=request.top_k,
        )
    except SemanticSearchUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    return SemanticSearchResponse(
        query=request.query,
        top_k=request.top_k,
        search_time_ms=search_result.search_time_ms,
        results=[
            SemanticPlaceResult.model_validate(asdict(result))
            for result in search_result.results
        ],
    )
