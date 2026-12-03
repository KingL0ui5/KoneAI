"""Training runs: start one on the GPU worker, follow it, copy the results home, release the worker when idle.

A run record (``store.trainings[run_id]``)::

    status      starting (worker being prepared) | queued | running | done | failed | stopped
    preset      a training config in sim/configs (pick_place_gpu, pick_place, arm, ...), config: overrides on top.
                pick_place_gpu (default: rsl_rl on the GPU simulation, TorchScript policy.pt) and pick_place (SB3
                on CPU cores) train the customer's own scene: the scene (with the saved layout) is uploaded to the
                worker as assets/scene.json and ``config.env_kwargs.scene_file`` is ``"scene.json"``.
    trainer     rsl_rl | sb3, gpus: the GPUs the run holds, fallback: why a GPU run trains on the CPU instead
    progress    timesteps, steps/s, latest eval return (from the trainer's progress.json)
    models      which policies exist on the worker: best (best eval so far), final (SB3 zip or policy.pt)
    local_dir   where the finished run was copied (artifacts/runs/<run_id>/): models, VecNormalize, TensorBoard logs
    decision    the customer's verdict after watching it: {"accept": bool, "note": str, "at": ...}
"""

from __future__ import annotations

import asyncio
import io
import json
import re
import shutil
import sys
import tarfile
import uuid
from pathlib import Path

from kone_api import config
from kone_api.gpu import workers
from kone_api.store import now, save, store

trainings: dict[str, dict] = store["trainings"]
RUNS_DIR = config.ARTIFACTS / "runs"
ASSETS_DIR = config.ARTIFACTS / "run_assets"  # what each run uploads to the worker (scene.json, MJCF, meshes)
SCENE_PRESETS = {"pick_place", "pick_place_gpu"}  # presets that train a customer's scene and need one
DEFAULT_PRESET = "pick_place_gpu"  # rsl_rl on the GPU simulation; the worker falls back to pick_place without CUDA
CONFIGS = config.ROOT / "sim" / "configs"
PRESETS = sorted(p.stem for p in CONFIGS.glob("*.yaml") if p.stem != "custom")
ACTIVE = {"starting", "queued", "running"}
TERMINAL = {"done", "failed", "stopped"}
MAX_TIMESTEPS = 50_000_000
_tasks: dict[str, asyncio.Task] = {}  # run_id -> its submit task (in memory: gone after a backend restart)


class TrainingError(ValueError):
    pass


def gpu_preset(preset: str) -> bool:
    """A ``trainer: rsl_rl`` preset (kone_sim.train_gpu): sizes ``num_envs`` itself, takes no SB3 ``n_envs``."""
    try:
        for line in (CONFIGS / f"{preset}.yaml").read_text().splitlines():
            if line.startswith("trainer:"):
                return line.split(":", 1)[1].split("#")[0].strip().strip("'\"") == "rsl_rl"
    except OSError:
        pass
    return False


def public(rec: dict) -> dict:
    return {k: v for k, v in rec.items() if k not in ("assets_dir",)}


def active_runs() -> list[dict]:
    return [r for r in trainings.values() if r["status"] in ACTIVE]


def protocol_transfers(scene_id: str | None) -> list[list[int]]:
    """The stored protocol's transfers for the training env: ``[source index, source is a well, destination index,
    destination is a well]`` each, in order. A slot named like a plate well ("B8") is that well (row * 12 + column);
    any other name ("sample_2", "master_mix") is a tube, numbered 0..3 in order of first appearance (the env's rack
    has four tubes, so a fifth name shares the first tube's place)."""
    steps = ((store.get("protocols", {}).get(scene_id or "") or {}).get("plan") or {}).get("steps") or []
    tubes: dict[str, int] = {}

    def slot(end: dict) -> tuple[int, int]:
        name = str(end.get("well") or "")
        m = re.fullmatch(r"([A-Ha-h])(\d{1,2})", name)
        if m and 1 <= int(m.group(2)) <= 12:
            return (ord(m.group(1).upper()) - 65) * 12 + int(m.group(2)) - 1, 1
        return tubes.setdefault(f"{end.get('labware')}/{name}", len(tubes) % 4), 0

    moves = []
    for s in steps:
        if s.get("action", "transfer") == "transfer" and isinstance(s.get("from"), dict) and isinstance(s.get("to"), dict):
            (a, aw), (b, bw) = slot(s["from"]), slot(s["to"])
            moves.append([a, aw, b, bw])
    return moves[:400]


