import httpx
from fastapi import HTTPException

from app.config.settings import settings


class OllamaService:
    async def generate_answer(self, message: str) -> str:
        payload = {
            "model": settings.ollama_model,
            "prompt": message,
            "stream": False,
        }

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    settings.ollama_generate_url,
                    json=payload,
                )
        except httpx.ConnectError as error:
            raise HTTPException(
                status_code=503,
                detail="Không kết nối được Ollama. Hãy kiểm tra Ollama đang chạy.",
            ) from error
        except httpx.TimeoutException as error:
            raise HTTPException(
                status_code=504,
                detail="Ollama xử lý quá thời gian chờ.",
            ) from error
        except httpx.RequestError as error:
            raise HTTPException(
                status_code=502,
                detail="Lỗi khi gửi yêu cầu tới Ollama.",
            ) from error

        if not response.is_success:
            raise HTTPException(
                status_code=502,
                detail=f"Ollama trả về HTTP {response.status_code}.",
            )

        try:
            result = response.json()
        except ValueError as error:
            raise HTTPException(
                status_code=502,
                detail="Ollama trả về JSON không hợp lệ.",
            ) from error

        if not isinstance(result, dict):
            raise HTTPException(
                status_code=502,
                detail="Ollama trả về dữ liệu không đúng định dạng.",
            )

        if result.get("error"):
            raise HTTPException(
                status_code=502,
                detail=f"Ollama báo lỗi: {result['error']}",
            )

        answer = result.get("response")
        if not isinstance(answer, str) or not answer.strip():
            raise HTTPException(
                status_code=502,
                detail="Ollama không trả về câu trả lời hợp lệ.",
            )

        return answer.strip()


ollama_service = OllamaService()
