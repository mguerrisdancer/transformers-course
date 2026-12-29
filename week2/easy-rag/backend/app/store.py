"""Assistant persistence: one JSON file (as in Week 1), guarded by a lock.

The vectors do NOT live here (they live in the collections-manager store). This file
keeps the assistants' settings and the list of documents ingested into each one.
"""
import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException

from . import config

_lock = threading.RLock()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load() -> dict:
    path = config.assistants_file()
    config.data_dir().mkdir(parents=True, exist_ok=True)
    if not path.exists():
        return {"assistants": []}
    try:
        store = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=500, detail="Assistant store JSON is corrupt.") from exc
    if not isinstance(store, dict) or not isinstance(store.get("assistants"), list):
        raise HTTPException(status_code=500, detail="Assistant store has an invalid shape.")
    return store


def save(store: dict) -> None:
    directory = config.data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(prefix="assistants-", suffix=".json", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(store, file, indent=2)
            file.write("\n")
        Path(temp_path).replace(config.assistants_file())
    except Exception:
        Path(temp_path).unlink(missing_ok=True)
        raise


def find(store: dict, assistant_id: str) -> dict:
    for assistant in store["assistants"]:
        if assistant["id"] == assistant_id:
            return assistant
    raise HTTPException(status_code=404, detail="Assistant not found.")


class transaction:
    """`with store.transaction() as s:` loads, lets you mutate, then saves, all under the lock."""

    def __enter__(self) -> dict:
        _lock.acquire()
        self.store = load()
        return self.store

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            if exc_type is None:
                save(self.store)
        finally:
            _lock.release()


def read() -> dict:
    with _lock:
        return load()
