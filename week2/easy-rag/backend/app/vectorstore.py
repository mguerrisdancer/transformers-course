"""The ONLY door to the embeddings database: the course's collections-manager.

One collection per assistant, all persisted under the same folder.
"""
import os
import threading

from collections_manager import Collection, create_collection, insert, query  # noqa: F401

from . import config

# None -> the manager's default embedding function (any OpenAI-compatible endpoint,
# configured with OPENAI_ENDPOINT / OPENAI_API_KEY / EMBED_MODEL; by default Ollama).
EMBEDDING_FUNCTION = None

_handles: dict[tuple[str, str], Collection] = {}
_lock = threading.Lock()


def configure_embeddings() -> None:
    """Reuse the chat endpoint from .env for embeddings if none was given."""
    if os.getenv("OPENAI_BASE_URL"):
        os.environ.setdefault("OPENAI_ENDPOINT", os.environ["OPENAI_BASE_URL"])


def collection_for(assistant_id: str) -> Collection:
    """Get, create or reopen from disk the collection of one assistant."""
    persist_path = str(config.collections_dir())
    key = (persist_path, assistant_id)
    with _lock:
        if key not in _handles:
            _handles[key] = create_collection(
                f"assistant-{assistant_id}",
                embedding_function=EMBEDDING_FUNCTION,
                description=f"EASY-RAG documents of assistant {assistant_id}",
                metric="cosine",
                persist_path=persist_path,
            )
        return _handles[key]
