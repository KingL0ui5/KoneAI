"""Job status and the Robot Pack download."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from kone_api.jobs import orders
from kone_api.store import jobs, reports

router = APIRouter(prefix="/api")


@router.get("/jobs/{job_id}")
async def get_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "unknown job")
    await orders.confirm_with_creem(job)
    return {**{k: v for k, v in job.items() if k != "scene"}, "scene_id": job["scene"]["scene_id"],
            "validation_report": reports.get(job["mjcf_sha256"]),
            "download_url": f"/api/jobs/{job_id}/robot_pack.zip" if job["status"] == "done" else None}


@router.get("/jobs/{job_id}/robot_pack.zip")
async def download(job_id: str):
    job = jobs.get(job_id)
    path = orders.pack_path(job_id)
    if not job or job["status"] != "done" or job["payment"]["status"] != "paid" or not path.exists():
        raise HTTPException(404, "Robot Pack not available")
    return Response(path.read_bytes(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="robot_pack_{job_id}.zip"'})
