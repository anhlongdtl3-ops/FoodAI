from dataclasses import asdict

from fastapi import APIRouter, HTTPException

from app.api.schemas.hybrid_search import (
    HybridSearchRequest,
    HybridSearchResponse,
)
from app.api.schemas.semantic_search import SemanticPlaceResult
from app.services.hybrid_search import (
    HybridSearchUnavailableError,
    hybrid_search_service,
)

router = APIRouter()


@router.post("/search/hybrid", response_model=HybridSearchResponse)
def hybrid_search(request: HybridSearchRequest) -> HybridSearchResponse:
    try:
        search_result = hybrid_search_service.search(
            request.query,
            top_k=request.top_k,
        )
    except HybridSearchUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    return HybridSearchResponse(
        query=request.query,
        top_k=request.top_k,
        search_time_ms=search_result.search_time_ms,
        detected_area=search_result.detected_area,
        place_type=search_result.place_type,
        keywords=search_result.keywords,
        sql_address_matches=search_result.sql_address_matches,
        address_mentions=search_result.address_mentions,
        area_evidence_status=search_result.area_evidence_status,
        semantic_candidates=search_result.semantic_candidates,
        results=[
            SemanticPlaceResult.model_validate(asdict(result))
            for result in search_result.results
        ],
    )
