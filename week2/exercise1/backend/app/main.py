import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from openai import OpenAI, OpenAIError
from pydantic import BaseModel, Field

from .templating import fill_template


load_dotenv()

BASE_DIR = Path(__file__).resolve().parents[2]
FRONTEND_DIR = BASE_DIR / "frontend"

app = FastAPI(title="EASY-ASSISTANT")

MAX_DOCUMENT_BYTES = 1024 * 1024
ALLOWED_DOCUMENT_SUFFIXES = {".txt", ".md"}
DATA_DIR = Path(os.getenv("ASSISTANT_DATA_DIR", "/data"))
ASSISTANTS_FILE = DATA_DIR / "assistants.json"
DOCUMENTS_DIR = DATA_DIR / "documents"


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1)


class ChatRequest(BaseModel):
    assistant_id: str = Field(min_length=1)
    messages: list[ChatMessage] = Field(min_length=1)


class AssistantCreateRequest(BaseModel):
    name: str = Field(min_length=1)
    system_prompt: str = Field(min_length=1)
    prompt_template: str = Field(min_length=1)


def get_client() -> tuple[OpenAI, str]:
    base_url = os.getenv("OPENAI_BASE_URL")
    api_key = os.getenv("OPENAI_API_KEY")
    model = os.getenv("OPENAI_MODEL")

    missing = [
        name
        for name, value in (
            ("OPENAI_BASE_URL", base_url),
            ("OPENAI_API_KEY", api_key),
            ("OPENAI_MODEL", model),
        )
        if not value
    ]
    if missing:
        raise HTTPException(
            status_code=500,
            detail=f"Missing required environment variables: {', '.join(missing)}",
        )

    return OpenAI(base_url=base_url, api_key=api_key), model


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_data_dir() -> None:
    DOCUMENTS_DIR.mkdir(parents=True, exist_ok=True)


def empty_store() -> dict:
    return {"assistants": []}


def load_store() -> dict:
    ensure_data_dir()
    if not ASSISTANTS_FILE.exists():
        return empty_store()
    try:
        with ASSISTANTS_FILE.open("r", encoding="utf-8") as file:
            store = json.load(file)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=500, detail="Assistant store JSON is corrupt.") from exc
    if not isinstance(store, dict) or not isinstance(store.get("assistants"), list):
        raise HTTPException(status_code=500, detail="Assistant store has an invalid shape.")
    return store


def save_store(store: dict) -> None:
    ensure_data_dir()
    fd, temp_path = tempfile.mkstemp(prefix="assistants-", suffix=".json", dir=DATA_DIR)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(store, file, indent=2)
            file.write("\n")
        Path(temp_path).replace(ASSISTANTS_FILE)
    except Exception:
        Path(temp_path).unlink(missing_ok=True)
        raise


