"""The scene's trained pipetting-protocol policy (protocol_gpu runs) for the studio's Inference stage.

The live sim session cannot run this policy (it is trained on the SO-101 demo bench with a virtual plate and tube
rack, not on the customer's scene), so the Inference stage shows a video of it instead, rendered on this machine
from the run's own policy.pt by ``kone_sim.play_protocol``.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from kone_api import config
from kone_api.gpu.training import trainings

router = APIRouter(prefix="/api/scene")
_locks: dict[str, asyncio.Lock] = {}


def _latest(scene_id: str) -> tuple[dict, Path, Path] | None:
    """Newest protocol_gpu run of the scene whose policy is on this machine: (record, run folder, policy.pt)."""
    best = None
    for rec in trainings.values():
        if rec.get("scene_id") != scene_id or rec.get("preset") != "protocol_gpu":
            continue
        if rec.get("status") not in ("done", "running", "stopped") or not rec.get("local_dir"):
            continue
        d = Path(rec["local_dir"])
        d = d if d.is_absolute() else config.ROOT / d
        pol = next((p for p in (d / "out" / "best" / "policy.pt", d / "out" / "policy.pt") if p.is_file()), None)
        if pol is None:
            continue
        if best is None or rec.get("created_at", "") > best[0].get("created_at", ""):
            best = (rec, d, pol)
    return best


@router.get("/{scene_id}/protocol-run")
async def protocol_run(scene_id: str):
    # Report the policy the live session actually drives with (sim_client.protocol_policy), from its policy.json.
    from kone_api.sim_client import protocol_policy
    live = protocol_policy(scene_id)
    if live:
        p = Path(live["path"])
        for f in ("best/policy.json", "policy.json"):
            try:
                meta = json.loads((p / f).read_text())
            except (OSError, ValueError):
                continue
            return {"run_id": live["run_id"], "success_rate": meta.get("success_rate"), "timesteps": meta.get("timesteps"),
                    "policy": "best" if f.startswith("best") else "final"}
    found = _latest(scene_id)
    if not found:
        raise HTTPException(404, "no trained protocol policy for this scene")
    rec, d, pol = found
    prog = {}
    try:
        prog = json.loads((d / "out" / "progress.json").read_text())
    except (OSError, ValueError):
        pass
    sr = prog.get("best_success_rate") or prog.get("success_rate")
    return {"run_id": rec["run_id"], "success_rate": sr, "timesteps": prog.get("timesteps"), "policy": pol.parent.name}


@router.get("/{scene_id}/protocol-video")
async def protocol_video(scene_id: str):
    found = _latest(scene_id)
    if not found:
        raise HTTPException(404, "no trained protocol policy for this scene")
    rec, d, pol = found
    out = d / "protocol.mp4"
    lock = _locks.setdefault(rec["run_id"], asyncio.Lock())
    async with lock:
        if not out.is_file() or out.stat().st_mtime < pol.stat().st_mtime:
            tmp = d / "protocol.tmp.mp4"
            proc = await asyncio.create_subprocess_exec(
                "uv", "run", "python", "-m", "kone_sim.play_protocol", "--policy", str(pol),
                "--env-kwargs", '{"hold_steps": 3}', "--episodes", "8", "--seed", "1", "--out", str(tmp),
                cwd=str(config.ROOT / "sim"), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            log, _ = await proc.communicate()
            if proc.returncode != 0 or not tmp.is_file():
                raise HTTPException(500, "rendering the policy failed: " + log.decode(errors="replace")[-600:])
            tmp.replace(out)
    return FileResponse(out, media_type="video/mp4")
