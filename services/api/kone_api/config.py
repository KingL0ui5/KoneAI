"""Settings and secrets. Every key is read here, once, and never leaves the backend."""

from __future__ import annotations

import os
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
ARTIFACTS = ROOT / "artifacts"
ARTIFACTS.mkdir(exist_ok=True)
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
VALIDATION_EPISODES = int(os.environ.get("VALIDATION_EPISODES", "100"))
