import math
from dataclasses import dataclass
from time import perf_counter

from chromadb.api.models.Collection import Collection
from chromadb.errors import ChromaError

from app.config.settings import settings
from app.embeddings.service import EmbeddingService
from app.vector_store.chroma_store import get_existing_places_collection


class SemanticSearchUnavailableError(RuntimeError):
    pass


@dataclass(frozen=True)
class SemanticPlaceMatch:
    id: int
    place_id: str
    name: str
    address: str
    category: str | None
    latitude: float | None
    longitude: float | None
    opening_hours: str | None
    distance: float


@dataclass(frozen=True)
class SemanticSearchResult:
    results: list[SemanticPlaceMatch]
    search_time_ms: float


class SemanticSearchService:
    def __init__(self) -> None:
        self._embedding_service = EmbeddingService()
        self._collection: Collection | None = None

    def _get_collection(self) -> Collection:
        if self._collection is None:
            if settings.chroma_collection_name != "foodai_places":
                raise SemanticSearchUnavailableError(
                    "The configured ChromaDB collection must be foodai_places."
                )
            collection = get_existing_places_collection()
            metadata = collection.metadata or {}
            if metadata.get("hnsw:space") != "cosine":
                raise SemanticSearchUnavailableError(
                    "The foodai_places collection must use cosine distance."
                )
            self._collection = collection
        return self._collection

    @staticmethod
    def _optional_text(value: object) -> str | None:
        if value is None or value == "":
            return None
        if not isinstance(value, str):
            raise SemanticSearchUnavailableError(
                "ChromaDB returned a non-text place metadata value."
            )
        return value

    @staticmethod
    def _optional_number(value: object) -> float | None:
        if value is None:
            return None
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise SemanticSearchUnavailableError(
                "ChromaDB returned a non-numeric coordinate."
            )
        number = float(value)
        if not math.isfinite(number):
            raise SemanticSearchUnavailableError(
                "ChromaDB returned a non-finite coordinate."
            )
        return number

    def search(self, query: str, top_k: int = 5) -> SemanticSearchResult:
        normalized_query = query.strip()
        if not normalized_query:
            raise ValueError("Search query must not be blank.")
        if top_k < 1 or top_k > 50:
            raise ValueError("top_k must be between 1 and 50.")

        return self._search(normalized_query, top_k)

    def search_for_place_ids(
        self,
        query: str,
        place_ids: list[int],
        top_k: int = 5,
    ) -> SemanticSearchResult:
        normalized_query = query.strip()
        if not normalized_query:
            raise ValueError("Search query must not be blank.")
        if top_k < 1 or top_k > 50:
            raise ValueError("top_k must be between 1 and 50.")
        if not place_ids:
            return SemanticSearchResult(results=[], search_time_ms=0)
        if any(
            not isinstance(place_id, int) or isinstance(place_id, bool)
            for place_id in place_ids
        ):
            raise ValueError("Place IDs must be integers.")

        return self._search(
            normalized_query,
            min(top_k, len(place_ids)),
            where={"Id": {"$in": list(dict.fromkeys(place_ids))}},
        )

    def _search(
        self,
        normalized_query: str,
        top_k: int,
        collection: Collection | None = None,
        where: dict[str, object] | None = None,
    ) -> SemanticSearchResult:
        started_at = perf_counter()
        try:
            query_embedding = self._embedding_service.encode(normalized_query)
            if collection is None:
                collection = self._get_collection()
            query_options = {
                "query_embeddings": [query_embedding],
                "n_results": top_k,
                "include": ["metadatas", "distances"],
            }
            if where is not None:
                query_options["where"] = where
            response = collection.query(**query_options)
        except SemanticSearchUnavailableError:
            raise
        except (
            ChromaError,
            FileNotFoundError,
            ImportError,
            OSError,
            RuntimeError,
            ValueError,
        ) as error:
            raise SemanticSearchUnavailableError(
                "Semantic search could not access the embedding model or ChromaDB."
            ) from error

        metadata_rows = response.get("metadatas")
        distance_rows = response.get("distances")
        if not metadata_rows or not distance_rows:
            return SemanticSearchResult(
                results=[],
                search_time_ms=(perf_counter() - started_at) * 1000,
            )

        row_metadata = metadata_rows[0]
        row_distances = distance_rows[0]
        if not row_metadata and not row_distances:
            return SemanticSearchResult(
                results=[],
                search_time_ms=(perf_counter() - started_at) * 1000,
            )
        if len(row_metadata) != len(row_distances):
            raise SemanticSearchUnavailableError(
                "ChromaDB returned mismatched metadata and distance results."
            )

        results: list[SemanticPlaceMatch] = []
        for metadata, distance in zip(row_metadata, row_distances, strict=True):
            if not isinstance(metadata, dict):
                raise SemanticSearchUnavailableError(
                    "ChromaDB returned an invalid place metadata record."
                )
            try:
                place_id = metadata["PlaceId"]
                name = metadata["Name"]
                address = metadata["Address"]
                place_numeric_id = metadata["Id"]
            except KeyError as error:
                raise SemanticSearchUnavailableError(
                    "A ChromaDB result is missing required place metadata."
                ) from error

            if (
                not isinstance(place_numeric_id, int)
                or isinstance(place_numeric_id, bool)
                or not isinstance(place_id, str)
                or not isinstance(name, str)
                or not isinstance(address, str)
            ):
                raise SemanticSearchUnavailableError(
                    "ChromaDB returned invalid required place metadata."
                )

            if not isinstance(distance, (int, float)) or not math.isfinite(
                float(distance)
            ):
                raise SemanticSearchUnavailableError(
                    "ChromaDB returned an invalid semantic distance."
                )

            results.append(
                SemanticPlaceMatch(
                    id=place_numeric_id,
                    place_id=place_id,
                    name=name,
                    address=address,
                    category=self._optional_text(metadata.get("Category")),
                    latitude=self._optional_number(metadata.get("Latitude")),
                    longitude=self._optional_number(metadata.get("Longitude")),
                    opening_hours=self._optional_text(metadata.get("OpeningHours")),
                    distance=float(distance),
                )
            )

        return SemanticSearchResult(
            results=results,
            search_time_ms=(perf_counter() - started_at) * 1000,
        )


semantic_search_service = SemanticSearchService()
