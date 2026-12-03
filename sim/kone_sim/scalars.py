"""Training curves as JSON: every scalar in a run's TensorBoard logs, for a chart the website draws itself.

    read_scalars(Path("runs/<id>/out/tb"), since=12000) -> {"<tag>": [[step, value], ...], ...}

Used by the GPU worker agent (live run) and by the backend (a run already copied home). Readers are cached per
log directory and reloaded at most every RELOAD_S seconds, so polling every few seconds is cheap.
"""

from __future__ import annotations

import math
import threading
import time
from pathlib import Path

from tensorboard.backend.event_processing import event_accumulator

MAX_POINTS = 500
RELOAD_S = 3.0
_cache: dict[str, dict] = {}  # event dir -> {"acc", "loaded_at"}
_lock = threading.Lock()


def _event_dirs(logdir: Path) -> list[Path]:
    """SB3 writes tb/PPO_1/events.out.tfevents.*; a resumed run adds PPO_2, ... (all are merged)."""
    if not logdir.is_dir():
        return []
    return sorted({p.parent for p in logdir.rglob("events.out.tfevents*")})


def _accumulator(d: Path):
    key = str(d)
    with _lock:
        entry = _cache.get(key)
        if entry is None:
            entry = _cache[key] = {"acc": event_accumulator.EventAccumulator(key, size_guidance={"scalars": 0}),
                                   "loaded_at": 0.0, "lock": threading.Lock()}
    with entry["lock"]:
        if time.time() - entry["loaded_at"] >= RELOAD_S:
            entry["acc"].Reload()
            entry["loaded_at"] = time.time()
    return entry["acc"]


def downsample(points: list[list], limit: int = MAX_POINTS) -> list[list]:
    """At most ``limit`` evenly spaced points, always keeping the last one."""
    if len(points) <= limit:
        return points
    stride = len(points) / (limit - 1)
    out = [points[int(i * stride)] for i in range(limit - 1)]
    out.append(points[-1])
    return out


def read_scalars(logdir: Path, since: int | None = None) -> dict[str, list[list]]:
    """{tag: [[step, value], ...]} sorted by step, finite values only, points with step > ``since``."""
    merged: dict[str, dict[int, float]] = {}
    for d in _event_dirs(logdir):
        acc = _accumulator(d)
        for tag in acc.Tags().get("scalars", []):
            series = merged.setdefault(tag, {})
            for ev in acc.Scalars(tag):
                if math.isfinite(ev.value):
                    series[int(ev.step)] = float(ev.value)
    out = {}
    for tag, by_step in merged.items():
        points = [[s, v] for s, v in sorted(by_step.items()) if since is None or s > since]
        out[tag] = downsample(points)
    return out
