"""Keenable-sourced parts list and motor check. Every web number keeps its source URL and the time it was read."""

from __future__ import annotations

import asyncio
import time

from kone_api.integrations import keenable
from kone_api.store import save, store
from kone_sim.robots import SO101, robot_spec
from kone_sim.scene import ACTUATOR

BOM_PARTS = [  # part, qty, search query, highest plausible unit price, text the product name must contain
    ("Feetech STS3215 serial bus servo (12 V)", 6, "Feetech STS3215 12V 30kg serial bus servo buy", 60, "3215"),
    ("Serial bus servo driver board (USB)", 1, "Waveshare serial bus servo driver board STS3215 buy", 40, "servo"),
    ("USB camera module", 1, "USB camera module 1080p UVC for SO-101 robot arm buy", 80, "camera"),
    ("12 V 5 A power supply for the servos", 1, "12V 5A DC power adapter 5.5x2.1 SO-101 STS3215 buy", 40, "12"),
]
PRINT_EUR_PER_M = 60.0  # our own estimate for a printed link, not a quote
WEB_TTL_S = 6 * 3600


async def cached(name: str, make, refresh: bool = False) -> dict:
    """Keenable results are cached with their retrieval time so the demo never waits on the web twice."""
    hit = store["web"].get(name)
    if hit and not refresh and time.time() - hit["t"] < WEB_TTL_S:
        return hit["v"]
    try:
        value = await make()
    except Exception as e:
        if hit:
            return {**hit["v"], "stale_reason": f"refresh failed: {type(e).__name__}"}
        return {"error": f"{type(e).__name__}: {e}"}
    store["web"][name] = {"t": time.time(), "v": value}
    save()
    return value


async def build_bom(scene: dict, refresh: bool = False) -> dict:
    """``bom/v1`` for a scene: bought parts priced from the web, printed links sized from the robot's presets."""
    spec = robot_spec(scene["robot"].get("asset_id"))
    if spec.asset_id != SO101:  # the parts list below is the SO-101's; nothing is searched for other robots
        return {"schema": "bom/v1", "scene_id": scene["scene_id"], "scene_revision": scene["revision"], "currency": "EUR", "lines": [],
                "total_cents": 0, "total_is_complete": False, "fx": {"rates_per_eur": {"EUR": 1.0}, "source_url": None, "retrieved_at": None},
                "prices_as_of": None, "notes": [f"There is no parts list for the {spec.name} yet; we only have one for the SO-101 arm."],
                "search_provider": "none"}
    found = await asyncio.gather(cached("fx", keenable.eur_rates, refresh),
                                 *[cached(f"price:{q}", lambda q=q, cap=cap, must=must: keenable.find_price(q, cap, must), refresh)
                                   for _, _, q, cap, must in BOM_PARTS])
    fx, prices = found[0], found[1:]
    rates = fx.get("rates", {"EUR": 1.0})
    lines, notes, total, complete = [], [], 0.0, True
    for n, ((part, qty, q, _, _), hit) in enumerate(zip(BOM_PARTS, prices), 1):
        eur = None
        if hit.get("unit_price") and rates.get(hit.get("currency")):
            eur = round(hit["unit_price"] / rates[hit["currency"]] * 100)
            total += eur * qty
        else:
            complete = False
        lines.append({"line": n, "part": part, "qty": qty, "unit_price_cents": eur, "currency": "EUR",
                      "listed_price": {"amount": hit["unit_price"], "currency": hit["currency"], "page_price": hit.get("page_price"),
                                       "pack_quantity": hit.get("pack_quantity")} if hit.get("unit_price") else None,
                      "other_prices": hit.get("other_prices", []),
                      "price_confidence": hit.get("price_confidence", "estimate"), "supplier": hit.get("supplier"),
                      "source_url": hit.get("source_url"), "source_title": hit.get("source_title"), "in_stock": hit.get("in_stock"),
                      "alternatives": hit.get("alternatives", []), "retrieved_at": hit.get("retrieved_at"), "query": q,
                      **({"error": hit["error"]} if hit.get("error") else {})})
    p = scene["robot"]["params"]
    for name, key in (("Upper arm link", "upper_arm_length"), ("Forearm link", "forearm_length")):
        cents = round(p[key] * PRINT_EUR_PER_M * 100)
        total += cents
        lines.append({"line": len(lines) + 1, "part": f"{name}, {p[key] * 100:.0f} cm (3D-printed)", "qty": 1, "unit_price_cents": cents,
                      "currency": "EUR", "price_confidence": "estimate", "supplier": "print-on-demand or self-print",
                      "stl": f"{key.replace('_length', '')}_{round(p[key] * 1000):04d}.stl"})
    lines.append({"line": len(lines) + 1, "part": "AprilTag labels for tote and carton (print at home)", "qty": 2,
                  "unit_price_cents": 0, "currency": "EUR", "price_confidence": "estimate", "supplier": "self-print"})
    if not complete:
        notes.append("Some parts have no readable price yet, so the total is a lower bound.")
    notes.append("Printed-link prices are our own estimate. Shipping and import duty are not included.")
    return {"schema": "bom/v1", "scene_id": scene["scene_id"], "scene_revision": scene["revision"], "currency": "EUR", "lines": lines,
            "total_cents": round(total), "total_is_complete": complete,
            "fx": {"rates_per_eur": rates, "source_url": fx.get("source_url"), "retrieved_at": fx.get("retrieved_at")},
            "prices_as_of": max([l["retrieved_at"] for l in lines if l.get("retrieved_at")], default=None), "notes": notes,
            "search_provider": "Keenable" + ("" if keenable.keyed() else " (keyless public endpoint)")}


async def servo_spec(refresh: bool = False) -> dict:
    """Web-sourced STS3215 figures next to the value the simulation uses, so the customer can check our motor model."""
    spec = await cached("servo_spec", keenable.servo_spec, refresh)
    model_nm = ACTUATOR["force"]
    readings = spec.get("readings", [])
    agree = [r for r in readings if abs(r["stall_torque_nm"] - model_nm) < 0.15]
    return {**spec, "model_stall_torque_nm": model_nm, "sources_agreeing": len(agree), "sources_read": len(readings),
            "note": ("The simulation uses the 12 V figure. Sources quoting a lower torque refer to the 7.4 V variant; "
                     "the parts list therefore specifies the 12 V servo.") if readings else "No source could be read."}
