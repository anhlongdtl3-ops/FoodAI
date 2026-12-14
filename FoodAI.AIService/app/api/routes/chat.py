from fastapi import APIRouter

from app.api.schemas.chat import ChatRequest, ChatResponse
from app.services.ollama_service import ollama_service

router = APIRouter()


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest) -> ChatResponse:
    answer = await ollama_service.generate_answer(request.message)
    return ChatResponse(answer=answer)
