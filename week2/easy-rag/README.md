# EASY-RAG

Dynamic RAG assistant: upload documents to an assistant, they are converted, chunked and embedded into that assistant's own collection, and every chat message is answered from the chunks that are similar enough to the question. Each answer shows which chunks were used (with similarity and a link to the source) and how many tokens it cost. If nothing is similar enough, the app refuses honestly and does not call the model.

Built on the Exercise 1 app (EASY-ASSISTANT): same FastAPI backend, same vanilla HTML/CSS/JS frontend, same `{context}` / `{user_input}` prompt template. What changes is that the context is no longer the whole file but the top-K chunks above a threshold.

## How it works

**Ingestion** (on upload): `markitdown` converts the file to Markdown → original and `.md` are stored under `/static` → the Markdown is chunked (`chars` sliding window, or `sections` by Markdown headings) → chunks are inserted into the assistant's collection with metadata (document URL, title, markdown URL, chunk number, chunking strategy, ingestion date).

**Query** (each chat message): the latest user message is the query → top-K chunks from that assistant's collection → chunks below the threshold are dropped → the surviving chunks are formatted with provenance (`[title · chunk n · similarity s]`) and placed in `{context}` → the filled prompt goes to the LLM. If no chunk passes, the app answers with a fixed "I don't know" message that includes the best similarity and the threshold, and makes no model call (0 tokens).

Vector storage uses the course `collections-manager` (`./collections-manager`, copied into this folder). Only `backend/app/vectorstore.py` imports it. Assistant metadata and the document list stay in a JSON file; there is no new database.

## Features

- Assistants with their own system prompt, prompt template, **top-K** and **threshold** (editable at any time in the UI)
- Upload `.pdf .docx .pptx .xlsx .txt .md .csv` (max 25 MB by default); several documents per assistant
- Chunking chosen per upload: strategy, size, overlap, heading level
- Original and Markdown served from `/static`, linked from the document list and from every source
- Streaming answers via `POST /api/chat/stream`
- Under each answer: used and discarded chunks (source link, chunk number, similarity, expandable text) plus `prompt_tokens` / `completion_tokens`
- Side panel with the exact prompt sent and the `prompt_tokens` of every turn

## Configuration

```bash
cp .env.example .env
```

| Variable | Default | Meaning |
|---|---|---|
| `OPENAI_BASE_URL` | `http://host.docker.internal:11434/v1` | Chat model endpoint (Ollama) |
| `OPENAI_API_KEY` | `ollama` | Dummy key for Ollama |
| `OPENAI_MODEL` | `qwen3:1.7b` | Chat model |
| `OPENAI_ENDPOINT` | same as `OPENAI_BASE_URL` | Embeddings endpoint |
| `EMBED_MODEL` | `nomic-embed-text` | Embedding model |
| `TOP_K` | `4` | Default K for new assistants |
| `THRESHOLD` | `0.7` | Default minimum similarity for new assistants |
| `CHUNK_STRATEGY` / `CHUNK_SIZE` / `CHUNK_OVERLAP` / `CHUNK_LEVEL` | `chars` / `800` / `400` / `2` | Default chunking shown in the UI |
| `MAX_UPLOAD_MB` | `25` | Upload size limit |
| `REFUSAL_MESSAGE` | built-in text | Message shown when nothing passes the threshold |
| `ASSISTANT_DATA_DIR` | `/data` | Where data lives (Docker volume `assistant-data`) |

Never commit `.env`.

## Ollama

```bash
ollama pull qwen3:1.7b
ollama pull nomic-embed-text
```

To reach Ollama from the Docker container it must listen on `0.0.0.0`:

```bash
OLLAMA_HOST=0.0.0.0:11434 ollama serve
```

Ollama's default context window is about 2048 tokens. With K=4 and 800-character chunks the prompt is around 1000 tokens, so it fits; raising K or the chunk size can silently truncate the prompt.

## Run with Docker

```bash
docker compose up --build
```

Open `http://localhost:6662`.

## Run locally without Docker

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt        # run from this folder: ./collections-manager is a relative path
cd backend
ASSISTANT_DATA_DIR=../assistant-data \
OPENAI_BASE_URL=http://localhost:11434/v1 OPENAI_ENDPOINT=http://localhost:11434/v1 \
OPENAI_API_KEY=ollama OPENAI_MODEL=qwen3:1.7b EMBED_MODEL=nomic-embed-text \
uvicorn app.main:app --port 6662
```

## Choosing chunking, K and threshold

These values depend on the model and on the documents, so calibrate them with your own questions: the UI shows the similarity of every retrieved chunk, including the discarded ones.

What I measured with `nomic-embed-text` and a 62-page Spanish PDF (about 94,000 characters):

| Chunking | Chunks | Block "Tienda avanzada … 34€" in one chunk? | `prompt_tokens` |
|---|---|---|---|
| chars 800 / overlap 100 | 135 | no | 1199 |
| chars 400 / overlap 50 | 269 | no | 561 |
| **chars 800 / overlap 400** | 236 | **yes** | 974 |

The overlap has to be longer than the span of text that must stay together (here about 350 characters between a title and its price). The `sections` strategy only helps when the converted Markdown has headings; a PDF usually has none and gives one giant chunk (the UI warns about it).

Threshold 0.7 separates questions answered by the guide (0.79–0.84) from unrelated ones (up to about 0.62). The cost is that a legitimate question with weaker matches (0.598 in my test) is refused, so one threshold does not fit every case.

## Limitations

- `collections-manager` has no delete operation: deleting an assistant removes it from the app but leaves its vectors in the store.
- Ids are `<document id>::<chunk number>`; each upload gets a unique document id, so re-uploading the same file creates a second copy.
- The user message alone is the query, with no history: a follow-up such as "and the Premium one?" retrieves poorly.
- The chunker works on characters, not on tokens or sentences.

## Tests

`backend/tests/test_templating.py` covers the prompt template filling inherited from Exercise 1.
