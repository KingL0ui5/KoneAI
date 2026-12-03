"""The only place prices are calculated (``quote/v1``). Fixed by the value delivered, not by our compute cost,
so an ROI-based price later replaces this one function."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

from kone_api.config import ROOT
from kone_api.integrations import creem
from kone_api.store import reports, store
from kone_sim.robots import SO101, robot_spec
from kone_sim.scene import config_hash, mjcf_sha256

# Training is priced in two parts. PLACEHOLDER figures: set them from the real Verda cost and the margin we want.
GPU_CENTS_PER_MINUTE = 60  # what one GPU minute costs us
COMPUTE_MARKUP = 2.0  # compute fee = our GPU cost x this
RESULT_FEE_MIN, RESULT_FEE_MAX = 500, 3000  # result fee for a pass exactly on the pass marks, and its cap
RESULT_CENTS_PER_POINT = 150  # per percentage point of success rate above the pass marks, averaged over the tests
CREEM_MIN_CENTS = 100  # Creem refuses smaller custom prices

TRAINED_CONFIGS = ROOT / "contracts" / "trained_configs.json"  # config hashes we already have a policy for


def price(scene: dict) -> dict:
    trained = set(json.loads(TRAINED_CONFIGS.read_text())) if TRAINED_CONFIGS.exists() else set()
    hit = config_hash(scene) in trained
    spec = creem.CATALOG["robot_pack"]
    return {"cache_hit": hit, "gpu_type": "verda_on_demand", "est_gpu_minutes": 0 if hit else 15,
            "price_cents": spec["price"], "currency": spec["currency"]}


def not_for_sale(scene: dict) -> str | None:
    """Why no Robot Pack exists for this scene's robot, or None. The pack (parts list, build steps) is written
    for the SO-101 arm only."""
    spec = robot_spec(scene["robot"].get("asset_id"))
    return None if spec.asset_id == SO101 else f"The Robot Pack is only available for the SO-101 arm so far, not for the {spec.name}."


def compute_fee(scene: dict) -> dict:
    """Paid before training: our estimated GPU cost with a markup. Nothing when a policy for this arm already exists."""
    p = price(scene)
    cents = round(p["est_gpu_minutes"] * GPU_CENTS_PER_MINUTE * COMPUTE_MARKUP)
    return {"price": max(cents, CREEM_MIN_CENTS) if cents else 0, "currency": "EUR",
            "est_gpu_minutes": p["est_gpu_minutes"], "cache_hit": p["cache_hit"]}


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
    blocked = not_for_sale(scene)
    return {"schema": "quote/v1", "quote_id": f"q_{uuid.uuid4().hex[:6]}", "scene_id": scene["scene_id"],
            "scene_revision": scene["revision"], "template_id": scene["task"]["template_id"], "config_hash": config_hash(scene),
            **price(scene), "creem_product_id": store["products"].get("robot_pack"),
            "validation_pass": bool(rep and rep.get("overall_pass")) and not blocked,
            **({"not_for_sale_reason": blocked} if blocked else {}),
            "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")}
