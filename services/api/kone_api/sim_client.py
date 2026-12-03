"""Backend -> sim server: create live sessions, sign browser tokens, run the validation suite."""

from __future__ import annotations

import hashlib
import hmac
import time
from datetime import datetime, timezone

import httpx

from kone_api import config

_HEADERS = {"X-Internal-Token": config.SIM_SECRET}


def sim_token(session_id: str, ttl: int = 900) -> tuple[str, int]:
    """Short-lived token the browser presents to the sim server; the sim server checks the same HMAC."""
    exp = int(time.time()) + ttl
    sig = hmac.new(config.SIM_SECRET.encode(), f"{session_id}.{exp}".encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}", exp


async def create_session(session_id: str, scene: dict, mode: str = "live") -> dict:
    """``mode`` "edit" parks the arm so the customer can arrange the station; "live" runs the controller."""
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post(f"{config.SIM_URL}/sessions", json={"session_id": session_id, "scene": scene, "mode": mode},
                         headers=_HEADERS)
        r.raise_for_status()
    token, exp = sim_token(session_id)
    return {"schema": "session/v1", "session_id": session_id, "scene_id": scene["scene_id"], "scene_revision": scene["revision"],
            "wss_url": f"{config.SIM_PUBLIC_WS}/ws/{session_id}", "token": token,
            "expires_at": datetime.fromtimestamp(exp, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mode": mode, "policy": r.json().get("controller")}


async def run_validation(scene: dict, episodes: int, job_id: str) -> dict:
    async with httpx.AsyncClient(timeout=900) as c:
        r = await c.post(f"{config.SIM_URL}/validate", headers=_HEADERS, json={"scene": scene, "episodes": episodes, "job_id": job_id})
        r.raise_for_status()
    return r.json()
