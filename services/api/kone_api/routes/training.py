"""Practice runs (RL training on the GPU worker): start, follow, watch, decide.

The browser never reaches the GPU worker: TensorBoard and the live view of the policy are proxied here. A run id is
unguessable and acts as the key to its graphs and video.
"""

from __future__ import annotations

import time

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response, StreamingResponse
from starlette.requests import ClientDisconnect

from kone_api import config
from kone_api.gpu import hardware, training, workers
from kone_api.gpu.training import trainings
from kone_api.store import briefs, scenes
from kone_sim import scalars
from kone_sim.scene import add_labware, brief_to_scene

router = APIRouter(prefix="/api/training")
_HOP = {"connection", "keep-alive", "transfer-encoding", "content-encoding", "content-length", "host", "cookie"}


def _run(run_id: str) -> dict:
    rec = trainings.get(run_id)
    if not rec:
        raise HTTPException(404, "unknown practice run")
    return rec


@router.get("")
async def list_runs(scene_id: str | None = None):
    runs = [training.public(r) for r in trainings.values() if scene_id is None or r.get("scene_id") == scene_id]
    return sorted(runs, key=lambda r: r["created_at"], reverse=True)[:20]


@router.get("/status")
async def status():
    return {"provider": config.GPU_PROVIDER, "worker": workers.public(workers.record()), "presets": training.PRESETS,
            "active_runs": len(training.active_runs()), "idle_minutes": config.GPU_IDLE_MINUTES,
            "hardware": hardware.describe(workers.record())}


def _practice_scene(scene: dict, brief: dict) -> dict:
    """The scene a practice run trains on. The bench no longer shows the packing task, but pick-and-place still needs
    something to pick and somewhere to put it: for a bench without items, the tote, the items and the carton are
    built from the brief again, on the customer's arm, and the labware is stood back on the space that is left."""
    if scene.get("items") or not brief.get("items"):
        return scene
    full = brief_to_scene(brief, scene_id=scene["scene_id"], revision=scene.get("revision", 1))
    full["robot"] = {**full["robot"], **{k: v for k, v in scene["robot"].items() if k in ("model", "suggested")}}
    for o in scene["objects"]:
        if o["asset_id"] != "labware":
            continue
        try:
            full = add_labware(full, o["params"]["spec"], name=o["params"].get("name"), source_url=o["params"].get("source_url"))
        except (ValueError, KeyError):
            continue  # no room beside the tote and the carton
    return full


@router.post("")
async def start(body: dict):
    """Body: ``{"scene_id", "preset"?: "pick_place_gpu", "total_timesteps"?}``.

    The default preset trains pick-and-place in the customer's own scene, as stored (the saved layout is part of it).
    Other presets (``arm``, ...) are the generic templates and ignore the scene.
    """
    overrides = {}
    if body.get("total_timesteps") is not None:
        overrides["total_timesteps"] = int(body["total_timesteps"])
    preset = str(body.get("preset") or training.DEFAULT_PRESET)
    scene_id = body.get("scene_id")
    scene = None
    if preset in training.SCENE_PRESETS:
        scene = scenes.get(scene_id or "")
        if not scene:
            raise HTTPException(404 if scene_id else 400, "unknown scene" if scene_id else "scene_id is required")
        if config.GPU_PROVIDER == "local":  # no CUDA here: the protocol task cannot train, so practise pick-and-place
            scene = _practice_scene(scene, briefs.get(scene_id) or {})
    try:
        rec = training.start(preset=preset, config_overrides=overrides, scene_id=scene_id, scene=scene)
    except training.TrainingError as e:
        raise HTTPException(400, str(e)) from e
    return training.public(rec)


@router.get("/{run_id}")
async def get_run(run_id: str):
    _run(run_id)
    return training.public(await training.refresh(run_id))


@router.post("/{run_id}/stop")
async def stop(run_id: str):
    _run(run_id)
    try:
        return training.public(await training.stop(run_id))
    except workers.WorkerUnavailable as e:
        raise HTTPException(503, str(e)) from e


@router.post("/{run_id}/decision")
async def decision(run_id: str, body: dict):
    _run(run_id)
    try:
        return training.public(training.decide(run_id, bool(body.get("accept")), str(body.get("note") or "")))
    except training.TrainingError as e:
        raise HTTPException(409, str(e)) from e


