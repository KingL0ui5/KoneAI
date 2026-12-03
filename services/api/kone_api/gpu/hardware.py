"""What the practice runs run on, for the website: "8x NVIDIA RTX PRO 6000 (96 GB) on Verda".

Verda: the running worker's instance type, else the preferred type (``VERDA_INSTANCE_TYPE``), named through the GPU
table in ``integrations/verda.py`` (no call to Verda). Local: the first GPU ``nvidia-smi`` reports, else the CPU.
"""

from __future__ import annotations

import functools
import subprocess

from kone_api import config
from kone_api.integrations import verda


def verda_type(name: str) -> dict:
    """{gpu, gpu_count, gpu_memory_gb, label} from a type name alone, e.g. "8RTXPRO6000.240V"."""
    t = {"instance_type": name, "gpu": {"description": name}}
    g = verda.gpu_info(t)
    return {"gpu": g["gpu"], "gpu_count": g["gpu_count"], "gpu_memory_gb": g["gpu_memory_gb"],
            "label": verda.gpu_label(t) if g["known"] else name}


@functools.lru_cache(maxsize=1)
def local_gpu() -> tuple[str, int] | None:
    """(name, memory in GB) of this machine's first NVIDIA GPU, or None."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    lines = [ln for ln in out.splitlines() if "," in ln]
    if not lines:
        return None
    name, mem = (p.strip() for p in lines[0].split(",", 1))
    try:
        return name, round(float(mem) / 1024)
    except ValueError:
        return name, 0


def describe(worker: dict | None = None) -> dict:
    """{provider, instance_type, gpu, gpu_count, gpu_memory_gb, label} for the running (or preferred) worker."""
    w = worker or {}
    if config.GPU_PROVIDER == "verda":
        running = w.get("instance_type") if w.get("provider") == "verda" and w.get("status") != "deleted" else None
        itype = running or next((n.strip() for n in config.VERDA_INSTANCE_TYPE.split(",") if n.strip()), "")
        info = verda_type(itype) if itype else {"gpu": None, "gpu_count": None, "gpu_memory_gb": None,
                                                "label": "a GPU machine"}
        return {"provider": "verda", "instance_type": itype or None, **info, "label": f"{info['label']} on Verda"}
    gpu = local_gpu()
    label = f"{gpu[0]}{f' ({gpu[1]} GB)' if gpu[1] else ''} on this machine" if gpu else "this machine (CPU)"
    return {"provider": config.GPU_PROVIDER, "instance_type": None, "gpu": gpu[0] if gpu else None,
            "gpu_count": 1 if gpu else 0, "gpu_memory_gb": gpu[1] if gpu else None, "label": label}
