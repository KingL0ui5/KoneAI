"""The only place prices are calculated (``quote/v1``). Fixed by the value delivered, not by our compute cost,
so an ROI-based price later replaces this one function."""

from __future__ import annotations

import json
import math
import uuid
from datetime import datetime, timedelta, timezone

import yaml

from kone_api.config import ROOT
from kone_api.integrations import creem
from kone_api.store import reports, store
from kone_sim.scene import config_hash, mjcf_sha256

# Training is priced in two parts. PLACEHOLDER figures: set them from the real Verda cost and the margin we want.
MACHINE_CENTS_PER_HOUR = 2263  # Verda 8RTXPRO6000.240V, the whole machine (EUR 22.63/h)
MACHINE_GPUS = 8
GPU_CENTS_PER_MINUTE = MACHINE_CENTS_PER_HOUR / 60 / MACHINE_GPUS  # what one GPU minute costs us (~4.7 cents)
COMPUTE_MARKUP = 2.0  # compute fee = our GPU cost x this
# GPU practice runs (trainer rsl_rl, e.g. pick_place_gpu): minutes = timesteps / (steps/s per GPU x GPUs) + startup.
GPU_STEPS_PER_S = 500_000  # PLACEHOLDER: env steps/s on one RTX PRO 6000 incl. PPO (train_gpu's estimate: 0.5-1M;
                           # not measured on it yet)
GPU_STARTUP_MINUTES = 3  # warp kernel compile, scene upload, policy export
TRAINING_PRESET = "pick_place_gpu"  # the preset the compute fee pays for (= gpu.training.DEFAULT_PRESET)
FALLBACK_TIMESTEPS = 200_000_000  # if the preset file is missing or has no total_timesteps
CPU_RUN_GPU_MINUTES = 15  # other presets (SB3 on CPU cores): a flat estimate
RESULT_FEE_MIN, RESULT_FEE_MAX = 500, 3000  # result fee for a pass exactly on the pass marks, and its cap
RESULT_CENTS_PER_POINT = 150  # per percentage point of success rate above the pass marks, averaged over the tests
CREEM_MIN_CENTS = 100  # Creem refuses smaller custom prices

TRAINED_CONFIGS = ROOT / "contracts" / "trained_configs.json"  # config hashes we already have a policy for


def gpu_estimate(preset: str = TRAINING_PRESET) -> dict:
    """GPUs, wall-clock minutes and GPU minutes a practice run of ``preset`` is expected to take."""
    try:
        cfg = yaml.safe_load((ROOT / "sim" / "configs" / f"{preset}.yaml").read_text()) or {}
    except (OSError, yaml.YAMLError):
        cfg = {"trainer": "rsl_rl"} if preset == TRAINING_PRESET else {}
    if cfg.get("trainer") != "rsl_rl":
        return {"gpus": 1, "est_minutes": CPU_RUN_GPU_MINUTES, "est_gpu_minutes": CPU_RUN_GPU_MINUTES}
    gpus = cfg.get("gpus", 1)
    gpus = MACHINE_GPUS if gpus in ("all", "auto") else max(1, min(int(gpus), MACHINE_GPUS))
    steps = float(cfg.get("total_timesteps") or FALLBACK_TIMESTEPS)
    minutes = steps / (GPU_STEPS_PER_S * gpus) / 60 + GPU_STARTUP_MINUTES
    return {"gpus": gpus, "est_minutes": math.ceil(minutes), "est_gpu_minutes": math.ceil(minutes * gpus)}


def price(scene: dict) -> dict:
    trained = set(json.loads(TRAINED_CONFIGS.read_text())) if TRAINED_CONFIGS.exists() else set()
    hit = config_hash(scene) in trained
    spec = creem.CATALOG["robot_pack"]
    return {"cache_hit": hit, "gpu_type": "verda_rtx_pro_6000",
            "est_gpu_minutes": 0 if hit else gpu_estimate()["est_gpu_minutes"],
            "price_cents": spec["price"], "currency": spec["currency"]}


def compute_fee(scene: dict, preset: str = TRAINING_PRESET) -> dict:
    """Paid before training: our estimated GPU cost with a markup. Nothing when a policy for this arm already exists."""
    hit = price(scene)["cache_hit"]
    est = {"gpus": 0, "est_minutes": 0, "est_gpu_minutes": 0} if hit else gpu_estimate(preset)
    cents = round(est["est_gpu_minutes"] * GPU_CENTS_PER_MINUTE * COMPUTE_MARKUP)
    return {"price": max(cents, CREEM_MIN_CENTS) if cents else 0, "currency": "EUR",
            "est_gpu_minutes": est["est_gpu_minutes"], "cache_hit": hit, "gpus": est["gpus"],
            "est_minutes": est["est_minutes"]}


def result_fee(scene: dict) -> dict:
    """Paid after training, only for a passed test report on this exact layout: more the further above the pass marks."""
    rep = reports.get(mjcf_sha256(scene))
    if not rep:
        return {"status": "testing", "price": None, "currency": "EUR", "points_above": None}
    if not rep.get("overall_pass"):
        return {"status": "not_passed", "price": None, "currency": "EUR", "points_above": None}
    margins = [max(t["value"] - t["threshold"], 0) * 100 for t in rep.get("tests", []) if t.get("metric") == "success_rate"]
    points = round(sum(margins) / len(margins), 1) if margins else 0.0
    return {"status": "passed", "price": min(RESULT_FEE_MIN + round(RESULT_CENTS_PER_POINT * points), RESULT_FEE_MAX),
            "currency": "EUR", "points_above": points}


def make_quote(scene: dict) -> dict:
    rep = reports.get(mjcf_sha256(scene))
    return {"schema": "quote/v1", "quote_id": f"q_{uuid.uuid4().hex[:6]}", "scene_id": scene["scene_id"],
            "scene_revision": scene["revision"], "template_id": scene["task"]["template_id"], "config_hash": config_hash(scene),
            **price(scene), "creem_product_id": store["products"].get("robot_pack"),
            "validation_pass": bool(rep and rep.get("overall_pass")),
            "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")}