def start(*, preset: str = "arm", config_overrides: dict | None = None, scene_id: str | None = None,
          assets_dir: Path | None = None, scene: dict | None = None) -> dict:
    """Queue a run.

    ``assets_dir``: MJCF + meshes to upload (``config_overrides.env_kwargs.xml_file`` is relative to it).
    ``scene``: a scene/v1 (layout applied) for the scene presets; written as scene.json into the run's assets and
    named by ``env_kwargs.scene_file``.
    """
    protocol = False
    if preset in SCENE_PRESETS and scene is not None and not any(
            str(o.get("asset_id", "")).startswith("item_") for o in scene.get("objects", [])):
        # A wet-lab bench (labware, nothing to pick): train the pipetting protocol instead (protocol_gpu, the
        # built-in SO-101 arm on the demo bench with a virtual plate and tube rack; the scene itself is not used).
        preset, scene, protocol = "protocol_gpu", None, True
    if preset not in PRESETS:
        raise TrainingError(f"unknown preset {preset!r}; one of {', '.join(PRESETS)}")
    if preset in SCENE_PRESETS and scene is None:
        raise TrainingError(f"preset {preset!r} trains a scene: give the scene to train in")
    if len(active_runs()) >= config.GPU_MAX_ACTIVE_RUNS:
        raise TrainingError("too many practice runs in progress; try again when one finishes")
    overrides = {**({} if gpu_preset(preset) else {"n_envs": "auto"}), **(config_overrides or {})}
    steps = overrides.get("total_timesteps")
    if steps is not None and not (1_000 <= int(steps) <= MAX_TIMESTEPS):
        raise TrainingError(f"total_timesteps must be between 1,000 and {MAX_TIMESTEPS:,}")
    if protocol:  # the settings of the sweep run that learned it (~99% of protocols at ~85M steps, ~5 min, one GPU)
        overrides["total_timesteps"] = 120_000_000
        moves = protocol_transfers(scene_id)
        if moves:  # practise the transfers of the customer's own protocol (see warp_env/protocol.py)
            overrides["env_kwargs"] = {**(overrides.get("env_kwargs") or {}), "transfers": moves}
    run_id = f"run_{uuid.uuid4().hex[:12]}"
    if scene is not None:
        assets_dir = _scene_assets(run_id, scene, assets_dir)
        overrides["env_kwargs"] = {**(overrides.get("env_kwargs") or {}), "scene_file": "scene.json"}
    trainings[run_id] = {"run_id": run_id, "scene_id": scene_id, "preset": preset, "config": overrides,
                         "assets_dir": str(assets_dir) if assets_dir else None, "status": "starting",
                         "scene_revision": scene.get("revision") if scene else None,
                         "created_at": now(), "provider": config.GPU_PROVIDER, "progress": None,
                         "models": {"best": False, "final": False}, "log_tail": [], "error": None, "decision": None,
                         "local_dir": None}
    save()
    _spawn_submit(run_id)
    return trainings[run_id]


def _scene_assets(run_id: str, scene: dict, extra: Path | None = None) -> Path:
    """The run's upload: scene.json (plus any extra asset files). Menagerie arms are on the worker already (sim/)."""
    dest = ASSETS_DIR / run_id
    if dest.exists():
        shutil.rmtree(dest)
    if extra:
        shutil.copytree(extra, dest)
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "scene.json").write_text(json.dumps(scene))
    return dest


def _spawn_submit(run_id: str) -> asyncio.Task:
    task = asyncio.create_task(_submit(run_id))
    _tasks[run_id] = task
    task.add_done_callback(lambda _t: _tasks.pop(run_id, None))
    return task


def _tar_dir(path: Path) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for f in sorted(path.rglob("*")):
            if f.is_file():
                tar.add(f, arcname=str(f.relative_to(path)))
    return buf.getvalue()


async def _submit(run_id: str) -> None:
    rec = trainings[run_id]
    try:
        await workers.ensure()
        if rec["status"] != "starting":  # stopped while the worker was being prepared
            return
        if rec.get("assets_dir"):
            await workers.call("POST", f"/runs/{run_id}/assets", content=_tar_dir(Path(rec["assets_dir"])), timeout=300,
                               headers={"Content-Type": "application/gzip"})
        r = await workers.call("POST", "/runs", json={"run_id": run_id, "preset": rec["preset"], "config": rec["config"]})
        _apply(rec, r.json())
    except Exception as e:
        rec["status"], rec["error"] = "failed", f"could not start: {e}"
    save()


