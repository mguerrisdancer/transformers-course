"""Ingestion: convert -> store (original + markdown under /static) -> chunk -> insert."""
import re
import shutil
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException

from . import config, vectorstore
from .chunking import chunk_by_chars, chunk_by_sections


@dataclass
class ChunkOptions:
    strategy: str = "chars"
    size: int = 800
    overlap: int = 100
    level: int = 2

    def validate(self) -> None:
        if self.strategy not in {"chars", "sections"}:
            raise HTTPException(status_code=400, detail="strategy must be 'chars' or 'sections'.")
        if not 100 <= self.size <= 8000:
            raise HTTPException(status_code=400, detail="chunk size must be between 100 and 8000 characters.")
        if not 0 <= self.overlap < self.size:
            raise HTTPException(status_code=400, detail="overlap must be >= 0 and smaller than the chunk size.")
        if not 1 <= self.level <= 6:
            raise HTTPException(status_code=400, detail="heading level must be between 1 and 6.")

    def label(self) -> str:
        if self.strategy == "sections":
            return f"sections(level={self.level})"
        return f"chars(size={self.size},overlap={self.overlap})"


def safe_filename(name: str) -> str:
    """ASCII only, no path, no spaces: safe to store and to put in a URL."""
    name = Path(name or "").name
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return name or "document"


def slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "doc"


def convert_to_markdown(path: Path, fallback_title: str) -> tuple[str, str]:
    from markitdown import MarkItDown  # heavy import, only ingestion needs it

    try:
        result = MarkItDown().convert(str(path))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not convert '{path.name}' to markdown: {exc}") from exc
    markdown = (result.text_content or "").strip()
    if not markdown:
        raise HTTPException(status_code=400, detail="No extractable text (a scanned PDF needs OCR).")
    title = (getattr(result, "title", None) or fallback_title).strip() or fallback_title
    return markdown, title


def ingest_document(assistant_id: str, upload_name: str, data: bytes, options: ChunkOptions) -> dict:
    options.validate()
    original_name = safe_filename(upload_name)
    suffix = Path(original_name).suffix.lower()
    if suffix not in config.ALLOWED_DOCUMENT_SUFFIXES:
        allowed = ", ".join(sorted(config.ALLOWED_DOCUMENT_SUFFIXES))
        raise HTTPException(status_code=400, detail=f"Unsupported file type '{suffix}'. Allowed: {allowed}.")
    if not data:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(data) > config.max_upload_bytes():
        raise HTTPException(status_code=400, detail=f"File must be {config.defaults()['max_upload_mb']} MB or smaller.")

    stem = Path(original_name).stem
    doc_id = f"{slug(stem)}-{uuid4().hex[:6]}"      # unique per upload -> chunk ids never collide
    folder = config.static_dir() / assistant_id / doc_id
    md_name = f"{stem}.distilled.md" if suffix == ".md" else f"{stem}.md"
    doc_url = f"/static/{assistant_id}/{doc_id}/{original_name}"
    md_url = f"/static/{assistant_id}/{doc_id}/{md_name}"

    try:
        folder.mkdir(parents=True, exist_ok=True)
        original_path = folder / original_name
        original_path.write_bytes(data)                                   # 2 store the original
        markdown, title = convert_to_markdown(original_path, stem)        # 1 convert
        (folder / md_name).write_text(markdown, encoding="utf-8")         # 2 store the distillation

        if options.strategy == "sections":                                # 3 chunk
            chunks = chunk_by_sections(markdown, level=options.level)
        else:
            chunks = chunk_by_chars(markdown, size=options.size, overlap=options.overlap)

        collection = vectorstore.collection_for(assistant_id)             # 4 insert
        ingested_at = date.today().isoformat()
        inserted, first_error = 0, None
        for number, chunk in enumerate(chunks):
            result = vectorstore.insert(collection, chunk, {
                "source": doc_id,
                "doc_url": doc_url,
                "md_url": md_url,
                "title": title,
                "chunk_number": number,
                "chunking_strategy": options.label(),
                "ingested_at": ingested_at,
            })
            if result["ok"]:
                inserted += 1
            elif first_error is None:
                first_error = result["error"]
        if inserted == 0:
            raise HTTPException(status_code=502, detail=f"No chunk could be inserted: {first_error}")
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)       # leave no half-ingested document behind
        raise

    record = {
        "id": doc_id,
        "filename": Path(upload_name or original_name).name,
        "title": title,
        "doc_url": doc_url,
        "md_url": md_url,
        "size": len(data),
        "chars": len(markdown),
        "chunks": len(chunks),
        "inserted": inserted,
        "failed": len(chunks) - inserted,
        "strategy": options.label(),
        "ingested_at": ingested_at,
    }
    if options.strategy == "sections" and len(chunks) == 1 and len(markdown) > 3000:
        record["warning"] = (
            f"No headings at level {options.level} were found, so the whole document "
            f"({len(markdown)} characters) became ONE chunk. Use 'chars' or another heading level."
        )
    return record
