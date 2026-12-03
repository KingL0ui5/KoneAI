"""quote/v1 is the only place prices are calculated, so value-based pricing later replaces one function."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone

from app.config import settings
from app.contracts import Scene

PRODUCTS = {
    "robot_pack": {"name": "Robot Pack", "price_pence": 4900, "blurb": "Tuned planner, compiled robot model, sourced parts list, build notes and the simulation test report."},
    "retrain": {"name": "Retraining credits", "price_pence": 1900, "blurb": "Five more practice-run sessions when your items or layout change."},
}


def config_hash(scene: Scene) -> str:
    """Identifies a practised configuration: link lengths, task, and the physical items in the cell."""
    p = scene.robot.params
    items = sorted((o.asset_id, o.shape, tuple(round(v, 3) for v in o.size_m), round(o.mass_kg or 0, 3)) for o in scene.objects if o.kind == "item")
    digest = hashlib.sha256(repr(items).encode()).hexdigest()[:8]
    return f"pal_u{round(p['upper_arm_length'] * 100):03d}_f{round(p['forearm_length'] * 100):03d}_{scene.task['template_id']}_{digest}"


def quote(scene: Scene, product: str, cache_hit: bool) -> dict:
    s = settings()
    return {
        "schema": "quote/v1",
        "quote_id": f"q_{uuid.uuid4().hex[:8]}",
        "scene_id": scene.scene_id,
        "scene_revision": scene.revision,
        "template_id": scene.task["template_id"],
        "config_hash": config_hash(scene),
        "cache_hit": cache_hit,
        "product": product,
        "price_pence": PRODUCTS[product]["price_pence"],
        "creem_product_id": s.creem_product_robot_pack if product == "robot_pack" else s.creem_product_retrain,
        "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
