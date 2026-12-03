"""GPU worker agent: runs training jobs on the Verda machine and serves their graphs and a live view of the policy.

    KONE_AGENT_TOKEN=... uv run uvicorn kone_sim.agent:app --host 127.0.0.1 --port 8200

It listens on localhost only. The backend reaches it through an SSH tunnel and is the only client; every request
carries ``X-Agent-Token``. The browser never talks to it directly: the backend proxies TensorBoard and the MJPEG
stream under ``/api/training/<run_id>/``.

Work directory (``KONE_WORKDIR``, default ``~/kone_work``)::

    runs/<run_id>/request.json   what the backend asked for
    runs/<run_id>/state.json     queued | running | done | failed | stopped (+ exit code, times)
    runs/<run_id>/train.yaml     the resolved training config
    runs/<run_id>/train.log      trainer output
    runs/<run_id>/assets/        uploaded by the backend before the run: scene.json (the customer's scene, for
                                 pick_place), or robot MJCF and meshes
    runs/<run_id>/out/           the trainer's run directory (models, tb/, progress.json, config.yaml)

Two kinds of run:

- ``trainer: rsl_rl`` (preset ``pick_place_gpu``): ``python -m kone_sim.train_gpu`` on the GPU env (mujoco_warp),
  ``gpus: N`` GPUs of its own (``all``: every GPU free when it starts; more than one: ``torchrun --standalone``).
  Each run gets its own GPUs through ``CUDA_VISIBLE_DEVICES``; a run waits in the queue until enough are free, so
  an 8-GPU machine runs up to 8 single-GPU runs at once. ``num_envs: auto`` is left to the trainer (it sizes from
  GPU memory). Outputs a TorchScript ``policy.pt`` (and ``best/policy.pt``).
  Without CUDA on this machine (or for a scene the GPU env does not support) the run is rewritten to the CPU
  ``pick_place`` preset (SB3) and ``state.json`` says so in ``fallback``.
- anything else: ``kone-train`` (SB3) on CPU cores; ``n_envs: auto`` is sized when the run starts, and at most
  ``KONE_MAX_PARALLEL`` of these run at once.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import hmac
import io
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import httpx
import yaml
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response, StreamingResponse

from kone_sim import play, scalars
from kone_sim.config import _coerce_numbers, _deep_merge, load_config

SIM_ROOT = Path(__file__).resolve().parents[1]
CONFIGS = SIM_ROOT / "configs"
WORK = Path(os.environ.get("KONE_WORKDIR", Path.home() / "kone_work")).expanduser()
RUNS = WORK / "runs"
MAX_PARALLEL = int(os.environ.get("KONE_MAX_PARALLEL", "1"))  # CPU (SB3) training runs at the same time
RESERVED_CPUS = 4  # for the agent, TensorBoard, video streams and each trainer's own process
MAX_TENSORBOARDS = 6
RUN_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
TERMINAL = {"done", "failed", "stopped"}
ASSET_KWARGS = ("xml_file", "scene_file")  # env_kwargs that name a file in the run's assets/
GPU_TRAINER = "rsl_rl"
CPU_FALLBACK_PRESET = "pick_place"  # a GPU pick-and-place run on a machine without CUDA trains this instead
STOP_GRACE_S = 180.0  # a stopped trainer gets this long to save and export before it is killed


def _token() -> str:
    if os.environ.get("KONE_AGENT_TOKEN"):
        return os.environ["KONE_AGENT_TOKEN"]
    file = WORK / "agent_token"
    return file.read_text().strip() if file.is_file() else "dev-agent-token"


TOKEN = _token()
procs: dict[str, subprocess.Popen] = {}
gpu_alloc: dict[str, list[int]] = {}  # run_id -> GPUs it holds (while its trainer runs)
tensorboards: dict[str, dict] = {}  # run_id -> {"proc", "port", "prefix", "used"}


def auth(x_agent_token: str | None = Header(None)) -> None:
    if not x_agent_token or not hmac.compare_digest(x_agent_token, TOKEN):
        raise HTTPException(401, "bad agent token")


def run_dir(run_id: str, must_exist: bool = True) -> Path:
    if not RUN_ID.match(run_id):
        raise HTTPException(400, "bad run id")
    d = RUNS / run_id
    if must_exist and not (d / "state.json").is_file():
        raise HTTPException(404, "unknown run")
    return d


def _read(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def _write(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


def _set_state(d: Path, **changes) -> dict:
    state = {**(_read(d / "state.json", {}) or {}), **changes}
    _write(d / "state.json", state)
    return state


def _preset_path(preset: str | None) -> Path | None:
    if not preset:
        return None
    if not re.match(r"^[a-z0-9_-]+$", preset) or not (CONFIGS / f"{preset}.yaml").is_file():
        raise HTTPException(400, f"unknown preset {preset!r}")
    return CONFIGS / f"{preset}.yaml"


def _raw_preset(path: Path | None) -> dict:
    if path is None:
        return {}
    return _coerce_numbers(yaml.safe_load(path.read_text()) or {})


def resolve_config(req: dict, d: Path, cpus: int | None = None) -> dict:
    """Preset (a file in sim/configs) + the request's overrides.

    Relative ``env_kwargs.xml_file`` (MJCF) and ``env_kwargs.scene_file`` (scene/v1 JSON) point into the run's
    assets/, uploaded by the backend before it creates the run; they become absolute paths in train.yaml.
    A ``trainer: rsl_rl`` preset is taken as written (kone_sim.train_gpu has its own defaults; the SB3 ones and
    ``n_envs`` do not apply to it).
    """
    path = _preset_path(req.get("preset"))
    raw = _raw_preset(path)
    if raw.get("trainer") == GPU_TRAINER:
        cfg = _deep_merge(raw, req.get("config") or {})
        cfg.pop("n_envs", None)  # SB3's name; the GPU trainer sizes num_envs itself
    else:
        cfg = _deep_merge(load_config(path), req.get("config") or {})  # n_envs "auto" is sized when the run starts
    kwargs = cfg.get("env_kwargs") or {}
    for key in ASSET_KWARGS:
        rel = kwargs.get(key)
        if not rel or Path(rel).is_absolute():
            continue
        path = (d / "assets" / rel).resolve()
        if path.is_file() and path.is_relative_to((d / "assets").resolve()):
            kwargs[key] = str(path)
        elif key == "scene_file" and ((req.get("config") or {}).get("env_kwargs") or {}).get(key):
            # the backend uploads the assets before POST /runs: a scene it names but did not send is a broken request
            raise HTTPException(400, f"env_kwargs.scene_file {rel!r} was not uploaded (POST /runs/<id>/assets first)")
    if cfg.get("trainer") != GPU_TRAINER:
        cfg["progress_bar"] = False
    return cfg


def gpu_unsupported(cfg: dict) -> str | None:
    """Why a GPU run cannot train here (then it falls back to the CPU preset), or None."""
    if not _gpu_ids():
        return "no CUDA GPU on the worker"
    try:
        from kone_sim.warp_env import scene_supported
    except Exception as e:  # noqa: BLE001  (warp / mujoco_warp missing or broken)
        return f"the GPU simulation is not available ({type(e).__name__}: {e})"
    scene_file = (cfg.get("env_kwargs") or {}).get("scene_file")
    if scene_file:
        try:
            ok, why = scene_supported(json.loads(Path(scene_file).read_text()))
        except Exception as e:  # noqa: BLE001
            ok, why = False, f"{type(e).__name__}: {e}"
        if not ok:
            return f"the GPU simulation does not support this scene ({why})"
    return None


def cpu_fallback(cfg: dict) -> dict:
    """The CPU ``pick_place`` preset (SB3) with the GPU run's scene, seed and (at most the preset's) length."""
    cpu = load_config(CONFIGS / f"{CPU_FALLBACK_PRESET}.yaml")
    cpu["env_kwargs"] = {**(cpu.get("env_kwargs") or {}), **(cfg.get("env_kwargs") or {})}
    for k in ("bank_size",):  # GPU-env-only kwargs
        cpu["env_kwargs"].pop(k, None)
    if "seed" in cfg:
        cpu["seed"] = cfg["seed"]
    if cfg.get("total_timesteps"):
        cpu["total_timesteps"] = min(int(cfg["total_timesteps"]), int(cpu["total_timesteps"]))
    cpu["n_envs"] = "auto"
    cpu["progress_bar"] = False
    return cpu


def _die_with_agent(sig: int, nice: int = 0):
    """preexec_fn: on Linux the child gets ``sig`` when the agent dies, so a crash leaves no orphaned processes.

    ``nice`` lowers the child's CPU priority: a trainer saturates every core, and the agent (health checks,
    TensorBoard, the video stream) must stay responsive or the backend thinks the worker died.
    """

    def setup() -> None:
        if nice:
            os.nice(nice)
        if sys.platform.startswith("linux"):
            import ctypes

            ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, sig)  # PR_SET_PDEATHSIG

    return setup


def size_for_machine(cfg: dict, n_envs: int, cuda: bool) -> dict:
    """Use ``n_envs`` parallel environments and keep PPO sensible at that scale.

    The preset was tuned for ``cfg["n_envs"]`` environments collecting ``n_steps`` each per update. With hundreds of
    environments each one collects fewer steps (rollout ~ the preset's, n_steps >= 16) so a run of the same length
    gets about the same number of PPO updates, and the minibatch grows so an update keeps the preset's number of
    minibatches (SB3 only warns about a final short minibatch). Evaluation and checkpoints are spaced in whole
    rollouts so the single-env evaluation does not dominate a fast run. Updates run on the GPU when there is one.
    """
    cfg = _deep_merge(cfg, {})
    ppo = cfg["ppo"]
    base_envs = cfg["n_envs"] if isinstance(cfg["n_envs"], int) else 8
    rollout = base_envs * int(ppo["n_steps"])
    minibatches = max(1, rollout // int(ppo["batch_size"]))
    if n_envs > base_envs:
        ppo["n_steps"] = max(16, -(-rollout // n_envs))
        new_rollout = n_envs * ppo["n_steps"]
        ppo["batch_size"] = max(64, new_rollout // minibatches)
        ev = cfg.get("eval") or {}
        if ev.get("freq"):
            ev["freq"] = max(int(ev["freq"]), 5 * new_rollout)
            ev["episodes"] = min(int(ev.get("episodes", 5)), 5)
        if cfg.get("checkpoint_freq"):
            cfg["checkpoint_freq"] = max(int(cfg["checkpoint_freq"]), 20 * new_rollout)
    cfg["n_envs"] = n_envs
    cfg["vec_env"] = "subproc" if n_envs > 1 else "dummy"
    if cuda and n_envs >= 32:
        cfg["device"] = "cuda"
    return cfg


@functools.cache
def _cuda() -> bool:
    try:
        import torch

        return torch.cuda.is_available()
    except Exception:
        return False


@functools.cache
def _gpu_ids() -> list[int]:
    """Physical GPU indices this agent may hand out (its own CUDA_VISIBLE_DEVICES, if set, limits them)."""
    if not _cuda():
        return []
    import torch

    n = torch.cuda.device_count()
    visible = os.environ.get("CUDA_VISIBLE_DEVICES", "").strip()
    if visible:
        ids = [int(x) for x in visible.split(",") if x.strip().isdigit()]
        return ids[:n] if len(ids) >= n else list(range(n))
    return list(range(n))


def free_gpus() -> list[int]:
    held = {g for run_id, gs in gpu_alloc.items() if run_id in procs for g in gs}
    return [g for g in _gpu_ids() if g not in held]


def gpus_wanted(cfg: dict) -> int | None:
    """GPUs a GPU run needs to start: ``gpus: N`` (capped at the machine's), ``all`` -> None (whatever is free)."""
    want = cfg.get("gpus", 1)
    if want in ("all", "auto", None):
        return None
    return max(1, min(int(want), max(1, len(_gpu_ids()))))


def train_command(cfg_path: Path, out: Path, n_gpus: int) -> list[str]:
    """One GPU: plain ``python -m kone_sim.train_gpu``; more: ``torchrun --standalone`` (one process per GPU)."""
    args = ["-m", "kone_sim.train_gpu", "--config", str(cfg_path), "--run-dir", str(out)]
    if n_gpus <= 1:
        return [sys.executable, *args]
    return [sys.executable, "-m", "torch.distributed.run", "--standalone", f"--nproc_per_node={n_gpus}", *args]


def _is_gpu_run(cfg: dict) -> bool:
    return cfg.get("trainer") == GPU_TRAINER


def _cpu_procs() -> int:
    return sum(1 for run_id in procs if run_id not in gpu_alloc)


def _launch(run_id: str, gpus: list[int] | None = None) -> None:
    """Start a queued run's trainer. ``gpus``: the GPUs a GPU run gets (picked by ``schedule``)."""
    d = RUNS / run_id
    cfg = yaml.safe_load((d / "train.yaml").read_text())
    env = dict(os.environ)
    if _is_gpu_run(cfg):
        gpus = list(gpus or [])
        if cfg.get("gpus") != len(gpus):
            cfg["gpus"] = len(gpus)  # what it actually got ("all" resolved)
            (d / "train.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False))
        env.update(CUDA_VISIBLE_DEVICES=",".join(map(str, gpus)), OMP_NUM_THREADS="4")
        cmd = train_command(d / "train.yaml", d / "out", len(gpus))
        gpu_alloc[run_id] = gpus
    else:
        if cfg.get("n_envs") == "auto":  # share the cores between the runs starting now and those already running
            queued = sum(1 for q in RUNS.iterdir() if (_read(q / "state.json") or {}).get("status") == "queued"
                         and not _is_gpu_run(yaml.safe_load((q / "train.yaml").read_text()) or {}))
            share = max(1, min(MAX_PARALLEL, _cpu_procs() + max(queued, 1)))
            n_envs = max(1, ((os.cpu_count() or 2) - RESERVED_CPUS) // share)
            preset_name = (_read(d / "state.json") or {}).get("preset") or (_read(d / "request.json") or {}).get("preset")
            preset_file = CONFIGS / f"{preset_name}.yaml"
            preset = load_config(preset_file if preset_file.is_file() else None)
            cfg = size_for_machine({**cfg, "n_envs": preset["n_envs"]}, n_envs, _cuda())
            (d / "train.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False))
        if isinstance(cfg.get("n_envs"), int) and cfg["n_envs"] >= 32:
            # Every env worker would otherwise start a BLAS pool with one thread per core (236 x 240 threads).
            env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
        cmd = [sys.executable, "-m", "kone_sim.train", "--config", str(d / "train.yaml"), "--run-dir", str(d / "out")]
    log = open(d / "train.log", "ab")
    procs[run_id] = subprocess.Popen(
        cmd, cwd=SIM_ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
        start_new_session=True,
        preexec_fn=_die_with_agent(signal.SIGINT, nice=10),  # SIGINT: both trainers save the policy before exiting
    )
    log.close()
    _set_state(d, status="running", started_at=time.time(), pid=procs[run_id].pid,
               **({"gpus": gpu_alloc[run_id]} if run_id in gpu_alloc else {}))


def schedule() -> None:
    """Reap finished trainers and start queued runs (oldest first) while there is room."""
    for run_id, proc in list(procs.items()):
        code = proc.poll()
        if code is None:
            continue
        procs.pop(run_id)
        gpu_alloc.pop(run_id, None)
        d = RUNS / run_id
        state = _read(d / "state.json", {})
        status = "stopped" if state.get("stop_requested") else ("done" if code == 0 else "failed")
        _set_state(d, status=status, exit_code=code, finished_at=time.time())
    for run_id, proc in procs.items():  # a stopped trainer that does not finish saving in time is killed
        at = (_read(RUNS / run_id / "state.json") or {}).get("stop_requested_at")
        if at and time.time() - at > STOP_GRACE_S:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)
    if not RUNS.is_dir():
        return
    queued = []
    for d in RUNS.iterdir():
        state = _read(d / "state.json")
        if not state:
            continue
        if state.get("status") == "running" and d.name not in procs:  # the agent restarted under a running job
            finished = (_read(d / "out" / "progress.json") or {}).get("finished")
            if finished or (state.get("stop_requested") and _models(d / "out")["final"]):
                # the trainer ran to the end (or was stopped and saved its policy) while nobody was watching
                _set_state(d, status="stopped" if state.get("stop_requested") else "done", finished_at=time.time())
            else:
                _set_state(d, status="failed", error="worker agent restarted during training", finished_at=time.time())
        elif state.get("status") == "queued":
            queued.append((state.get("created_at", 0), d.name))
    cpu_room = max(0, MAX_PARALLEL - _cpu_procs())
    gpu_blocked = False  # GPU runs start in order: a big run waiting for GPUs is not overtaken by small ones
    for _, run_id in sorted(queued):
        cfg = yaml.safe_load((RUNS / run_id / "train.yaml").read_text()) or {}
        if _is_gpu_run(cfg):
            if gpu_blocked:
                continue
            free, want = free_gpus(), gpus_wanted(cfg)
            if not free or (want is not None and len(free) < want):
                gpu_blocked = True
                continue
            _launch(run_id, free if want is None else free[:want])
        elif cpu_room > 0:
            _launch(run_id)
            cpu_room -= 1


async def _scheduler() -> None:
    while True:
        try:
            schedule()
        except Exception as e:  # keep scheduling even if one run directory is broken
            print(f"scheduler: {e!r}", file=sys.stderr)
        await asyncio.sleep(2)


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    RUNS.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(_cuda)  # import torch + init CUDA once, off the event loop (slow on an 8-GPU machine)
    task = asyncio.create_task(_scheduler())
    yield
    task.cancel()
    for tb in tensorboards.values():
        tb["proc"].terminate()


app = FastAPI(title="Kone GPU worker agent", lifespan=lifespan)


# ---------------------------------------------------------------------------------------------- machine & runs
@functools.cache
def _gpus() -> list[str]:
    """GPU names, read once (nvidia-smi is slow on a loaded machine and the hardware does not change)."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=20)
        return [line.strip() for line in out.stdout.splitlines() if line.strip()]
    except (OSError, subprocess.TimeoutExpired):
        return []


@app.get("/health")
async def health():
    return {"ok": True, "running": len(procs), "max_parallel": MAX_PARALLEL}


@app.get("/ping", dependencies=[Depends(auth)])
async def ping():
    """Cheap authenticated liveness check (the backend calls it often)."""
    return {"ok": True}


@app.get("/machine", dependencies=[Depends(auth)])
async def machine():
    load1, _, _ = os.getloadavg()
    gpus = await run_in_threadpool(_gpus)
    return {"cpus": os.cpu_count(), "load_1m": round(load1, 2), "gpus": gpus, "running": sorted(procs),
            "max_parallel": MAX_PARALLEL, "free_gpus": free_gpus(),
            "gpu_runs": {run_id: gs for run_id, gs in gpu_alloc.items() if run_id in procs}}


@app.post("/runs", dependencies=[Depends(auth)])
async def create_run(req: dict):
    """Body: ``{"run_id", "preset"?: "arm", "config"?: {...overrides}}``. Queued; starts when a slot frees."""
    run_id = str(req.get("run_id", ""))
    d = run_dir(run_id, must_exist=False)
    if (d / "state.json").is_file():
        return await get_run(run_id)
    d.mkdir(parents=True, exist_ok=True)
    cfg = resolve_config(req, d)
    extra: dict = {"trainer": cfg.get("trainer") or "sb3", "preset": req.get("preset")}
    if _is_gpu_run(cfg) and (why := gpu_unsupported(cfg)):
        cfg = cpu_fallback(cfg)
        extra = {"trainer": "sb3", "preset": CPU_FALLBACK_PRESET,
                 "fallback": f"{why}: training on the CPU instead ({CPU_FALLBACK_PRESET} preset, SB3)"}
        with open(d / "train.log", "a") as log:
            log.write(f"[agent] {extra['fallback']}\n")
    (d / "train.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False))
    _write(d / "request.json", req)
    _set_state(d, status="queued", created_at=time.time(), **extra)
    schedule()
    return await get_run(run_id)


@app.post("/runs/{run_id}/assets", dependencies=[Depends(auth)])
async def upload_assets(run_id: str, request: Request):
    """A .tar.gz of MJCF files and meshes, unpacked into the run's assets/ (call before POST /runs)."""
    d = run_dir(run_id, must_exist=False) / "assets"
    d.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(await request.body()), mode="r:gz") as tar:
        tar.extractall(d, filter="data")
    return {"files": sorted(str(p.relative_to(d)) for p in d.rglob("*") if p.is_file())}


def _tail(path: Path, n: int = 20) -> list[str]:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 16_000))
            return f.read().decode(errors="replace").splitlines()[-n:]
    except OSError:
        return []


def _out_cfg(out: Path) -> dict:
    """The trainer's own resolved config (the GPU trainer records the num_envs it chose there)."""
    try:
        return yaml.safe_load((out / "config.yaml").read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}


def _models(out: Path) -> dict[str, bool]:
    """Which policies exist: SB3 zips or TorchScript policy.pt (GPU runs)."""
    return {"best": (out / "best" / "best_model.zip").is_file() or (out / "best" / "policy.pt").is_file(),
            "final": (out / "final_model.zip").is_file() or (out / "policy.pt").is_file()}


@app.get("/runs/{run_id}", dependencies=[Depends(auth)])
async def get_run(run_id: str):
    d = run_dir(run_id)
    out = d / "out"
    cfg = yaml.safe_load((d / "train.yaml").read_text()) if (d / "train.yaml").is_file() else {}
    return {"run_id": run_id, **_read(d / "state.json", {}), "progress": _read(out / "progress.json"),
            "env_id": cfg.get("env_id"), "n_envs": _out_cfg(out).get("num_envs") or cfg.get("n_envs") or cfg.get("num_envs"),
            "total_timesteps": cfg.get("total_timesteps"), "models": _models(out),
            "log_tail": _tail(d / "train.log")}


@app.get("/runs", dependencies=[Depends(auth)])
async def list_runs():
    return [{"run_id": d.name, **_read(d / "state.json", {})} for d in sorted(RUNS.iterdir()) if (d / "state.json").is_file()]


@app.post("/runs/{run_id}/stop", dependencies=[Depends(auth)])
async def stop_run(run_id: str):
    """SIGINT: the trainer saves (and the GPU trainer exports) the current policy and exits, so a stopped run still
    has a final model. A torchrun job gets it only in its launcher, which forwards it to every rank once (rank 0
    saves); a signal to the whole group would reach the ranks twice. Killed after ``STOP_GRACE_S``."""
    d = run_dir(run_id)
    state = _read(d / "state.json", {})
    if state.get("status") == "queued":
        return _set_state(d, status="stopped", finished_at=time.time())
    if run_id in procs:
        _set_state(d, stop_requested=True, stop_requested_at=time.time())
        proc = procs[run_id]
        with contextlib.suppress(ProcessLookupError):
            if len(gpu_alloc.get(run_id) or []) > 1:
                os.kill(proc.pid, signal.SIGINT)
            else:
                os.killpg(proc.pid, signal.SIGINT)
    return _read(d / "state.json", {})


def _is_checkpoint(name: str) -> bool:
    """SB3 checkpoints/ and rsl_rl's model_<iter>.pt (resume state; the exported policy.pt is what is used)."""
    return "/checkpoints" in name or re.fullmatch(r"out/model_\d+\.pt", name) is not None


@app.get("/runs/{run_id}/archive", dependencies=[Depends(auth)])
async def archive(run_id: str, checkpoints: bool = False):
    """The run's outputs as .tar.gz (models, VecNormalize stats, config, TensorBoard logs; checkpoints optional)."""
    d = run_dir(run_id)

    def build() -> bytes:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for name in ("request.json", "state.json", "train.yaml", "train.log"):
                if (d / name).is_file():
                    tar.add(d / name, arcname=name)
            if (d / "assets").is_dir():  # the scene / MJCF the policy was trained in: the copy can be replayed
                tar.add(d / "assets", arcname="assets")
            if (d / "out").is_dir():
                tar.add(d / "out", arcname="out", filter=lambda t: t if checkpoints or not _is_checkpoint(t.name) else None)
        return buf.getvalue()

    return Response(await run_in_threadpool(build), media_type="application/gzip")


# ---------------------------------------------------------------------------------------------- policy viewing
@app.get("/runs/{run_id}/play.mjpg", dependencies=[Depends(auth)])
async def play_stream(run_id: str, model: str = "auto", fps: float = 20.0, width: int = 480, height: int = 360):
    out = run_dir(run_id) / "out"
    if play.pick_model(out, model) is None:
        raise HTTPException(409, "no trained policy yet: the first one appears after the first evaluation")
    stream = play.FrameStream(out, model, fps=min(fps, 30.0), width=min(width, 1280), height=min(height, 960))

    async def parts():
        try:
            while (part := await asyncio.to_thread(stream.get)) is not None:
                yield part
        finally:  # viewer left (or rendering failed): stop the render thread
            stream.close()

    return StreamingResponse(parts(), media_type=f"multipart/x-mixed-replace; boundary={play.BOUNDARY}",
                             headers={"Cache-Control": "no-store"})


@app.get("/runs/{run_id}/evaluate", dependencies=[Depends(auth)])
async def evaluate(run_id: str, model: str = "auto", episodes: int = 5):
    out = run_dir(run_id) / "out"
    if play.pick_model(out, model) is None:
        raise HTTPException(409, "no trained policy yet")
    return await run_in_threadpool(play.evaluate, out, model, min(max(episodes, 1), 50))


@app.get("/runs/{run_id}/scalars", dependencies=[Depends(auth)])
async def get_scalars(run_id: str, since: int | None = None):
    """Training curves as JSON (every scalar tag in the run's TensorBoard logs), for the website's own charts."""
    tb = run_dir(run_id) / "out" / "tb"
    series = await run_in_threadpool(scalars.read_scalars, tb, since)
    return {"run_id": run_id, "series": series, "updated_at": time.time()}


# ---------------------------------------------------------------------------------------------- TensorBoard
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _tensorboard(run_id: str, prefix: str) -> dict:
    """One TensorBoard per run (a customer only sees their own run), started on first use."""
    tb = tensorboards.get(run_id)
    if tb and tb["proc"].poll() is None and tb["prefix"] == prefix:
        tb["used"] = time.time()
        return tb
    if tb:
        tb["proc"].terminate()
    while len(tensorboards) >= MAX_TENSORBOARDS:
        oldest = min(tensorboards, key=lambda k: tensorboards[k]["used"])
        tensorboards.pop(oldest)["proc"].terminate()
    port = _free_port()
    logdir = RUNS / run_id / "out" / "tb"
    logdir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        [sys.executable, "-m", "tensorboard.main", "--logdir", str(logdir), "--host", "127.0.0.1", "--port", str(port),
         "--path_prefix", prefix, "--reload_interval", "5"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, start_new_session=True,
        preexec_fn=_die_with_agent(signal.SIGTERM),
    )
    tensorboards[run_id] = tb = {"proc": proc, "port": port, "prefix": prefix, "used": time.time()}
    return tb


_HOP = {"connection", "keep-alive", "transfer-encoding", "content-encoding", "content-length", "host"}


@app.api_route("/runs/{run_id}/tb/{path:path}", methods=["GET", "POST"], dependencies=[Depends(auth)])
async def tensorboard_proxy(run_id: str, path: str, request: Request, x_tb_prefix: str | None = Header(None)):
    """Proxy to the run's TensorBoard. ``X-TB-Prefix`` is the path the browser sees (TensorBoard's --path_prefix)."""
    run_dir(run_id)
    prefix = (x_tb_prefix or f"/runs/{run_id}/tb").rstrip("/")
    if not re.match(r"^/[A-Za-z0-9_/-]*$", prefix):
        raise HTTPException(400, "bad prefix")
    tb = _tensorboard(run_id, prefix)
    url = f"http://127.0.0.1:{tb['port']}{prefix}/{path}"
    headers = {k: v for k, v in request.headers.items() if k.lower() not in _HOP and not k.lower().startswith("x-")}
    body = await request.body()
    async with httpx.AsyncClient(timeout=30) as client:
        for attempt in range(40):  # TensorBoard needs a few seconds to come up the first time
            try:
                r = await client.request(request.method, url, params=request.query_params, content=body, headers=headers)
                break
            except httpx.ConnectError:
                if tb["proc"].poll() is not None or attempt == 39:
                    raise HTTPException(502, "TensorBoard did not start")
                await asyncio.sleep(0.5)
    return Response(r.content, status_code=r.status_code,
                    headers={k: v for k, v in r.headers.items() if k.lower() not in _HOP})
