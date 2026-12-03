"""Settings and secrets. Every key is read here, once, and never leaves the backend."""

from __future__ import annotations

import os
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
ARTIFACTS = Path(os.environ.get("KONE_ARTIFACTS", ROOT / "artifacts"))  # tests point this at a temp dir
ARTIFACTS.mkdir(parents=True, exist_ok=True)
STORE_FILE = ARTIFACTS / "store.json"

# Team key file (git-ignored): {creem: ..., keenable: ..., claude: ...}. Real environment variables win.
KEY_FILE = ROOT / ".venv" / "api.yml"
_KEY_NAMES = {"creem": "CREEM_API_KEY", "keenable": "KEENABLE_API_KEY", "claude": "ANTHROPIC_API_KEY",
              "anthropic": "ANTHROPIC_API_KEY", "claude_workspace": "ANTHROPIC_WORKSPACE_ID"}


def _load_env() -> None:
    env_file = ROOT / ".env"
    for line in env_file.read_text().splitlines() if env_file.is_file() else []:
        if "=" in line and not line.strip().startswith("#"):
            k, v = (part.strip() for part in line.split("=", 1))
            quoted = re.match(r"""(["'])(.*?)\1""", v)  # KEY = "value" is accepted as well as KEY=value
            # Unquoted: drop a trailing comment, so "KEY=   # note" is an empty key and not a key called "# note".
            v = quoted.group(2) if quoted else re.sub(r"(^|\s+)#.*$", "", v)
            if v:
                os.environ.setdefault({"CLAUDE_API_KEY": "ANTHROPIC_API_KEY"}.get(k, k), v)
    if KEY_FILE.is_file():
        for k, v in (yaml.safe_load(KEY_FILE.read_text()) or {}).items():
            if v:
                os.environ.setdefault(_KEY_NAMES.get(str(k).lower(), str(k).upper()), str(v))


_load_env()

SIM_URL = os.environ.get("SIM_SERVER_URL", "http://127.0.0.1:8100")  # backend -> sim server
SIM_PUBLIC_WS = os.environ.get("SIM_PUBLIC_WS_URL", "ws://localhost:8100")  # browser -> sim server
SIM_SECRET = os.environ.get("SIM_TOKEN_SECRET", "dev-secret-change-me")
AUTH_SECRET = os.environ.get("AUTH_SECRET", "")  # signs login tokens; empty: one is generated and kept in the store
API_URL = os.environ.get("PUBLIC_API_URL", "http://localhost:8000")  # where Creem sends the buyer back
WEB_URL = os.environ.get("PUBLIC_WEB_URL", "http://localhost:4321")
CORS_ORIGINS = [o for o in os.environ.get("CORS_ORIGINS", f"{WEB_URL},http://127.0.0.1:4321").split(",") if o]
ANTHROPIC_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
ANTHROPIC_WORKSPACE = os.environ.get("ANTHROPIC_WORKSPACE_ID", "")
LLM_MODEL = os.environ.get("LLM_MODEL", "claude-haiku-5-5")
# Demo switch: lets a studio skip the training paywall (POST /api/training/bypass). Never set it where customers pay.
PAYWALL_BYPASS = os.environ.get("PAYWALL_BYPASS", "").lower() in ("1", "true", "yes", "on")
VALIDATION_EPISODES = int(os.environ.get("VALIDATION_EPISODES", "100"))

# GPU worker for training runs and policy playback. "local": the worker agent runs on this machine (development);
# "verda": a Verda instance, created on demand and deleted when idle (costs money: see kone_api/gpu/workers.py).
GPU_PROVIDER = os.environ.get("GPU_PROVIDER", "local").lower()
GPU_AGENT_PORT = int(os.environ.get("GPU_AGENT_PORT", "8200"))  # agent port on the worker (localhost there)
GPU_IDLE_MINUTES = float(os.environ.get("GPU_IDLE_MINUTES", "30"))  # delete an idle Verda worker after this long
GPU_MAX_ACTIVE_RUNS = int(os.environ.get("GPU_MAX_ACTIVE_RUNS", "8"))  # queued + running, across all customers
GPU_MAX_PARALLEL = int(os.environ.get("GPU_MAX_PARALLEL", "4"))  # runs training at once on the worker (share the cores)
VERDA_CLIENT_ID = os.environ.get("VERDA_CLIENT_ID", "")
VERDA_CLIENT_SECRET = os.environ.get("VERDA_CLIENT_SECRET", "")
VERDA_SSH_KEY = Path(os.environ.get("VERDA_SSH_KEY", "~/.ssh/id_ed25519_verda")).expanduser()  # private key path
VERDA_SSH_USER = os.environ.get("VERDA_SSH_USER", "root")
# Preferred type(s), "A,B": the first available wins; unset or empty: 8x RTX PRO 6000 96GB, 240 vCPU (FIN-03).
# None available: the best-ranked GPU type (integrations/verda.py GPU_TABLE) no dearer than the first preferred type's
# current Verda price, or than VERDA_MAX_PRICE_EUR_H when Verda does not list that type. Never a CPU-only type.
VERDA_INSTANCE_TYPE = os.environ.get("VERDA_INSTANCE_TYPE") or "8RTXPRO6000.240V"
VERDA_MIN_VCPUS = int(os.environ.get("VERDA_MIN_VCPUS", "16"))
VERDA_MAX_PRICE_PER_HOUR = float(os.environ.get("VERDA_MAX_PRICE_EUR_H")
                                 or os.environ.get("VERDA_MAX_PRICE_PER_HOUR") or "22.63")  # EUR
VERDA_REQUIRE_GPU = os.environ.get("VERDA_REQUIRE_GPU", "true").lower() not in ("0", "false", "no") # kept for callers: a CPU-only type is never rented
VERDA_LOCATION = os.environ.get("VERDA_LOCATION", "")  # empty: any location where the type is available
VERDA_IMAGE = os.environ.get("VERDA_IMAGE", "24.04.cuda13.4")  # missing for the chosen type: newest plain Ubuntu+CUDA
VERDA_OS_VOLUME_GB = int(os.environ.get("VERDA_OS_VOLUME_GB", "100"))
VERDA_SPOT = os.environ.get("VERDA_SPOT", "false").lower() in ("1", "true", "yes")
