"""Retrieval: the user's message becomes the query; the collection chooses the context."""
from fastapi import HTTPException

from . import vectorstore


def retrieve(assistant_id: str, user_input: str, top_k: int, threshold: float) -> dict:
    collection = vectorstore.collection_for(assistant_id)
    total = collection.count()
    if total == 0:
        return {"query": user_input, "top_k": top_k, "threshold": threshold,
                "collection_size": 0, "chunks": [], "used": 0}
    try:
        hits = vectorstore.query(collection, user_input, top_k=top_k, threshold=None)
    except Exception as exc:  # embeddings endpoint down, model not pulled...
        raise HTTPException(status_code=502, detail=f"Embeddings request failed: {exc}") from exc

    chunks = []
    for hit in hits:
        meta = hit["metadata"]
        chunks.append({
            "id": f"{meta.get('source')}::{meta.get('chunk_number')}",
            "title": meta.get("title") or meta.get("source"),
            "doc_url": meta.get("doc_url"),
            "md_url": meta.get("md_url"),
            "chunk_number": meta.get("chunk_number"),
            "strategy": meta.get("chunking_strategy"),
            "ingested_at": meta.get("ingested_at"),
            "similarity": hit["similarity"],
            "injected": hit["similarity"] >= threshold,
            "text": hit["chunk"],
        })
    return {"query": user_input, "top_k": top_k, "threshold": threshold,
            "collection_size": total, "chunks": chunks,
            "used": sum(1 for c in chunks if c["injected"])}


def format_context(chunks: list[dict]) -> str:
    """Only the injected chunks, each headed by its provenance."""
    return "\n\n".join(
        f"[{c['title']} · chunk {c['chunk_number']} · similarity {c['similarity']:.3f}]\n{c['text']}"
        for c in chunks if c["injected"]
    )
