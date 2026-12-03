"""Backend -> sim server: create live sessions, sign browser tokens, run the validation suite."""

from __future__ import annotations

import hashlib
import hmac
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from kone_api import config
from kone_api.store import store

POLICY_ENV = "KonePickPlace-v0"  # the only practice runs that can drive the live packing station
# GPU runs (rsl_rl) export TorchScript policy.pt; CPU runs (SB3) save PPO zips. Either can drive the station.
MODEL_FILES = ("best/policy.pt", "policy.pt", "best/best_model.zip", "final_model.zip")

_HEADERS = {"X-Internal-Token": config.SIM_SECRET}


def sim_token(session_id: str, ttl: int = 900) -> tuple[str, int]:
    """Short-lived token the browser presents to the sim server; the sim server checks the same HMAC."""
    exp = int(time.time()) + ttl
    sig = hmac.new(config.SIM_SECRET.encode(), f"{session_id}.{exp}".encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}", exp


def _run_folder(rec: dict) -> Path | None:
    """The copied run's model folder (``artifacts/runs/<run_id>/out``, or the run folder itself), if it is here."""
    if not rec.get("local_dir"):
        return None
    d = Path(rec["local_dir"])
    d = d if d.is_absolute() else config.ROOT / d
    for cand in (d / "out", d):
        if any((cand / f).is_file() for f in MODEL_FILES):
            return cand.resolve()
    return None


def _env_id(rec: dict, folder: Path) -> str | None:
    if rec.get("env_id"):
        return rec["env_id"]
    try:  # config.yaml written by kone-train; only its top-level env_id line is needed
        for line in (folder / "config.yaml").read_text().splitlines():
            if line.startswith("env_id:"):
                return line.split(":", 1)[1].strip().strip("'\"")
    except OSError:
        pass
    return None


def accepted_policy(scene_id: str) -> dict | None:
    """The latest accepted pick-and-place practice run for this scene whose files are on this machine, as
    ``{"run_id", "path"}`` for the sim server (same machine), or None: then the scripted planner drives."""
    best = None
    for rec in store.get("trainings", {}).values():
        decision = rec.get("decision") or {}
        if rec.get("scene_id") != scene_id or not decision.get("accept"):
            continue
        folder = _run_folder(rec)
        if folder is None or _env_id(rec, folder) != POLICY_ENV:
            continue
        key = (decision.get("at") or "", rec.get("created_at") or "")
        if best is None or key > best[0]:
            best = (key, {"run_id": rec["run_id"], "path": str(folder)})
    if best:
        return best[1]
    return protocol_policy(scene_id)


PROTOCOL_ENV = "KoneProtocol-v0"


def protocol_policy(scene_id: str) -> dict | None:
    """A wet-lab bench (no items to pick): the pipetting protocol policy. ``PROTOCOL_POLICY_DIR`` if set, else the
    newest protocol_gpu run of this scene whose files are here (no accept decision needed)."""
    scene = (store.get("scenes") or {}).get(scene_id) or {}
    scene = scene.get("scene", scene) if isinstance(scene, dict) else {}
    if any(str(o.get("asset_id", "")).startswith("item_") for o in scene.get("objects", [])):
        return None
    import os
    env_dir = os.environ.get("PROTOCOL_POLICY_DIR") or "artifacts/runs/protocol_live/out"  # the demo policy, if present
    if env_dir:
        p = Path(env_dir)
        p = p if p.is_absolute() else config.ROOT / p
        if any((p / f).is_file() for f in ("best/policy.pt", "policy.pt")):
            return {"run_id": p.parent.name if p.name == "out" else p.name, "path": str(p.resolve())}
    best = None
    for rec in store.get("trainings", {}).values():
        if rec.get("scene_id") != scene_id or rec.get("preset") != "protocol_gpu":
            continue
        if rec.get("status") not in ("done", "running", "stopped"):
            continue
        folder = _run_folder(rec)
        if folder is None:
            continue
        key = rec.get("created_at") or ""
        if best is None or key > best[0]:
            best = (key, {"run_id": rec["run_id"], "path": str(folder)})
    return best[1] if best else None


async def create_session(session_id: str, scene: dict, mode: str = "live", policy: dict | None = None) -> dict:
    """``mode`` "edit" parks the arm so the customer can arrange the station; "live" runs the controller.
    ``policy`` ({"run_id", "path"}, see ``accepted_policy``): the trained policy to drive the arm in a live session."""
    body = {"session_id": session_id, "scene": scene, "mode": mode}
    if policy and mode == "live":
        body["policy"] = policy
    async with httpx.AsyncClient(timeout=60) as c:  # loading a policy takes a few seconds the first time
        r = await c.post(f"{config.SIM_URL}/sessions", json=body, headers=_HEADERS)
        r.raise_for_status()
    sim = r.json()
    token, exp = sim_token(session_id)
    return {"schema": "session/v1", "session_id": session_id, "scene_id": scene["scene_id"], "scene_revision": scene["revision"],
            "wss_url": f"{config.SIM_PUBLIC_WS}/ws/{session_id}", "token": token,
            "expires_at": datetime.fromtimestamp(exp, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mode": mode, "policy": sim.get("controller"), "policy_run_id": sim.get("policy_run_id"),
            "policy_note": sim.get("policy_note")}


async def run_validation(scene: dict, episodes: int, job_id: str) -> dict:
    async with httpx.AsyncClient(timeout=900) as c:
        r = await c.post(f"{config.SIM_URL}/validate", headers=_HEADERS, json={"scene": scene, "episodes": episodes, "job_id": job_id})
        r.raise_for_status()
    return r.json()
