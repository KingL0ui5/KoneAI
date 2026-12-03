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


def make_quote(scene: dict) -> dict:
    rep = reports.get(mjcf_sha256(scene))
    blocked = not_for_sale(scene)
    return {"schema": "quote/v1", "quote_id": f"q_{uuid.uuid4().hex[:6]}", "scene_id": scene["scene_id"],
            "scene_revision": scene["revision"], "template_id": scene["task"]["template_id"], "config_hash": config_hash(scene),
            **price(scene), "creem_product_id": store["products"].get("robot_pack"),
            "validation_pass": bool(rep and rep.get("overall_pass")) and not blocked,
            **({"not_for_sale_reason": blocked} if blocked else {}),
            "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")}
