"""Practice-run jobs. One background thread per job; episodes fan out to a process pool."""

from __future__ import annotations

import hashlib
import threading
import traceback
import uuid

from app import store
from app.contracts import Scene, now_iso
from app.jobs.pricing import config_hash
from app.sim.practice import practise
from app.sim.scene import scene_to_mjcf

_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def get(job_id: str) -> dict | None:
    with _lock:
        if job_id in _jobs:
            return dict(_jobs[job_id])
    return store.load("jobs", job_id)


def latest(scene_id: str, done_only: bool = False) -> dict | None:
    with _lock:
        live = [dict(j) for j in _jobs.values()]
    seen = {j["job_id"] for j in live}
    jobs = [j for j in live + [j for j in store.all_of("jobs") if j["job_id"] not in seen] if j["scene_id"] == scene_id]
    if done_only:
        jobs = [j for j in jobs if j["status"] == "done"]
    return max(jobs, key=lambda j: j["created_at"] + j["job_id"], default=None)


def _run(job_id: str, scene: Scene, episodes: int) -> None:
    def update(**patch) -> None:
        with _lock:
            _jobs[job_id].update(patch)

    def on_progress(event: dict) -> None:
        with _lock:
            job = _jobs[job_id]
            job["status"] = "validating" if event.get("stage") == "validating" else "running"
            job["progress"].append({"schema": "progress/v1", "job_id": job_id, "t": now_iso(), **event})

    try:
        update(status="running")
        params, report = practise(scene, episodes, on_progress)
        report["job_id"] = job_id
        update(status="done", report=report, policy={"type": "motion_planner", "params": params.to_dict()}, finished_at=now_iso())
    except Exception:  # noqa: BLE001 - a failed job must be recorded, not lost with the thread
        update(status="failed", error=traceback.format_exc(limit=3))
    with _lock:
        store.save("jobs", job_id, _jobs[job_id])


def start(scene: Scene, episodes: int) -> dict:
    job_id = f"job_{uuid.uuid4().hex[:8]}"
    xml, _ = scene_to_mjcf(scene)
    job = {
        "schema": "job/v1",
        "job_id": job_id,
        "scene_id": scene.scene_id,
        "scene_revision": scene.revision,
        "config_hash": config_hash(scene),
        "status": "queued",
        "template_id": scene.task["template_id"],
        "mjcf_sha256": hashlib.sha256(xml.encode()).hexdigest(),
        "hyperparams": {"episodes": episodes, "seed": 0},
        "progress": [],
        "report": None,
        "policy": None,
        "created_at": now_iso(),
    }
    with _lock:
        _jobs[job_id] = job
    threading.Thread(target=_run, args=(job_id, scene.model_copy(deep=True), episodes), daemon=True).start()
    return dict(job)
