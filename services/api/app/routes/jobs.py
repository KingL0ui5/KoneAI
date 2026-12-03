"""Practice-run jobs and their progress."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.jobs import queue
from app.routes.simulations import load_scene

router = APIRouter(prefix="/api")


class StartJob(BaseModel):
    scene_id: str
    episodes: int = 60


@router.post("/jobs")
def start_job(body: StartJob) -> dict:
    scene = load_scene(body.scene_id)
    if not any(o.kind == "item" for o in scene.objects):
        raise HTTPException(422, "Add at least one item for the robot to shelve before practising")
    running = queue.latest(scene.scene_id)
    if running and running["status"] in ("queued", "running", "validating"):
        return running
    return queue.start(scene, min(400, max(24, body.episodes)))


@router.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    job = queue.get(job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    return job


@router.get("/scenes/{scene_id}/job")
def latest_job(scene_id: str) -> dict:
    return {"job": queue.latest(scene_id), "done": queue.latest(scene_id, done_only=True)}
