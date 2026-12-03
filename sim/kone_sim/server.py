"""Live sim server (runs on the GPU/CPU machine): one StationSim per session, streamed over a WebSocket.

    uv run uvicorn kone_sim.server:app --port 8100

A session is either "live" (the controller drives the arm) or "edit" (the arm is parked while the customer arranges
the station). Sends ``sim_manifest/v1`` once (geometry of every body, and again after a spawn), then ``sim_state/v1`` at ~25 Hz.
Accepts ``sim_input/v1``. Connections need a short-lived token signed by the backend with SIM_TOKEN_SECRET.
Robots drawn from meshes list them in the manifest; the browser fetches the vertex data once from
``GET /sessions/{sid}/meshes?token=...`` (same token as the WebSocket).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import time
from concurrent.futures import ProcessPoolExecutor

from fastapi import FastAPI, Header, HTTPException, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from kone_sim.robots import robot_spec
from kone_sim.station import CONTROL_HZ, StationSim, make_sim, run_episode
from kone_sim.tidybot import TidyBotSim

SECRET = os.environ.get("SIM_TOKEN_SECRET", "dev-secret-change-me")
MAX_SESSIONS = 4
SESSION_TTL_S = 900
app = FastAPI(title="Robot Policy Studio sim server")
# The browser reads mesh data straight from this server; access is controlled by the session token, not the origin.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"])
sessions: dict[str, dict] = {}


def sign(session_id: str, expires: int) -> str:
    sig = hmac.new(SECRET.encode(), f"{session_id}.{expires}".encode(), hashlib.sha256).hexdigest()
    return f"{expires}.{sig}"


def verify(session_id: str, token: str) -> bool:
    try:
        expires = int(token.split(".")[0])
    except ValueError:
        return False
    return expires > time.time() and hmac.compare_digest(sign(session_id, expires), token)


def _internal(token: str | None) -> None:
    if not token or not hmac.compare_digest(token, SECRET):
        raise HTTPException(401, "bad internal token")


async def _run(sid: str) -> None:
    s = sessions[sid]
    sim: StationSim = s["sim"]
    dt = 1.0 / CONTROL_HZ
    nxt = time.perf_counter()
    n = 0
    while sid in sessions and time.time() < s["expires"]:
        while s["inbox"]:
            sim.apply_input(s["inbox"].pop(0))
        sim.step()
        n += 1
        if n % 2 == 0 and s["clients"]:
            msgs = [sim.state()]
            if s["manifest_rev"] != sim.manifest_revision:
                s["manifest_rev"] = sim.manifest_revision
                msgs.insert(0, sim.manifest(meshes=False))  # same robot as before: every client already has its meshes
            for ws in list(s["clients"]):
                try:
                    for m in msgs:
                        await ws.send_json(m)
                except Exception:
                    s["clients"].discard(ws)
        nxt += dt
        delay = nxt - time.perf_counter()
        if delay < -0.5:
            nxt = time.perf_counter()
        await asyncio.sleep(max(delay, 0))
    sessions.pop(sid, None)


@app.post("/sessions")
async def create_session(body: dict, x_internal_token: str | None = Header(None)):
    _internal(x_internal_token)
    sid = body["session_id"]
    now = time.time()
    for k in [k for k, v in sessions.items() if v["expires"] < now]:
        sessions.pop(k, None)
    if len(sessions) >= MAX_SESSIONS:
        sessions.pop(min(sessions, key=lambda k: sessions[k]["expires"]))
    try:
        sim = make_sim(body["scene"], session_id=sid, controller=body.get("mode") != "edit")
    except ValueError as e:  # unknown robot, or its model is not installed on this machine
        raise HTTPException(422, str(e)) from e
    sessions[sid] = {"sim": sim, "clients": set(), "inbox": [], "expires": now + SESSION_TTL_S, "manifest_rev": sim.manifest_revision}
    sessions[sid]["task"] = asyncio.create_task(_run(sid))
    return {"session_id": sid, "expires": sessions[sid]["expires"], "controller": sim.CONTROLLER if sim.controller else None}


@app.get("/sessions/{sid}/meshes")
async def meshes(sid: str, token: str = ""):
    if sid not in sessions or not verify(sid, token):
        raise HTTPException(401, "bad session token")
    return Response(sessions[sid]["sim"].mesh_buffer(), media_type="application/octet-stream")


@app.websocket("/ws/{sid}")
async def ws(websocket: WebSocket, sid: str, token: str = "", have: str = ""):
    if sid not in sessions or not verify(sid, token):
        await websocket.close(code=4401)
        return
    await websocket.accept()
    s = sessions[sid]
    await websocket.send_json(s["sim"].manifest(meshes=s["sim"].arm not in have.split(",")))  # ``have``: robots whose meshes the client kept
    s["clients"].add(websocket)
    try:
        while True:
            msg = await websocket.receive_json()
            if msg.get("schema") == "sim_input/v1" and len(s["inbox"]) < 100:
                s["inbox"].append(msg)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        s["clients"].discard(websocket)


TESTS = [("nominal", 0.85), ("item_mass_plus_20pct", 0.75), ("carton_shifted", 0.75), ("live_disturbance", 0.70)]
_pool: ProcessPoolExecutor | None = None


def validate(scene: dict, episodes: int, job_id: str = "local") -> dict:
    global _pool
    spec = robot_spec(scene["robot"].get("asset_id"))
    if spec.role == "view_only":
        return {"schema": "validation_report/v1", "job_id": job_id, "suite": "pick_place_suite_v1", "episodes_per_test": 0,
                "controller": "none", "grasp_assist": False, "tests": [], "overall_pass": False,
                "error": f"{spec.name} is view only: it has no controller yet, so there is nothing to test."}
    limit = (TidyBotSim if spec.role == "mobile_picker" else StationSim).MAX_EPISODE_S
    controller = (TidyBotSim if spec.role == "mobile_picker" else StationSim).CONTROLLER
    _pool = _pool or ProcessPoolExecutor(max_workers=min(os.cpu_count() or 4, 16))
    tests, limit_hits = [], 0
    for test, threshold in TESTS:
        res = list(_pool.map(run_episode, [scene] * episodes, range(episodes), [test] * episodes, chunksize=4))
        limit_hits += sum(r["limit_hits"] for r in res)
        rate = sum(r["success"] for r in res) / episodes
        tests.append({"test_id": test, "metric": "success_rate", "value": round(rate, 3), "threshold": threshold,
                      "pass": rate >= threshold,
                      "items_packed_rate": round(sum(r["packed"] for r in res) / max(sum(r["total"] for r in res), 1), 3)})
    tests.append({"test_id": "joint_limit_violations", "metric": "count", "value": limit_hits, "threshold": 0, "pass": limit_hits == 0})
    return {"schema": "validation_report/v1", "job_id": job_id, "suite": "pick_place_suite_v1", "episodes_per_test": episodes,
            "controller": controller, "grasp_assist": True,
            "success_definition": f"every item inside the carton for 1.0 s within {limit:.0f} s",
            "tests": tests, "overall_pass": all(t["pass"] for t in tests)}


@app.post("/validate")
async def validate_endpoint(body: dict, x_internal_token: str | None = Header(None)):
    _internal(x_internal_token)
    episodes = min(int(body.get("episodes", 100)), 1000)
    return await asyncio.get_running_loop().run_in_executor(None, validate, body["scene"], episodes, body.get("job_id", "local"))


@app.get("/health")
async def health():
    return {"ok": True, "sessions": len(sessions)}
