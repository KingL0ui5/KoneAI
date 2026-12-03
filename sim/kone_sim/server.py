"""Live sim server (runs on the GPU/CPU machine): one StationSim per session, streamed over a WebSocket.

    uv run uvicorn kone_sim.server:app --port 8100

A session is either "live" (the controller drives the arm: the customer's accepted practice run if the backend sends
one, else the scripted planner) or "edit" (the arm is parked while the customer arranges
the station). Sends ``sim_manifest/v1`` once (geometry of every body, and again after a spawn), then ``sim_state/v1`` at ~25 Hz.
Accepts ``sim_input/v1``. Connections need a short-lived token signed by the backend with SIM_TOKEN_SECRET.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import time
from concurrent.futures import ProcessPoolExecutor

from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect

from kone_sim.policy import Policy, load_policy
from kone_sim.station import CONTROL_HZ, StationSim, run_episode

SECRET = os.environ.get("SIM_TOKEN_SECRET", "dev-secret-change-me")
MAX_SESSIONS = 4
SESSION_TTL_S = 900
app = FastAPI(title="Robot Policy Studio sim server")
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


def _load(spec: dict | None) -> tuple[Policy | None, str | None]:
    """``spec`` {"run_id", "path"} from the backend -> (policy, None) or (None, why the scripted planner drives)."""
    if not spec:
        return None, None
    run_id = str(spec.get("run_id") or "")
    try:
        path = os.path.realpath(str(spec["path"]))
        key = (path, max((os.path.getmtime(os.path.join(dp, f)) for dp, _, fs in os.walk(path) for f in fs
                          if f.endswith((".zip", ".pt"))), default=0.0))
        if key not in _policies:
            _policies.clear()  # keep one model in memory
            _policies[key] = load_policy(path, run_id=run_id or None)
        return _policies[key], None
    except Exception as e:  # noqa: BLE001  (any failure: the scripted planner drives and the customer is told)
        return None, f"practice run {run_id or '?'} could not be loaded ({type(e).__name__}: {e})"


@app.post("/sessions")
async def create_session(body: dict, x_internal_token: str | None = Header(None)):
    _internal(x_internal_token)
    sid = body["session_id"]
    now = time.time()
    for k in [k for k, v in sessions.items() if v["expires"] < now]:
        sessions.pop(k, None)
    if len(sessions) >= MAX_SESSIONS:
        sessions.pop(min(sessions, key=lambda k: sessions[k]["expires"]))
    live = body.get("mode") != "edit"
    policy, note = await asyncio.get_running_loop().run_in_executor(None, _load, body.get("policy")) if live else (None, None)
    sim = StationSim(body["scene"], session_id=sid, controller=live, policy=policy, policy_note=note)
    sessions[sid] = {"sim": sim, "clients": set(), "inbox": [], "expires": now + SESSION_TTL_S, "manifest_rev": sim.manifest_revision}
    sessions[sid]["task"] = asyncio.create_task(_run(sid))
    return {"session_id": sid, "expires": sessions[sid]["expires"], **sim.brain()}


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
_policies: dict[tuple[str, float], Policy] = {}  # loaded policies by (folder, model mtime): sessions share them


def validate(scene: dict, episodes: int, job_id: str = "local") -> dict:
    global _pool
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
    packing = any(o["asset_id"].startswith("item_") for o in scene["objects"])
    return {"schema": "validation_report/v1", "job_id": job_id, "suite": "pick_place_suite_v1" if packing else "protocol_transfer_suite_v1",
            "episodes_per_test": episodes, "controller": "scripted_motion_planner_v1", "grasp_assist": packing,
            "success_definition": "every item inside the carton for 1.0 s within 45 s" if packing else
            "the first 4 transfers of the protocol done within 45 s: the tip held at the source slot, then at the destination slot",
            "tests": tests, "overall_pass": all(t["pass"] for t in tests)}


@app.post("/validate")
async def validate_endpoint(body: dict, x_internal_token: str | None = Header(None)):
    _internal(x_internal_token)
    episodes = min(int(body.get("episodes", 100)), 1000)
    return await asyncio.get_running_loop().run_in_executor(None, validate, body["scene"], episodes, body.get("job_id", "local"))


@app.get("/health")
async def health():
    return {"ok": True, "sessions": len(sessions)}
