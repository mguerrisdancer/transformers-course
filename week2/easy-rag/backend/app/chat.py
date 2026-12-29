"""Chat: retrieve -> fill the template -> generate, or refuse honestly.

Same shape as Exercise 1 (bare history + the template filled only on the latest
user message); the only thing that changed is where {context} comes from: not a
pasted file, but the chunks the collection chose for THIS question.
"""
import json
import os
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from openai import OpenAI, OpenAIError
from pydantic import BaseModel, Field

from . import config, retrieval, store
from .templating import fill_template

router = APIRouter()


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1)


class ChatRequest(BaseModel):
    assistant_id: str = Field(min_length=1)
    messages: list[ChatMessage] = Field(min_length=1)


def get_client() -> tuple[OpenAI, str]:
    base_url = os.getenv("OPENAI_BASE_URL")
    api_key = os.getenv("OPENAI_API_KEY")
    model = os.getenv("OPENAI_MODEL")
    missing = [
        name for name, value in (
            ("OPENAI_BASE_URL", base_url), ("OPENAI_API_KEY", api_key), ("OPENAI_MODEL", model),
        ) if not value
    ]
    if missing:
        raise HTTPException(status_code=500, detail=f"Missing required environment variables: {', '.join(missing)}")
    return OpenAI(base_url=base_url, api_key=api_key), model


def refusal_text(retrieved: dict) -> str:
    if retrieved["collection_size"] == 0:
        return "I don't know: this assistant has no documents yet. Upload one first."
    best = max((c["similarity"] for c in retrieved["chunks"]), default=None)
    detail = f" (best match {best:.3f}, below the threshold {retrieved['threshold']:.3f})" if best is not None else ""
    return config.refusal_message() + detail


def prepare_turn(request: ChatRequest) -> dict:
    """Everything that happens BEFORE the model is called."""
    assistant = store.find(store.read(), request.assistant_id)
    latest = request.messages[-1]
    if latest.role != "user":
        raise HTTPException(status_code=400, detail="Latest message must be a user message.")
    history = [message.model_dump() for message in request.messages[:-1]]

    # Dynamic augmentation: the user's message IS the query.
    retrieved = retrieval.retrieve(assistant["id"], latest.content, assistant["top_k"], assistant["threshold"])

    if retrieved["used"] == 0:
        # Honest refusal: nothing passed the threshold, so the model is not even called.
        return {"refused": True, "answer": refusal_text(retrieved), "retrieval": retrieved,
                "messages_sent": [], "filled_prompt": ""}

    context = retrieval.format_context(retrieved["chunks"])
    try:
        filled_prompt = fill_template(assistant["prompt_template"], context, latest.content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    messages = [
        {"role": "system", "content": assistant["system_prompt"]},
        *history,
        {"role": "user", "content": filled_prompt},
    ]
    return {"refused": False, "answer": None, "retrieval": retrieved,
            "messages_sent": messages, "filled_prompt": filled_prompt}


def sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("/api/chat")
def chat(request: ChatRequest):
    turn = prepare_turn(request)
    if turn["refused"]:
        return {**turn, "usage": None}
    client, model = get_client()
    try:
        completion = client.chat.completions.create(model=model, messages=turn["messages_sent"], stream=False)
    except OpenAIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    usage = completion.usage.model_dump() if completion.usage else None
    return {**turn, "answer": completion.choices[0].message.content or "", "usage": usage}


@router.post("/api/chat/stream")
def chat_stream(request: ChatRequest):
    turn = prepare_turn(request)
    client, model = (None, None) if turn["refused"] else get_client()

    def stream_events():
        # 1) what retrieval chose (and dropped): the UI shows it next to the answer
        yield sse_event("retrieval", turn["retrieval"])
        if turn["refused"]:
            yield sse_event("token", {"content": turn["answer"]})
            yield sse_event("done", {"messages_sent": [], "filled_prompt": "", "refused": True})
            return
        try:
            stream = client.chat.completions.create(
                model=model, messages=turn["messages_sent"], stream=True,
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
            yield sse_event("done", {"messages_sent": turn["messages_sent"],
                                     "filled_prompt": turn["filled_prompt"], "refused": False})
        except Exception as exc:  # includes OpenAIError
            yield sse_event("error", {"detail": str(exc)})

    return StreamingResponse(
        stream_events(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
