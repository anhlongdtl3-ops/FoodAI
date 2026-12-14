from collections.abc import Sequence

import chromadb
from chromadb.api.models.Collection import Collection

from app.config.settings import settings


def get_places_collection() -> Collection:
    """Get or create the persistent collection when explicitly requested."""
    client = chromadb.PersistentClient(
        path=str(settings.resolved_chroma_directory())
    )
    return client.get_or_create_collection(
        name=settings.chroma_collection_name,
        metadata={"hnsw:space": "cosine"},
    )


def get_existing_places_collection() -> Collection:
    """Open the existing persistent collection without creating it."""
    directory = settings.resolved_chroma_directory()
    if not directory.is_dir():
        raise FileNotFoundError("The persistent ChromaDB directory does not exist.")

    client = chromadb.PersistentClient(path=str(directory))
    return client.get_collection(name=settings.chroma_collection_name)


def upsert_place_embeddings(
    collection: Collection,
    ids: Sequence[str],
    documents: Sequence[str],
    embeddings: Sequence[Sequence[float]],
    metadatas: Sequence[dict[str, str | int | float | bool]],
    *,
    batch_size: int = 128,
) -> int:
    if batch_size < 1:
        raise ValueError("batch_size must be greater than zero.")
    if not (len(ids) == len(documents) == len(embeddings) == len(metadatas)):
        raise ValueError("IDs, documents, embeddings and metadata must align.")

    for start in range(0, len(ids), batch_size):
        end = start + batch_size
        collection.upsert(
            ids=list(ids[start:end]),
            documents=list(documents[start:end]),
            embeddings=[list(vector) for vector in embeddings[start:end]],
            metadatas=[dict(metadata) for metadata in metadatas[start:end]],
        )

    return len(ids)
