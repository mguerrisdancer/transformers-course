import shutil
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import chat, config, ingestion, store, vectorstore
from .templating import fill_template

load_dotenv()
vectorstore.configure_embeddings()

BASE_DIR = Path(__file__).resolve().parents[2]
FRONTEND_DIR = BASE_DIR / "frontend"

app = FastAPI(title="EASY-RAG")
app.include_router(chat.router)

DEFAULT_SYSTEM_PROMPT = "Answer using only the context. If it is not there, say you don't know."
DEFAULT_TEMPLATE = "Context:\n----\n{context}\n----\n\nQuestion: {user_input}"


class AssistantCreateRequest(BaseModel):
    name: str = Field(min_length=1)
    system_prompt: str = Field(min_length=1)
    prompt_template: str = Field(min_length=1)
    top_k: int | None = Field(default=None, ge=1, le=20)
    threshold: float | None = Field(default=None, ge=0.0, le=1.0)


class AssistantUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    system_prompt: str | None = Field(default=None, min_length=1)
    prompt_template: str | None = Field(default=None, min_length=1)
    top_k: int | None = Field(default=None, ge=1, le=20)
    threshold: float | None = Field(default=None, ge=0.0, le=1.0)


def validate_template(template: str) -> None:
    try:
        fill_template(template, "", "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def public_assistant(assistant: dict) -> dict:
    documents = assistant.get("documents", [])
    return {
        "id": assistant["id"],
        "name": assistant["name"],
        "system_prompt": assistant["system_prompt"],
        "prompt_template": assistant["prompt_template"],
        "top_k": assistant["top_k"],
        "threshold": assistant["threshold"],
        "documents": documents,
        "chunk_count": sum(d.get("inserted", 0) for d in documents),
        "created_at": assistant["created_at"],
        "updated_at": assistant["updated_at"],
    }


@app.get("/api/config")
def get_config():
    return {**config.defaults(), "system_prompt": DEFAULT_SYSTEM_PROMPT, "prompt_template": DEFAULT_TEMPLATE}


@app.get("/api/assistants")
def list_assistants():
    return {"assistants": [public_assistant(a) for a in store.read()["assistants"]]}


@app.post("/api/assistants")
def create_assistant(request: AssistantCreateRequest):
    name = request.name.strip()
    system_prompt = request.system_prompt.strip()
    prompt_template = request.prompt_template.strip()
    if not name or not system_prompt or not prompt_template:
        raise HTTPException(status_code=400, detail="Name, system prompt, and template are required.")
    validate_template(prompt_template)

    defaults = config.defaults()
    timestamp = store.now_iso()
    assistant = {
        "id": str(uuid4()),
        "name": name,
        "system_prompt": system_prompt,
        "prompt_template": prompt_template,
        "top_k": request.top_k if request.top_k is not None else defaults["top_k"],
        "threshold": request.threshold if request.threshold is not None else defaults["threshold"],
        "documents": [],
        "created_at": timestamp,
        "updated_at": timestamp,
    }
    with store.transaction() as data:
        data["assistants"].append(assistant)
    return public_assistant(assistant)


@app.patch("/api/assistants/{assistant_id}")
def update_assistant(assistant_id: str, request: AssistantUpdateRequest):
    changes = request.model_dump(exclude_none=True)
    for field in ("name", "system_prompt", "prompt_template"):
        if field in changes:
            changes[field] = changes[field].strip()
            if not changes[field]:
                raise HTTPException(status_code=400, detail=f"{field} cannot be empty.")
    if "prompt_template" in changes:
        validate_template(changes["prompt_template"])
    with store.transaction() as data:
        assistant = store.find(data, assistant_id)
        assistant.update(changes)
        assistant["updated_at"] = store.now_iso()
        result = public_assistant(assistant)
    return result


@app.delete("/api/assistants/{assistant_id}")
def delete_assistant(assistant_id: str):
    with store.transaction() as data:
        store.find(data, assistant_id)
        data["assistants"] = [a for a in data["assistants"] if a["id"] != assistant_id]
    # Originals and distillations go. The collections manager has only three functions
    # (no delete_collection), so this assistant's vectors stay orphaned in the
    # collections store until the volume is wiped.
    shutil.rmtree(config.static_dir() / assistant_id, ignore_errors=True)
    return {"ok": True}


@app.post("/api/assistants/{assistant_id}/documents")
async def upload_document(
    assistant_id: str,
    file: UploadFile = File(...),
    strategy: str | None = Form(None),
    size: int | None = Form(None),
    overlap: int | None = Form(None),
    level: int | None = Form(None),
):
    store.find(store.read(), assistant_id)            # 404 early
    defaults = config.defaults()
    options = ingestion.ChunkOptions(
        strategy=strategy or defaults["chunk_strategy"],
        size=size if size is not None else defaults["chunk_size"],
        overlap=overlap if overlap is not None else defaults["chunk_overlap"],
        level=level if level is not None else defaults["chunk_level"],
    )
    data = await file.read(config.max_upload_bytes() + 1)
    # Embedding every chunk takes a while: run it in a worker thread, not on the event loop.
    record = await run_in_threadpool(ingestion.ingest_document, assistant_id, file.filename or "", data, options)
    with store.transaction() as stored:
        assistant = store.find(stored, assistant_id)
        assistant["documents"].append({k: v for k, v in record.items() if k != "warning"})
        assistant["updated_at"] = store.now_iso()
        result = public_assistant(assistant)
    return {"assistant": result, "ingestion": record}


@app.get("/static/{file_path:path}")
def serve_static(file_path: str):
    """Originals and markdown distillations, so every chunk can link back to its source."""
    base = config.static_dir().resolve()
    target = (base / file_path).resolve()
    if base not in target.parents or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found.")
    headers = {"X-Content-Type-Options": "nosniff"}
    if target.suffix.lower() in {".md", ".txt", ".csv"}:
        return FileResponse(target, media_type="text/plain; charset=utf-8", headers=headers)
    return FileResponse(target, headers=headers)


if FRONTEND_DIR.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIR), name="assets")


@app.get("/{full_path:path}")
def serve_frontend(full_path: str):
    index = FRONTEND_DIR / "index.html"
    if not index.exists():
        raise HTTPException(status_code=404, detail="Frontend not found")
    return FileResponse(index)
