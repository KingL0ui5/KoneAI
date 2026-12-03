"""A small JSON file store. Enough for a demo; swap for a database when there are accounts."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from app.config import settings

_lock = threading.Lock()


def _path(kind: str, key: str) -> Path:
    safe = "".join(c for c in key if c.isalnum() or c in "-_")
    d = Path(settings().data_dir) / kind
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{safe}.json"


def load(kind: str, key: str) -> dict | None:
    p = _path(kind, key)
    if not p.exists():
        return None
    with _lock:
        return json.loads(p.read_text())


def save(kind: str, key: str, value: dict) -> None:
    p = _path(kind, key)
    with _lock:
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(value, indent=1))
        tmp.replace(p)


def all_of(kind: str) -> list[dict]:
    d = Path(settings().data_dir) / kind
    if not d.exists():
        return []
    with _lock:
        return [json.loads(p.read_text()) for p in sorted(d.glob("*.json"))]
