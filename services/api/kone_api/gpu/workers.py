"""The GPU worker: one machine that trains policies and plays them back, reached through ``kone_sim.agent``.

``GPU_PROVIDER=local`` starts the agent on this machine (development, tests, no cost).
``GPU_PROVIDER=verda`` rents a Verda instance on first use and deletes it after GPU_IDLE_MINUTES without work:

    1. upload the SSH public key (VERDA_SSH_KEY + ".pub") to the Verda account, if it is not there yet
    2. pick the instance type (VERDA_INSTANCE_TYPE, else the best-ranked GPU type no dearer: verda.choose_instance_type)
       and create it
    3. wait until it is running and SSH answers
    4. install system packages and uv, rsync this repo's sim/ workspace, ``uv sync --package kone-sim``
    5. start the agent on the instance's localhost:GPU_AGENT_PORT and open an SSH tunnel to it

Nothing is exposed on the instance but SSH; the agent also checks a per-worker token. Verda bills a running *or
shut down* instance until it is deleted, so ``release`` deletes the instance and its OS volume.
The record lives in ``store.workers["main"]`` so a restarted backend finds (and can delete) its machine.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import shlex
import socket
import subprocess
import sys
import time

import httpx

from kone_api import config
from kone_api.integrations import verda as verda_api
from kone_api.store import now, save, store

WORKER_ID = "main"
REMOTE_CODE = "koneai"  # ~/koneai on the instance
REMOTE_WORK = "kone_work"  # ~/kone_work on the instance (KONE_WORKDIR)
LOCAL_WORK = config.ARTIFACTS / "gpu_local"
KNOWN_HOSTS = config.ARTIFACTS / "verda_known_hosts"
# What the worker needs from this repo (relative to the repo root); everything else stays here.
DEPLOY_PATHS = ("pyproject.toml", "uv.lock", "sim/", "services/api/pyproject.toml")
DEPLOY_EXCLUDE = ("sim/runs/", "sim/tests/")
# Git-ignored but needed: the Menagerie arms (scripts/fetch_menagerie.py) that customer scenes may use.
DEPLOY_EXTRA = ("sim/assets/menagerie",)

workers: dict[str, dict] = store["workers"]
_lock = asyncio.Lock()
_tunnel: dict = {"proc": None, "port": None}
_tunnel_lock = asyncio.Lock()  # TensorBoard fires dozens of requests at once: open one tunnel, not one each
TUNNEL_LOG = config.ARTIFACTS / "verda_tunnel.log"
_local: dict = {"proc": None}
activity = {"last_used": time.time(), "streams": 0}  # in memory: the idle timer starts again on a backend restart


class WorkerUnavailable(RuntimeError):
    pass


def record() -> dict | None:
    return workers.get(WORKER_ID)


def public(w: dict | None) -> dict | None:
    """The worker as the website may see it (no token, no IP)."""
    if not w:
        return None
    keys = ("provider", "status", "instance_type", "price_per_hour", "currency", "location", "created_at", "ready_at",
            "deleted_at", "error")
    return {**{k: w.get(k) for k in keys}, "log": w.get("log", [])[-8:]}


def touch() -> None:
    activity["last_used"] = time.time()


def _log(w: dict, msg: str) -> None:
    w.setdefault("log", []).append(f"{time.strftime('%H:%M:%S')} {msg}")
    w["log"] = w["log"][-60:]
    save()
    print(f"[gpu worker] {msg}", file=sys.stderr, flush=True)


# ------------------------------------------------------------------------------------------------ public API
async def ensure() -> dict:
    """A ready worker, starting one if needed (Verda: takes several minutes the first time)."""
    async with _lock:
        w = record()
        if w and w.get("status") == "ready" and w.get("provider") == config.GPU_PROVIDER:
            try:
                await _connect(w)
            except WorkerUnavailable:
                await _repair(w)  # raises if the machine cannot be reached; never kills a live agent
            touch()
            return w
        if not w or w.get("status") == "deleted" or w.get("provider") != config.GPU_PROVIDER:
            w = {"provider": config.GPU_PROVIDER, "status": "starting", "created_at": now(), "token": secrets.token_hex(24),
                 "log": []}
            workers[WORKER_ID] = w
        w["status"], w["error"] = "starting", None
        try:
            if w["provider"] == "verda":
                await _start_verda(w)
            elif w["provider"] == "local":
                await _start_local(w)
            else:
                raise WorkerUnavailable(f"unknown GPU_PROVIDER {w['provider']!r} (use local or verda)")
        except Exception as e:
            w["status"], w["error"] = "error", str(e)
            _log(w, f"failed: {e}")
            raise
        w["status"], w["ready_at"] = "ready", now()
        _log(w, "ready")
        touch()
        return w


async def connect(*, touch_idle: bool = True) -> tuple[str, dict]:
    """(agent base URL, auth headers) of the ready worker, without starting a new machine.

    ``touch_idle=False`` for page traffic (TensorBoard refreshes itself every 30 s): an open browser tab must not
    keep a paid machine alive. Runs, uploads and video streams do count as use.
    """
    w = record()
    if not w or w.get("status") != "ready":
        raise WorkerUnavailable("the GPU worker is not running")
    base = await _connect(w)
    if touch_idle:
        touch()
    return base, {"X-Agent-Token": w["token"]}


async def call(method: str, path: str, *, timeout: float = 30, **kw) -> httpx.Response:
    base, headers = await connect()
    async with httpx.AsyncClient(timeout=timeout) as c:
        r = await c.request(method, base + path, headers={**headers, **kw.pop("headers", {})}, **kw)
    if r.status_code >= 400:
        detail = r.json().get("detail") if r.headers.get("content-type", "").startswith("application/json") else r.text
        raise WorkerUnavailable(f"worker said {r.status_code}: {detail}")
    return r


async def release(reason: str = "") -> dict | None:
    """Stop paying: delete the Verda instance and its OS volume (local: stop the agent)."""
    async with _lock:
        w = record()
        if not w or w.get("status") == "deleted":
            return w
        _close_tunnel()
        if w.get("provider") == "verda" and w.get("instance_id"):
            api = verda_api.Verda()
            volume_ids = []
            try:
                inst = await api.instance(w["instance_id"])
                volume_ids = [v for v in [inst.get("os_volume_id")] if v]
            except verda_api.VerdaError as e:
                if e.status != 404:
                    raise
            else:
                await api.delete_instance(w["instance_id"], volume_ids)
            _log(w, f"deleted instance {w['instance_id']}" + (f" ({reason})" if reason else ""))
        if w.get("provider") == "local" and _local["proc"] is not None:
            _local["proc"].terminate()
            _local["proc"] = None
        w["status"], w["deleted_at"] = "deleted", now()
        save()
        return w


def idle_seconds() -> float:
    return 0.0 if activity["streams"] else time.time() - activity["last_used"]


# ------------------------------------------------------------------------------------------------ connection
async def _healthy(base: str, token: str, timeout: float = 20) -> bool:
    """A busy worker (every core training) can answer slowly: be patient before calling it dead."""
    try:
        async with httpx.AsyncClient(timeout=timeout) as c:
            r = await c.get(base + "/ping", headers={"X-Agent-Token": token})
        return r.status_code == 200
    except httpx.HTTPError:
        return False


_last_ok = {"base": None, "at": 0.0}


async def _repair(w: dict) -> None:
    """The worker did not answer: reopen the tunnel; restart the agent only if its process is really gone."""
    if _tunnel["proc"] is not None and _tunnel["proc"].returncode is not None:
        _close_tunnel()  # only a dead tunnel: a live one may be carrying a video stream
    _last_ok["at"] = 0.0
    for _ in range(3):
        try:
            await _connect(w)
            _log(w, "reconnected to the worker")
            return
        except WorkerUnavailable:
            await asyncio.sleep(2)
    if w["provider"] == "local":
        await _start_local(w)
        return
    alive = await ssh(w, f'kill -0 "$(cat "$HOME/{REMOTE_WORK}/agent.pid")" 2>/dev/null && echo alive || echo dead',
                      timeout=60)
    if "alive" in alive:
        raise WorkerUnavailable("the worker is busy and not answering yet; try again in a moment")
    _log(w, "the worker agent had stopped; starting it again (runs in progress were lost)")
    await start_agent(w)


async def _connect(w: dict) -> str:
    if w["provider"] == "local":
        base = f"http://127.0.0.1:{config.GPU_AGENT_PORT}"
    else:
        base = await _open_tunnel(w)
    if _last_ok["base"] == base and time.time() - _last_ok["at"] < 15:  # checked moments ago (TensorBoard fires many requests)
        return base
    if not await _healthy(base, w["token"]):
        raise WorkerUnavailable("agent does not answer")
    _last_ok.update(base=base, at=time.time())
    return base


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _ssh_opts() -> list[str]:
    return ["-i", str(config.VERDA_SSH_KEY), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={KNOWN_HOSTS}",
            "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4"]


def ssh_target(w: dict) -> str:
    return f"{config.VERDA_SSH_USER}@{w['ip']}"


def ssh_command(w: dict) -> str:
    """For people: the command that opens a shell on the worker."""
    return shlex.join(["ssh", *_ssh_opts(), ssh_target(w)])


async def _open_tunnel(w: dict) -> str:
    async with _tunnel_lock:
        return await _open_tunnel_locked(w)


async def _open_tunnel_locked(w: dict) -> str:
    proc = _tunnel["proc"]
    if proc is None or proc.returncode is not None or _tunnel.get("ip") != w.get("ip"):
        _close_tunnel()
        port = _free_port()
        log = open(TUNNEL_LOG, "ab")  # ssh's complaints go to a file: an undrained pipe would eventually block it
        proc = await asyncio.create_subprocess_exec(
            "ssh", *_ssh_opts(), "-N", "-o", "ExitOnForwardFailure=yes",
            "-L", f"127.0.0.1:{port}:127.0.0.1:{config.GPU_AGENT_PORT}", ssh_target(w),
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=log)
        log.close()
        _tunnel.update(proc=proc, port=port, ip=w.get("ip"))
        for _ in range(40):  # wait until the local end of the tunnel accepts connections
            if proc.returncode is not None:
                err = TUNNEL_LOG.read_text(errors="replace").strip() if TUNNEL_LOG.is_file() else ""
                raise WorkerUnavailable(f"SSH tunnel failed: {err[-300:]}")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    break
            except OSError:
                await asyncio.sleep(0.25)
    return f"http://127.0.0.1:{_tunnel['port']}"


async def close_tunnel() -> None:
    proc = _tunnel["proc"]
    _close_tunnel()
    if proc is not None:
        await proc.wait()


def _close_tunnel() -> None:
    proc = _tunnel["proc"]
    if proc is not None and proc.returncode is None:
        proc.terminate()
    _tunnel.update(proc=None, port=None, ip=None)


async def ssh(w: dict, command: str, *, stdin: bytes | None = None, timeout: float = 120) -> str:
    proc = await asyncio.create_subprocess_exec(
        "ssh", *_ssh_opts(), ssh_target(w), command,
        stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(stdin), timeout)
    except TimeoutError:
        proc.kill()
        raise WorkerUnavailable(f"remote command timed out after {timeout:.0f}s: {command[:80]}") from None
    text = out.decode(errors="replace")
    if proc.returncode != 0:
        raise WorkerUnavailable(f"remote command failed ({proc.returncode}): {command[:80]}\n{text[-1500:]}")
    return text


# ------------------------------------------------------------------------------------------------ local provider
async def _start_local(w: dict) -> None:
    base = f"http://127.0.0.1:{config.GPU_AGENT_PORT}"
    if await _healthy(base, w["token"]):
        _log(w, f"reusing the local agent on port {config.GPU_AGENT_PORT}")
        return
    LOCAL_WORK.mkdir(parents=True, exist_ok=True)
    (LOCAL_WORK / "agent_token").write_text(w["token"])
    log = open(LOCAL_WORK / "agent.log", "ab")
    _local["proc"] = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "kone_sim.agent:app", "--host", "127.0.0.1", "--port", str(config.GPU_AGENT_PORT)],
        cwd=config.ROOT / "sim", env={**os.environ, "KONE_WORKDIR": str(LOCAL_WORK), "KONE_AGENT_TOKEN": w["token"],
                                      "KONE_MAX_PARALLEL": str(config.GPU_MAX_PARALLEL)},
        stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    log.close()
    w.update(instance_type="this machine", price_per_hour=0, currency="eur", location="local")
    _log(w, f"started the local agent (pid {_local['proc'].pid}, work dir {LOCAL_WORK})")
    for _ in range(60):
        if await _healthy(base, w["token"], timeout=2):
            return
        if _local["proc"].poll() is not None:
            raise WorkerUnavailable(f"local agent exited; see {LOCAL_WORK / 'agent.log'}")
        await asyncio.sleep(0.5)
    raise WorkerUnavailable("local agent did not answer within 30 s")


# ------------------------------------------------------------------------------------------------ Verda provider
BOOTSTRAP = r"""
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
SUDO=""; [ "$(id -u)" = 0 ] || SUDO=sudo
# A fresh machine runs cloud-init and its own apt-get for a while after boot; wait instead of failing on the lock.
command -v cloud-init >/dev/null && $SUDO cloud-init status --wait >/dev/null 2>&1 || true
APT="$SUDO apt-get -o DPkg::Lock::Timeout=600 -qq"
if ! command -v rsync >/dev/null || ! ldconfig -p | grep -q 'libEGL.so.1' || ! ldconfig -p | grep -q 'libOSMesa'; then
  $APT update
  $APT install -y rsync libegl1 libgl1 libglvnd0 libosmesa6 >/dev/null
