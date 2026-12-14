import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.rag_chat import router
from app.services.rag_service import RAGChatResult, RAGConversationState


def make_result(
    conversation_state: RAGConversationState | None,
) -> RAGChatResult:
    return RAGChatResult(
        question="Hello",
        answer="Chào bạn!",
        retrieved_places=[],
        search_time_ms=0,
        generation_time_ms=0,
        total_time_ms=0,
        context_json=None,
        llm_answer=None,
        conversation_state=conversation_state,
    )


class RAGChatRouteSerializationTests(unittest.TestCase):
    def setUp(self) -> None:
        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        self.client = TestClient(app)

    def test_response_includes_null_conversation_state(self) -> None:
        with patch(
            "app.api.routes.rag_chat.rag_service.answer",
            new=AsyncMock(return_value=make_result(None)),
        ):
            response = self.client.post(
                "/api/v1/chat/rag",
                json={"question": "Hello"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIn("conversation_state", payload)
        self.assertIsNone(payload["conversation_state"])
        self.assertEqual(
            set(payload),
            {
                "question",
                "answer",
                "retrieved_places",
                "search_time_ms",
                "generation_time_ms",
                "total_time_ms",
                "conversation_state",
            },
        )

    def test_response_serializes_conversation_state_object(self) -> None:
        state = RAGConversationState(food_item="kem")
        with patch(
            "app.api.routes.rag_chat.rag_service.answer",
            new=AsyncMock(return_value=make_result(state)),
        ):
            response = self.client.post(
                "/api/v1/chat/rag",
                json={"question": "Tôi muốn ăn kem"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["conversation_state"],
            {
                "food_item": "kem",
                "requested_count": 5,
                "awaiting_food_item": False,
            },
        )


if __name__ == "__main__":
    unittest.main()