def _apply(rec: dict, agent: dict) -> None:
    status = agent.get("status")
    if status in ("queued", "running", *TERMINAL):
        rec["status"] = status
    for key in ("progress", "models", "log_tail", "exit_code", "env_id", "n_envs", "total_timesteps", "trainer", "gpus",
                "fallback"):
        if key in agent:
            rec[key] = agent[key]
    if status == "failed" and not rec.get("error"):
        rec["error"] = agent.get("error") or "training stopped with an error; see log_tail"


async def refresh(run_id: str) -> dict:
    """Ask the worker how the run is doing; copy it home once it has finished."""
    rec = trainings[run_id]
    if rec["status"] in ("queued", "running"):
        try:
            _apply(rec, (await workers.call("GET", f"/runs/{run_id}")).json())
            rec.pop("worker_note", None)
        except workers.WorkerUnavailable as e:
            rec["worker_note"] = str(e)
        save()
    if rec["status"] in ("done", "stopped") and not rec.get("local_dir") and rec["models"].get("final"):
        await fetch(run_id)
    return rec


async def fetch(run_id: str) -> Path | None:
    """Copy the run (models, normalisation stats, config, TensorBoard logs) to artifacts/runs/<run_id>/."""
    rec = trainings[run_id]
    try:
        r = await workers.call("GET", f"/runs/{run_id}/archive", timeout=600)
    except workers.WorkerUnavailable as e:
        rec["worker_note"] = f"results not copied yet: {e}"
        save()
        return None
    dest = RUNS_DIR / run_id
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(r.content), mode="r:gz") as tar:
        tar.extractall(dest, filter="data")
    rec["local_dir"] = str(dest.relative_to(config.ROOT) if dest.is_relative_to(config.ROOT) else dest)
    save()
    return dest


async def stop(run_id: str) -> dict:
    rec = trainings[run_id]
    if rec["status"] == "starting":
        rec["status"] = "stopped"
    elif rec["status"] in ("queued", "running"):
        _apply(rec, (await workers.call("POST", f"/runs/{run_id}/stop")).json())
    save()
    return rec


def decide(run_id: str, accept: bool, note: str = "") -> dict:
    rec = trainings[run_id]
    if rec["status"] not in ("done", "stopped") or not rec["models"].get("final"):
        raise TrainingError("the run has not finished yet")
    rec["decision"] = {"accept": bool(accept), "note": note.strip()[:2000], "at": now()}
    save()
    return rec


async def reap_once() -> str | None:
    """Refresh active runs, copy finished ones home, and delete a Verda worker that has been idle too long."""
    for rec in list(trainings.values()):  # a backend restart dropped the task preparing the worker: start it again
        if rec["status"] == "starting" and rec["run_id"] not in _tasks:
            _spawn_submit(rec["run_id"])
    w = workers.record()
    if w and w.get("status") == "ready" and any(r["status"] in ("queued", "running") for r in trainings.values()):
        try:
            await workers.connect()
        except workers.WorkerUnavailable:  # agent crashed or tunnel dropped: reconnect / restart it on the same machine
            try:
                await workers.ensure()
            except Exception as e:
                print(f"[training reaper] could not repair the worker: {e!r}", file=sys.stderr, flush=True)
    for rec in list(trainings.values()):
        if rec["status"] in ("queued", "running") or (rec["status"] in ("done", "stopped") and not rec.get("local_dir")
                                                     and rec["models"].get("final") and not rec.get("fetch_failed")):
            await refresh(rec["run_id"])
    w = workers.record()
    if not w or w.get("status") != "ready" or w.get("provider") != "verda" or active_runs():
        return None
    if workers.idle_seconds() < config.GPU_IDLE_MINUTES * 60:
        return None
    unfetched = [r["run_id"] for r in trainings.values()
                 if r["status"] in ("done", "stopped") and r["models"].get("final") and not r.get("local_dir")]
    for run_id in unfetched:
        if await fetch(run_id) is None:
            trainings[run_id]["fetch_failed"] = True
    await workers.release(f"idle for {config.GPU_IDLE_MINUTES:.0f} min")
    return "released"


async def reaper(every_s: float = 30) -> None:
    while True:
        try:
            await reap_once()
        except Exception as e:  # never let the loop die: an orphaned Verda machine keeps billing
            print(f"[training reaper] {e!r}", file=sys.stderr, flush=True)
        await asyncio.sleep(every_s)


def elapsed_label(rec: dict) -> str:
    p = rec.get("progress") or {}
    return f"{p.get('timesteps', 0):,}/{p.get('total_timesteps') or rec.get('total_timesteps') or '?'} steps" if p else ""

