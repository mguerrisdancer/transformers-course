# EASY-ASSISTANT

Simple RAG chat app with a vanilla HTML/CSS/JavaScript frontend and a FastAPI backend proxying requests to an OpenAI-compatible chat completions API.

The app is configured for local Ollama by default. The browser never calls the model directly. It sends assistant id plus plain chat history to FastAPI, and FastAPI fills the selected assistant's prompt template for the current user message only.

## Features

- Streaming chat responses via `POST /api/chat/stream`
- Assistant create/list/delete
- One `.txt` or `.md` UTF-8 document per assistant, max 1 MB
- Document replacement by uploading a new file
- Persistent assistant metadata and documents in the Docker volume `assistant-data`
- Transparency panel showing the exact filled prompt, messages sent to the model, and usage token counts for each turn

## Configuration

Copy the example file:

```bash
cp .env.example .env
```

Defaults:

```env
OPENAI_BASE_URL=http://host.docker.internal:11434/v1
OPENAI_API_KEY=ollama
OPENAI_MODEL=qwen3:1.7b
ASSISTANT_DATA_DIR=/data
```

Model settings come from `.env` only.

## Ollama

Pull the default model:

```bash
ollama pull qwen3:1.7b
```

When running the app in Docker, Ollama must listen on `0.0.0.0`, not only `127.0.0.1`, so the container can reach it through `host.docker.internal`.

One way to start Ollama for this setup is:

```bash
OLLAMA_HOST=0.0.0.0:11434 ollama serve
```

## Run With Docker

```bash
docker compose up --build
```

Open:

```text
http://localhost:6662
```

## Run Locally Without Docker

Use a local data directory instead of `/data`:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
ASSISTANT_DATA_DIR=./assistant-data uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 6662
```

Open:

```text
http://localhost:6662
```

## Prompt Filling

Each assistant has:

- `name`
- `system_prompt`
- `prompt_template`
- optional document

The template must contain both placeholders:

```text
{context}
{user_input}
```

On every user turn, the backend reads the assistant's whole document and fills only the latest user message:

```text
{context} = whole uploaded document, or empty string
{user_input} = current user message
```

Earlier turns remain plain user/assistant messages. The frontend history also stores the user's plain text, never the filled prompt.

## API

- `GET /api/assistants`
- `POST /api/assistants`
- `DELETE /api/assistants/{assistant_id}`
- `POST /api/assistants/{assistant_id}/document`
- `POST /api/chat/stream`
- `POST /api/chat`

Chat requests carry the selected assistant id from the frontend:

```json
{
  "assistant_id": "assistant-uuid",
  "messages": [
    { "role": "user", "content": "Plain user text" }
  ]
}
```

## Manual Check

1. Start Ollama on `0.0.0.0:11434` and pull `qwen3:1.7b`.
2. Start the app with `docker compose up --build`.
3. Open `http://localhost:6662`.
4. Try creating an assistant with a template missing `{context}` or `{user_input}` and confirm it is rejected.
5. Create a valid assistant.
6. Upload a `.txt` or `.md` document under 1 MB.
7. Ask a question and confirm the answer streams.
8. Confirm the transparency panel shows the exact filled prompt and token counts.
9. Restart the container and confirm the assistant and document remain available.