def validate_template(template: str) -> None:
    try:
        fill_template(template, "", "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def get_assistant(store: dict, assistant_id: str) -> dict:
    for assistant in store["assistants"]:
        if assistant["id"] == assistant_id:
            return assistant
    raise HTTPException(status_code=404, detail="Assistant not found.")


def public_assistant(assistant: dict) -> dict:
    return {
        "id": assistant["id"],
        "name": assistant["name"],
        "system_prompt": assistant["system_prompt"],
        "prompt_template": assistant["prompt_template"],
        "document": assistant.get("document"),
        "created_at": assistant["created_at"],
        "updated_at": assistant["updated_at"],
    }


def read_document_context(assistant: dict) -> str:
    document = assistant.get("document")
    if not document:
        return ""
    path = DATA_DIR / document["path"]
    if not path.exists():
        raise HTTPException(status_code=500, detail="Assistant document is missing on disk.")
    return path.read_text(encoding="utf-8")


def prepare_messages(request: ChatRequest) -> tuple[list[dict], str]:
    store = load_store()
    assistant = get_assistant(store, request.assistant_id)
    latest = request.messages[-1]
    if latest.role != "user":
        raise HTTPException(status_code=400, detail="Latest message must be a user message.")

    history = [message.model_dump() for message in request.messages[:-1]]
    for message in history:
        if message["role"] not in {"user", "assistant"}:
            raise HTTPException(status_code=400, detail="History must contain only user and assistant messages.")

    context = read_document_context(assistant)
    try:
        filled_prompt = fill_template(assistant["prompt_template"], context, latest.content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    model_messages = [
        {"role": "system", "content": assistant["system_prompt"]},
        *history,
        {"role": "user", "content": filled_prompt},
    ]
    return model_messages, filled_prompt


@app.get("/api/assistants")
def list_assistants():
    store = load_store()
    return {"assistants": [public_assistant(assistant) for assistant in store["assistants"]]}


@app.post("/api/assistants")
def create_assistant(request: AssistantCreateRequest):
    name = request.name.strip()
    system_prompt = request.system_prompt.strip()
    prompt_template = request.prompt_template.strip()
    if not name or not system_prompt or not prompt_template:
        raise HTTPException(status_code=400, detail="Name, system prompt, and template are required.")
    validate_template(prompt_template)

    timestamp = now_iso()
    assistant = {
        "id": str(uuid4()),
        "name": name,
        "system_prompt": system_prompt,
        "prompt_template": prompt_template,
        "document": None,
        "created_at": timestamp,
        "updated_at": timestamp,
    }
    store = load_store()
    store["assistants"].append(assistant)
    save_store(store)
    return public_assistant(assistant)


@app.delete("/api/assistants/{assistant_id}")
def delete_assistant(assistant_id: str):
    store = load_store()
    assistant = get_assistant(store, assistant_id)
    document = assistant.get("document")
    if document:
        (DATA_DIR / document["path"]).unlink(missing_ok=True)
    store["assistants"] = [item for item in store["assistants"] if item["id"] != assistant_id]
    save_store(store)
    return {"ok": True}


@app.post("/api/assistants/{assistant_id}/document")
async def upload_document(assistant_id: str, file: UploadFile = File(...)):
    filename = Path(file.filename or "").name
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_DOCUMENT_SUFFIXES:
        raise HTTPException(status_code=400, detail="Document must be a .txt or .md file.")

    data = await file.read(MAX_DOCUMENT_BYTES + 1)
    if len(data) > MAX_DOCUMENT_BYTES:
        raise HTTPException(status_code=400, detail="Document must be 1 MB or smaller.")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="Document must be UTF-8 text.") from exc

    store = load_store()
    assistant = get_assistant(store, assistant_id)
    old_document = assistant.get("document")
    if old_document:
        (DATA_DIR / old_document["path"]).unlink(missing_ok=True)

    document_path = DOCUMENTS_DIR / f"{assistant_id}{suffix}"
    document_path.write_text(text, encoding="utf-8")
    assistant["document"] = {
        "filename": filename,
        "path": str(document_path.relative_to(DATA_DIR)),
        "size": len(data),
        "content_type": file.content_type or "text/plain",
    }
    assistant["updated_at"] = now_iso()
    save_store(store)
    return public_assistant(assistant)


@app.post("/api/chat")
def chat(request: ChatRequest):
    client, model = get_client()
    messages, filled_prompt = prepare_messages(request)

    try:
        completion = client.chat.completions.create(
            model=model,
            messages=messages,
            stream=False,
        )
    except OpenAIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    answer = completion.choices[0].message.content or ""
    usage = completion.usage.model_dump() if completion.usage else None

    return {
        "answer": answer,
        "messages_sent": messages,
        "filled_prompt": filled_prompt,
        "usage": usage,
    }


def sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@app.post("/api/chat/stream")
def chat_stream(request: ChatRequest):
    client, model = get_client()
    messages, filled_prompt = prepare_messages(request)

    def stream_events():
        try:
            stream = client.chat.completions.create(
                model=model,
                messages=messages,
                stream=True,
                stream_options={"include_usage": True},
            )

            for chunk in stream:
                if chunk.usage:
                    yield sse_event("usage", chunk.usage.model_dump())

                if not chunk.choices:
                    continue

                content = chunk.choices[0].delta.content
                if content:
                    yield sse_event("token", {"content": content})

            yield sse_event("done", {"messages_sent": messages, "filled_prompt": filled_prompt})
        except OpenAIError as exc:
            yield sse_event("error", {"detail": str(exc)})
        except Exception as exc:
            yield sse_event("error", {"detail": str(exc)})

    return StreamingResponse(
        stream_events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


if FRONTEND_DIR.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIR), name="assets")


@app.get("/{full_path:path}")
def serve_frontend(full_path: str):
    index = FRONTEND_DIR / "index.html"
    if not index.exists():
        raise HTTPException(status_code=404, detail="Frontend not found")
    return FileResponse(index)
