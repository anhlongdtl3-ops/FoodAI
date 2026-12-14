from fastapi import APIRouter

from app.api.routes.chat import router as chat_router
from app.api.routes.health import router as health_router
from app.api.routes.hybrid_search import router as hybrid_search_router
from app.api.routes.rag_chat import router as rag_chat_router
from app.api.routes.semantic_search import router as semantic_search_router

api_router = APIRouter()
api_router.include_router(health_router, tags=["health"])
api_router.include_router(chat_router, tags=["chat"])
api_router.include_router(semantic_search_router, tags=["semantic-search"])
api_router.include_router(hybrid_search_router, tags=["hybrid-search"])
api_router.include_router(rag_chat_router, tags=["rag-chat"])
