from fastapi import FastAPI

from app.api.router import api_router

app = FastAPI(
    title="FoodAI AI Service",
    description="Python service scaffold for FoodAI Hybrid RAG.",
    version="0.1.0",
)

app.include_router(api_router, prefix="/api/v1")
