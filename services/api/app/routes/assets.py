"""Keenable-sourced warehouse pieces for the editor palette, and the sourced bill of materials."""

from __future__ import annotations

import asyncio
import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import store
from app.contracts import PaletteAsset, now_iso
from app.integrations import keenable
from app.llm.generate import _estimate
from app.routes.simulations import bundle, item_check, load_scene, save_scene
from app.sim.robot import JOINTS, Arm

router = APIRouter(prefix="/api")


class AssetQuery(BaseModel):
    query: str
    kind: str = "item"


@router.post("/scenes/{scene_id}/assets")
async def add_asset(scene_id: str, body: AssetQuery) -> dict:
    """Looks a warehouse piece up on the web and adds it to the palette with its real size and weight."""
    query = body.query.strip()[:80]
    if len(query) < 2:
        raise HTTPException(400, "Describe the piece to look up")
    spec = await keenable.lookup_spec(query)
    if spec.status == "error":
        raise HTTPException(502, spec.note or "Keenable lookup failed")
    if spec.status != "sourced" or spec.size_m is None:
        raise HTTPException(404, spec.note or "Keenable found pages for this, but none stated its full dimensions")

    scene = load_scene(scene_id)
    mass, estimated = (spec.mass_kg, False) if spec.mass_kg is not None else (_estimate(query)[2], True)
    kind, note = ("fixture" if body.kind == "fixture" else "item"), None
    if kind == "item" and (reason := item_check(spec.size_m, mass, scene)):
        kind, note = "fixture", f"Added as a fixed piece: {reason}."
    asset_id = "kn_" + re.sub(r"[^a-z0-9]+", "_", query.lower()).strip("_")[:30]
    scene.assets = [a for a in scene.assets if a.asset_id != asset_id]
    scene.assets.append(
        PaletteAsset(
            asset_id=asset_id,
            name=query,
            kind=kind,
            shape=spec.shape or "box",
            size_m=spec.size_m,
            mass_kg=mass,
            mass_estimated=estimated,
            color="#8bbf9f" if kind == "item" else "#9ca3af",
            source_url=spec.source_url,
            source_title=spec.source_title,
            retrieved_at=spec.retrieved_at,
            evidence=spec.evidence,
        )
    )
    scene.revision += 1
    save_scene(scene)
    return {**bundle(scene), "note": note, "asset_id": asset_id}


# Generic part categories for this simulated arm. They are candidates to source, not a validated design.
BOM_PARTS = [
    ("Joint servo actuator (motor + gearbox)", len(JOINTS), "industrial robot joint actuator servo motor harmonic gearbox"),
    ("Vacuum suction cup gripper", 1, "vacuum suction cup gripper for palletising robot"),
    ("Vacuum generator (ejector)", 1, "compact vacuum ejector generator for suction gripper"),
    ("Motion controller", 1, "EtherCAT multi-axis motion controller"),
    ("Depth camera", 1, "Intel RealSense D435 depth camera"),
]


@router.post("/scenes/{scene_id}/bom")
async def build_bom(scene_id: str, refresh: bool = False) -> dict:
    scene = load_scene(scene_id)
    arm = Arm.from_params(scene.robot.params)
    key = f"{scene_id}_u{round(arm.upper * 100)}_f{round(arm.fore * 100)}"
    if not refresh and (hit := store.load("bom", key)):
        return hit
    found = await asyncio.gather(*(keenable.lookup_part(q) for _, _, q in BOM_PARTS))
    lines = []
    for n, ((part, qty, _), f) in enumerate(zip(BOM_PARTS, found), start=1):
        sourced = f.get("status") == "sourced"
        gbp = sourced and f.get("price") and (f.get("currency") or "").upper() == "GBP"
        lines.append(
            {
                "line": n,
                "part": part,
                "qty": qty,
                "unit_price_pence": round(f["price"] * 100) if gbp else None,
                "listed_price": {"amount": f["price"], "currency": f["currency"]} if sourced and f.get("price") else None,
                "price_confidence": "listed" if sourced and f.get("price") else None,
                "supplier": f.get("supplier") if sourced else None,
                "candidate": f.get("product_name") if sourced else None,
                "source_url": f.get("source_url") if sourced else None,
                "source_title": f.get("source_title") if sourced else None,
                "retrieved_at": f.get("retrieved_at") if sourced else None,
                "note": None if sourced else f.get("note"),
            }
        )
    for label, length in (("Upper arm link", arm.upper), ("Forearm link", arm.fore)):
        lines.append({"line": len(lines) + 1, "part": f"{label}, {length:.2f} m (fabricated to length)", "qty": 1, "unit_price_pence": None, "listed_price": None, "price_confidence": None, "supplier": "fabricated", "candidate": None, "source_url": None, "source_title": None, "retrieved_at": None, "note": "made to the chosen preset length; not a catalogue part"})
    bom = {
        "schema": "bom/v1",
        "scene_id": scene_id,
        "scene_revision": scene.revision,
        "currency": "GBP",
        "lines": lines,
        "total_pence": None,
        "built_at": now_iso(),
        "note": "Part categories for the simulated arm with supplier pages found by Keenable. Candidates, not a validated design; no total because listed prices are in mixed currencies or missing.",
    }
    if all(f.get("status") != "error" for f in found):
        store.save("bom", key, bom)
    return bom
