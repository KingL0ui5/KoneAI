"""One JSON file as the database: enough for a demo, and one module to swap for a real one later."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from kone_api.config import STORE_FILE

# scenes and briefs (by scene id), quotes, jobs, reports (by MJCF hash), credits (by account),
# checkouts (by Creem checkout id), products (Creem ids), web (cached Keenable results), feedback (by scene id),
# users (by email: account_id, salt, hash, created_at), auth (the token signing secret when AUTH_SECRET is not set),
# training (paid unlocks, by scene id)
store: dict[str, dict] = {k: {} for k in ("scenes", "briefs", "quotes", "jobs", "reports", "credits", "checkouts", "products", "web",
                                          "feedback", "users", "auth", "training")}
if STORE_FILE.is_file():
    store.update(json.loads(STORE_FILE.read_text()))
scenes, briefs, quotes, jobs, reports = (store[k] for k in ("scenes", "briefs", "quotes", "jobs", "reports"))


def save() -> None:
    tmp = STORE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(store))
    tmp.replace(STORE_FILE)


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