OFF = "The GPU machine is off. Start a new practice run to bring it back."
BUSY = "The GPU machine is busy and not answering; try again in a few seconds."


async def _worker(touch_idle: bool = False) -> tuple[str, dict]:
    """Connect to the worker; a machine that exists but answers slowly gets one repair (tunnel/agent), never a new one."""
    try:
        return await workers.connect(touch_idle=touch_idle)
    except workers.WorkerUnavailable as e:
        w = workers.record()
        if not w or w.get("status") != "ready":
            raise HTTPException(503, OFF) from e
    try:
        await workers.ensure()  # status is ready: only reopens the tunnel / restarts a dead agent
        return await workers.connect(touch_idle=touch_idle)
    except Exception as e:
        w = workers.record()
        raise HTTPException(503, BUSY if w and w.get("status") == "ready" else OFF) from e


@router.get("/{run_id}/evaluate")
async def evaluate(run_id: str, episodes: int = 5):
    _run(run_id)
    base, headers = await _worker()
    async with httpx.AsyncClient(timeout=300) as c:
        r = await c.get(f"{base}/runs/{run_id}/evaluate", params={"episodes": episodes}, headers=headers)
    if r.status_code != 200:
        raise HTTPException(r.status_code, r.json().get("detail", r.text) if "json" in r.headers.get("content-type", "") else r.text)
    return r.json()


@router.get("/{run_id}/scalars")
async def get_scalars(run_id: str, since: int | None = None):
    """Training curves: ``{"run_id", "series": {tag: [[step, value], ...]}, "updated_at"}``; poll with ``since``."""
    rec = _run(run_id)
    try:
        base, headers = await _worker()
    except HTTPException:
        local = rec.get("local_dir")
        if not local:
            raise
        tb = (config.ROOT / local).resolve() / "out" / "tb"  # local_dir is repo-relative or absolute
        series = await run_in_threadpool(scalars.read_scalars, tb, since)
        return {"run_id": run_id, "series": series, "updated_at": time.time()}
    params = {"since": since} if since is not None else None
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.get(f"{base}/runs/{run_id}/scalars", params=params, headers=headers)
    if r.status_code != 200:
        raise HTTPException(r.status_code, r.json().get("detail", r.text) if "json" in r.headers.get("content-type", "") else r.text)
    return r.json()


@router.get("/{run_id}/play.mjpg")
async def play(run_id: str, model: str = "auto"):
    """The policy acting in its environment, rendered on the GPU machine: use as ``<img src>``."""
    _run(run_id)
    base, headers = await _worker(touch_idle=True)  # watching counts as use (and an open stream blocks idling)
    client = httpx.AsyncClient(timeout=httpx.Timeout(30, read=None))
    r = await client.send(client.build_request("GET", f"{base}/runs/{run_id}/play.mjpg", params={"model": model},
                                               headers=headers), stream=True)
    if r.status_code != 200:
        detail = (await r.aread()).decode(errors="replace")
        await r.aclose()
        await client.aclose()
        raise HTTPException(r.status_code, detail[:300])

    async def relay():
        workers.activity["streams"] += 1
        try:
            async for chunk in r.aiter_raw():
                yield chunk
        finally:
            workers.activity["streams"] -= 1
            workers.touch()
            await r.aclose()
            await client.aclose()

    return StreamingResponse(relay(), media_type=r.headers["content-type"], headers={"Cache-Control": "no-store"})


@router.api_route("/{run_id}/tb/{path:path}", methods=["GET", "POST"])
async def tensorboard(run_id: str, path: str, request: Request):
    """TensorBoard for this run only (``<iframe src=".../tb/">``)."""
    _run(run_id)
    base, headers = await _worker()
    fwd = {k: v for k, v in request.headers.items() if k.lower() not in _HOP and not k.lower().startswith("x-")}
    try:
        body = await request.body()
    except ClientDisconnect:  # the browser gave up on this request (TensorBoard cancels a lot)
        return Response(status_code=499)
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.request(request.method, f"{base}/runs/{run_id}/tb/{path}", params=request.query_params,
                            content=body,
                            headers={**fwd, **headers, "X-TB-Prefix": f"/api/training/{run_id}/tb"})
    return Response(r.content, status_code=r.status_code, headers={k: v for k, v in r.headers.items() if k.lower() not in _HOP})
