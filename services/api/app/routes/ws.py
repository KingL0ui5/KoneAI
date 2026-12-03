"""Live sim sessions: the backend issues a short-lived token, then the browser streams sim_state/v1 over a
WebSocket and sends sim_input/v1 (drags, pushes, spawned items) back."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import time
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from app.config import settings
from app.jobs import queue
from app.jobs.pricing import config_hash
from app.routes.simulations import load_scene
from app.sim.cell import CTRL_DT, CellSim, PlannerParams

router = APIRouter()

MAX_SESSIONS = 4
TTL_S = 30 * 60
_sessions: dict[str, dict] = {}


def _token(session_id: str, expires: int) -> str:
    return hmac.new(settings().session_secret.encode(), f"{session_id}.{expires}".encode(), hashlib.sha256).hexdigest()


class StartSession(BaseModel):
    scene_id: str


@router.post("/api/sessions")
def start_session(body: StartSession) -> dict:
    scene = load_scene(body.scene_id)
    job = queue.latest(scene.scene_id, done_only=True)
    if job is None:
        raise HTTPException(409, "Finish practice runs first: the live cell runs the planner they tuned")
    now = time.time()
    for sid in [s for s, v in _sessions.items() if v["expires"] < now or (not v["connected"] and now - v["created"] > 60)]:
        _sessions.pop(sid, None)
    if len(_sessions) >= MAX_SESSIONS:
        raise HTTPException(429, "All live sim slots are in use; try again in a minute")
    session_id = f"sess_{uuid.uuid4().hex[:8]}"
    expires = int(now + TTL_S)
    _sessions[session_id] = {"scene_id": scene.scene_id, "params": job["policy"]["params"], "expires": expires, "created": now, "connected": False}
    base = settings().public_api_url.replace("http", "ws", 1)
    return {
        "schema": "session/v1",
        "session_id": session_id,
        "scene_id": scene.scene_id,
        "scene_revision": scene.revision,
        "wss_url": f"{base}/ws/{session_id}",
        "token": _token(session_id, expires),
        "expires_at": datetime.fromtimestamp(expires, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "policy": {"type": "motion_planner", "job_id": job["job_id"], "params": job["policy"]["params"], "stale": job["config_hash"] != config_hash(scene)},
    }


def _apply(sim: CellSim, event: dict) -> None:
    kind = event.get("type")
    if kind == "drag":
        sim.drag(event["body"], event["target_pos"])
    elif kind == "release":
        sim.drop(event["body"])
    elif kind == "push":
        f, dur = event.get("force", [0, 0, 0]), float(event.get("duration_s", 0.1))
        sim.push(event["body"], [v * dur for v in f])
    elif kind == "shove":
        i = sim.index(event["body"])
        if i is not None:
            dx, dy = event.get("dir", [1, 0])[:2]
            sim.push(event["body"], [sim.items[i].mass * 1.8 * dx, sim.items[i].mass * 1.8 * dy, 0])
    elif kind == "spawn":
        sim.spawn(event.get("item_id"), event.get("pos", [1.5, 0, 1.2]))


@router.websocket("/ws/{session_id}")
async def live(ws: WebSocket, session_id: str, token: str = "") -> None:
    session = _sessions.get(session_id)
    if session is None or session["expires"] < time.time() or not hmac.compare_digest(token, _token(session_id, session["expires"])) or session["connected"]:
        await ws.close(code=4401)
        return
    await ws.accept()
    session["connected"] = True
    scene = load_scene(session["scene_id"])

    def build() -> CellSim:
        return CellSim(scene, PlannerParams(**session["params"]), spares_per_item=2)

    sim = build()
    inbox: asyncio.Queue = asyncio.Queue()

    async def reader() -> None:
        try:
            while True:
                await inbox.put(await ws.receive_json())
        except (WebSocketDisconnect, RuntimeError):
            await inbox.put(None)

    task = asyncio.create_task(reader())
    try:
        await ws.send_json(sim.manifest())
        loop = asyncio.get_running_loop()
        next_tick, k = loop.time(), 0
        while time.time() < session["expires"]:
            while not inbox.empty():
                msg = inbox.get_nowait()
                if msg is None:
                    return
                for event in msg.get("events", []):
                    if event.get("type") == "reset":
                        sim = build()
                        await ws.send_json(sim.manifest())
                    else:
                        try:
                            _apply(sim, event)
                        except (KeyError, TypeError, ValueError):
                            pass
            sim.step()
            k += 1
            if k % 2 == 0:
                await ws.send_json({"schema": "sim_state/v1", "session_id": session_id, **sim.state()})
            next_tick += CTRL_DT
            delay = next_tick - loop.time()
            if delay < -0.5:  # fell behind (e.g. the tab was paused): don't try to catch up
                next_tick = loop.time()
            await asyncio.sleep(max(0.0, delay))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        task.cancel()
        _sessions.pop(session_id, None)
