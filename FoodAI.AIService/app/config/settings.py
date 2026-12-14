import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    service_host: str = os.getenv("AI_SERVICE_HOST", "127.0.0.1")
    service_port: int = int(os.getenv("AI_SERVICE_PORT", "8000"))
    ollama_generate_url: str = os.getenv(
        "OLLAMA_GENERATE_URL",
        "http://localhost:11434/api/generate",
    )
    ollama_model: str = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
    embedding_model: str = os.getenv(
        "EMBEDDING_MODEL",
        "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
    )
    chroma_persist_directory: Path = Path(
        os.getenv("CHROMA_PERSIST_DIRECTORY", "data/chroma")
    )
    chroma_collection_name: str = os.getenv(
        "CHROMA_COLLECTION_NAME",
        "foodai_places",
    )
    sqlserver_connection_string: str = os.getenv(
        "SQLSERVER_CONNECTION_STRING",
        "",
    )

    def resolved_chroma_directory(self) -> Path:
        if self.chroma_persist_directory.is_absolute():
            return self.chroma_persist_directory
        return PROJECT_ROOT / self.chroma_persist_directory


settings = Settings()
