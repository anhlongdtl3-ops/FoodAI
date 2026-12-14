from collections.abc import Sequence
from typing import overload

from sentence_transformers import SentenceTransformer

from app.config.settings import settings


class EmbeddingService:
    def __init__(self) -> None:
        self._model: SentenceTransformer | None = None

    def _get_model(self) -> SentenceTransformer:
        if self._model is None:
            self._model = SentenceTransformer(settings.embedding_model)
        return self._model

    def load_model(self) -> None:
        self._get_model()

    @overload
    def encode(self, text: str) -> list[float]: ...

    @overload
    def encode(
        self,
        text: Sequence[str],
        *,
        batch_size: int = 64,
    ) -> list[list[float]]: ...

    def encode(
        self,
        text: str | Sequence[str],
        *,
        batch_size: int = 64,
    ) -> list[float] | list[list[float]]:
        if isinstance(text, str):
            if not text.strip():
                raise ValueError("Text to embed cannot be empty.")

            vector = self._get_model().encode(
                text,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            return vector.tolist()

        if batch_size < 1:
            raise ValueError("batch_size must be greater than zero.")
        if any(not item.strip() for item in text):
            raise ValueError("Texts to embed cannot contain empty values.")
        if not text:
            return []

        vectors = self._get_model().encode(
            list(text),
            batch_size=batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return vectors.tolist()