fi
if [ ! -x "$HOME/.local/bin/uv" ] && ! command -v uv >/dev/null; then
  curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null
fi
mkdir -p "$HOME/{code}" "$HOME/{work}"
echo bootstrap-ok
"""

START_AGENT = r"""
set -euo pipefail
cd "$HOME/{code}/sim"
if [ -f "$HOME/{work}/agent.pid" ]; then kill "$(cat "$HOME/{work}/agent.pid")" 2>/dev/null || true; sleep 1; fi
GL=egl; nvidia-smi >/dev/null 2>&1 || GL=osmesa
KONE_WORKDIR="$HOME/{work}" KONE_MAX_PARALLEL={parallel} MUJOCO_GL=$GL setsid nohup "$HOME/{code}/.venv/bin/uvicorn" kone_sim.agent:app \
  --host 127.0.0.1 --port {port} >> "$HOME/{work}/agent.log" 2>&1 < /dev/null &
echo $! > "$HOME/{work}/agent.pid"
echo started
"""


GPU_CHECK = (
    "import torch, warp as wp; wp.config.quiet = True; wp.init(); assert torch.cuda.is_available(), 'no CUDA'; "
    "p = torch.cuda.get_device_properties(0); torch.ones(1, device='cuda').sum().item(); "
    "print(f'{torch.cuda.device_count()}x {p.name} sm_{p.major}{p.minor}, torch CUDA {torch.version.cuda}, "
    "warp {wp.__version__}', flush=True)"
)


def _deploy_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=config.ROOT,
                         capture_output=True, text=True, check=True).stdout.splitlines()
    files = [f for f in out if f.startswith(DEPLOY_PATHS) and not f.startswith(DEPLOY_EXCLUDE) and (config.ROOT / f).is_file()]
    for extra in DEPLOY_EXTRA:  # absent until fetched: the scenes then only offer the built-in arm
        files += sorted(str(p.relative_to(config.ROOT)) for p in (config.ROOT / extra).rglob("*") if p.is_file())
    return files


async def deploy_code(w: dict) -> None:
    """rsync the sim workspace to the worker and install it (fast when nothing changed)."""
    files = "\n".join(_deploy_files()).encode()
    rsh = shlex.join(["ssh", *_ssh_opts()])
    proc = await asyncio.create_subprocess_exec(
        "rsync", "-az", "--files-from=-", "-e", rsh, f"{config.ROOT}/", f"{ssh_target(w)}:{REMOTE_CODE}/",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    out, _ = await asyncio.wait_for(proc.communicate(files), 600)
    if proc.returncode != 0:
        raise WorkerUnavailable(f"rsync failed: {out.decode(errors='replace')[-800:]}")
    _log(w, "code uploaded; installing Python packages (first time: a few minutes, PyTorch is large)")
    uv = '"$HOME/.local/bin/uv"'
    await ssh(w, f'cd "$HOME/{REMOTE_CODE}" && {uv} sync --package kone-sim --frozen --quiet', timeout=1800)
    # torch cu132 and warp 1.20 need a CUDA 13 driver (>= 580) for Blackwell (sm_120). Without a working GPU the
    # agent trains GPU presets on the CPU instead, so a bad image/driver only shows up here and in the run's state.
    try:
        info = await ssh(w, f'cd "$HOME/{REMOTE_CODE}/sim" && "$HOME/{REMOTE_CODE}/.venv/bin/python" -c {shlex.quote(GPU_CHECK)}',
                         timeout=300)
        _log(w, f"GPU check: {info.strip()[-300:]}")
    except Exception as e:  # noqa: BLE001  (informational)
        _log(w, f"GPU check failed, GPU practice runs will train on the CPU: {str(e)[-300:]}")


async def start_agent(w: dict) -> None:
    await ssh(w, f'umask 077 && mkdir -p "$HOME/{REMOTE_WORK}" && cat > "$HOME/{REMOTE_WORK}/agent_token"',
              stdin=w["token"].encode())
    await ssh(w, START_AGENT.format(code=REMOTE_CODE, work=REMOTE_WORK, port=config.GPU_AGENT_PORT,
                                    parallel=config.GPU_MAX_PARALLEL))
    for _ in range(60):
        try:
            await _connect(w)
            return
        except WorkerUnavailable:
            await asyncio.sleep(1)
    log = await ssh(w, f'tail -n 30 "$HOME/{REMOTE_WORK}/agent.log" || true')
    raise WorkerUnavailable(f"agent did not start:\n{log}")


async def _start_verda(w: dict) -> None:
    if not verda_api.configured():
        raise WorkerUnavailable("GPU_PROVIDER=verda needs VERDA_CLIENT_ID and VERDA_CLIENT_SECRET")
    pub = config.VERDA_SSH_KEY.with_name(config.VERDA_SSH_KEY.name + ".pub")
    if not config.VERDA_SSH_KEY.is_file() or not pub.is_file():
        raise WorkerUnavailable(f"SSH key {config.VERDA_SSH_KEY} (+ .pub) not found; set VERDA_SSH_KEY")
    api = verda_api.Verda()

    if not w.get("instance_id"):
        key_id = await api.ensure_ssh_key(pub.read_text(), name="kone-backend")
        types, available = await api.instance_types("eur"), await api.availability(config.VERDA_SPOT)
        itype, location = verda_api.choose_instance_type(
            types, available, wanted=config.VERDA_INSTANCE_TYPE, min_vcpus=config.VERDA_MIN_VCPUS,
            max_price=config.VERDA_MAX_PRICE_PER_HOUR, need_gpu=config.VERDA_REQUIRE_GPU, spot=config.VERDA_SPOT,
            location=config.VERDA_LOCATION)
        price = float(itype.get("spot_price" if config.VERDA_SPOT else "price_per_hour") or 0)
        image = verda_api.choose_image(await api.images(itype["instance_type"]), config.VERDA_IMAGE)
        hostname = f"kone-worker-{secrets.token_hex(3)}"
        _log(w, f"creating {itype['instance_type']} in {location} ({price:.2f} {itype.get('currency', 'eur').upper()}/h"
                f"{', spot' if config.VERDA_SPOT else ''}, image {image})")
        w["instance_id"] = await api.create_instance(
            instance_type=itype["instance_type"], image=image, hostname=hostname, ssh_key_ids=[key_id],
            location=location, description="Kone policy training worker (deleted automatically when idle)",
            is_spot=config.VERDA_SPOT, os_volume_gb=config.VERDA_OS_VOLUME_GB)
        w.update(instance_type=itype["instance_type"], price_per_hour=price, currency=itype.get("currency", "eur"),
                 location=location, hostname=hostname, image=image, ip=None)
        _log(w, f"instance {w['instance_id']} ordered")

    deadline = time.time() + 1200
    while True:
        try:
            inst = await api.instance(w["instance_id"])
        except verda_api.VerdaError as e:
            if e.status == 404:  # deleted in the console: order a new one next time
                w["instance_id"] = None
                raise WorkerUnavailable("the Verda instance no longer exists; try again to create a new one") from e
            raise
        status = inst.get("status")
        if status == "running" and inst.get("ip"):
            break
        if status in ("error", "discontinued", "offline") or time.time() > deadline:
            raise WorkerUnavailable(f"instance {w['instance_id']} is {status!r}")
        await asyncio.sleep(10)
    if w.get("ip") != inst["ip"]:
        w["ip"] = inst["ip"]
        if KNOWN_HOSTS.is_file():  # Verda reuses IPs; forget an older machine's host key
            subprocess.run(["ssh-keygen", "-R", w["ip"], "-f", str(KNOWN_HOSTS)], capture_output=True)
    _log(w, f"instance running at {w['ip']}; waiting for SSH")

    deadline = time.time() + 600
    while True:
        try:
            await ssh(w, "true", timeout=20)
            break
        except WorkerUnavailable:
            if time.time() > deadline:
                raise
            await asyncio.sleep(5)
    _log(w, "installing system packages and uv")
    await ssh(w, BOOTSTRAP.replace("{code}", REMOTE_CODE).replace("{work}", REMOTE_WORK), timeout=900)
    await deploy_code(w)
    _log(w, "starting the worker agent")
    await start_agent(w)
