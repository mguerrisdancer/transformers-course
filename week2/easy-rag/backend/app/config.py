"""Runtime configuration. Everything tunable comes from the environment (.env)."""
import os
from pathlib import Path

# HTML is left out on purpose: files are served back from /static and an
# uploaded .html would run inside our own origin.
ALLOWED_DOCUMENT_SUFFIXES = {".pdf", ".docx", ".pptx", ".xlsx", ".txt", ".md", ".csv"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


def data_dir() -> Path:
    return Path(os.getenv("ASSISTANT_DATA_DIR", "/data"))


def static_dir() -> Path:
    return data_dir() / "static"


def collections_dir() -> Path:
    return data_dir() / "collections-store"


def max_upload_bytes() -> int:
    return _int("MAX_UPLOAD_MB", 25) * 1024 * 1024


def defaults() -> dict:
    return {
        "top_k": _int("TOP_K", 4),
        "threshold": _float("THRESHOLD", 0.6),
        "chunk_strategy": os.getenv("CHUNK_STRATEGY", "chars"),
        "chunk_size": _int("CHUNK_SIZE", 800),
        "chunk_overlap": _int("CHUNK_OVERLAP", 100),
        "chunk_level": _int("CHUNK_LEVEL", 2),
        "max_upload_mb": _int("MAX_UPLOAD_MB", 25),
    }


def assistants_file() -> Path:
    return data_dir() / "assistants.json"


def refusal_message() -> str:
    return os.getenv(
        "REFUSAL_MESSAGE",
        "I don't know: nothing in this assistant's documents is similar enough to your question.",
    )
