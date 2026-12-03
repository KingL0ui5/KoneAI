"""The wet-lab flow: find a protocol (Keenable), read it (Claude), shortlist hardware (Keenable + Claude) and sell
the Protocol Pack (Creem)."""

from __future__ import annotations

import asyncio
import json

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse, Response

from kone_api import config
from kone_api.bom import cached
from kone_api.config import ROOT
from kone_api.integrations import anthropic, creem
from kone_api.store import save
from kone_api.wetlab import hardware, orders, sources
from kone_api.wetlab.protocol import read_protocol
from kone_sim.pipette_cell import run_plan as simulate_plan

router = APIRouter(prefix="/api")
EXAMPLES = ROOT / "contracts"


def _need_claude() -> None:
    if not anthropic.configured():
        raise HTTPException(503, "Reading a protocol needs a Claude key on the backend. The saved example still works.")


@router.post("/protocol/find")
async def find(body: dict):
    """A request in plain words -> web pages that are likely to hold the protocol."""
    request = str(body.get("request", "")).strip()
    if len(request) < 3:
        raise HTTPException(422, "Describe the protocol, or name the paper or kit.")
    try:
        return await sources.find_sources(request)
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Keenable search failed: {type(e).__name__}") from e


@router.post("/protocol/read")
async def read(body: dict):
    """A page (url), pasted text or the text of a dropped paper (text + title) -> checked ``protocol/v1`` with its ``run_plan/v1``."""
    _need_claude()
    url, text = str(body.get("url") or "").strip(), str(body.get("text") or "").strip()
    if not (sources.looks_like_url(url) or len(text) >= 40):
        raise HTTPException(422, "Give a web address, or paste the protocol text.")
    try:
        protocol = await read_protocol(url=url or None, text=text or None, title=str(body.get("title") or "").strip()[:160] or None)
    except LookupError as e:
        raise HTTPException(422, str(e)) from e
    except (RuntimeError, httpx.HTTPError) as e:
        raise HTTPException(502, f"The protocol could not be read: {str(e)[:200] or type(e).__name__}") from e
    orders.bucket("protocols")[protocol["protocol_id"]] = protocol
    save()
    return {"protocol": protocol, "shortlist": orders.current_shortlist(protocol["protocol_id"])}


@router.get("/protocol/demo")
async def demo():
    """The saved qPCR example (a real earlier run), so the page has something to show without any key."""
    try:
        protocol = json.loads((EXAMPLES / "protocol.example.json").read_text(encoding="utf-8"))
        shortlist = json.loads((EXAMPLES / "hardware_shortlist.example.json").read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise HTTPException(404, "No saved example in contracts/.") from e
    pid = protocol["protocol_id"]
    orders.bucket("protocols").setdefault(pid, protocol)
    orders.bucket("shortlists").setdefault(pid, {c["id"]: c for c in shortlist["categories"]})
    return {"protocol": orders.get_protocol(pid), "shortlist": orders.current_shortlist(pid), "saved_example": True}


@router.get("/hardware/categories")
async def categories():
    return [{"id": k, "label": v["label"]} for k, v in hardware.CATEGORIES.items()]


@router.get("/protocol/orders/{order_id}")
async def get_order(order_id: str):
    order = orders.bucket("protocol_orders").get(order_id)
    if not order:
        raise HTTPException(404, "unknown order")
    await orders.confirm_with_creem(order)
    return orders.public(order)


@router.get("/protocol/orders/{order_id}/protocol_pack.zip")
async def download(order_id: str):
    order = orders.bucket("protocol_orders").get(order_id)
    if not order:
        raise HTTPException(404, "unknown order")
    return Response(orders.build_pack(order), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="protocol_pack_{order_id}.zip"'})


@router.post("/protocol/checkout")
async def checkout(body: dict):
    return await orders.start_order(body.get("quote_id", ""), body.get("account"))


@router.get("/protocol/{protocol_id}")
async def get_protocol(protocol_id: str):
    return {"protocol": orders.get_protocol(protocol_id), "shortlist": orders.current_shortlist(protocol_id)}


@router.post("/protocol/{protocol_id}/hardware")
async def shortlist(protocol_id: str, body: dict):
    """One category of the shortlist. The website asks for the categories side by side and fills each in as it arrives."""
    _need_claude()
    protocol = orders.get_protocol(protocol_id)
    category = body.get("category")
    if category not in hardware.CATEGORIES:
        raise HTTPException(422, "unknown category")
    req, dil = protocol["plan"]["requirements"], protocol["plan"]["dilution_series"]
    key = f"hw:{category}:{req['smallest_volume_ul']:g}:{req['reaction_volume_ul']:g}:{req['dilution_transfer_ul']:g}:{dil['points']}:{dil['dilution_factor']:g}:{req['chemistry']}"
    result = await cached(key, lambda: hardware.shortlist_category(category, req, dil), bool(body.get("refresh")))
    if result.get("error"):
        raise HTTPException(502, f"The search failed: {result['error'][:200]}")
    orders.bucket("shortlists").setdefault(protocol_id, {})[category] = result
    save()
    return result


@router.post("/protocol/{protocol_id}/simulate")
async def simulate(protocol_id: str, body: dict):
    """Run the plan in the MuJoCo pipetting cell with the scripted controller (``pipetting_run/v1``). ``phases`` picks
    which parts of the protocol to run; without it, only the dilution series."""
    plan = orders.get_protocol(protocol_id)["plan"]

    def number(name: str, default: float, lo: float, hi: float) -> float:
        try:
            return min(max(float(body.get(name, default)), lo), hi)
        except (TypeError, ValueError):
            return default

    try:
        offset = tuple(min(max(float(v), -5.0), 5.0) for v in (body.get("labware_offset_mm") or [0, 0])[:2])
    except (TypeError, ValueError):
        offset = (0.0, 0.0)
    if len(offset) != 2:
        offset = (0.0, 0.0)
    wanted = body.get("phases") if isinstance(body.get("phases"), list) else []
    phases = tuple(p for p in ("dilution_series", "master_mix", "template") if p in wanted) or ("dilution_series",)
    return await asyncio.to_thread(simulate_plan, plan, phases=phases, speed_mm_s=number("speed_mm_s", 150, 20, 800), labware_offset_mm=offset,
                                   repeatability_mm=number("repeatability_mm", 0, 0, 5), systematic_pct=number("systematic_pct", 0, 0, 30),
                                   random_pct=number("random_pct", 0, 0, 30), seed=int(number("seed", 0, 0, 1e6)))


@router.post("/protocol/{protocol_id}/quote")
async def quote(protocol_id: str):
    return orders.make_quote(protocol_id)


@router.get("/dev/pay-protocol/{order_id}")
async def dev_pay(order_id: str):
    """Simulated payment, only when no Creem key is configured."""
    order = orders.bucket("protocol_orders").get(order_id)
    if creem.mode() != "off" or not order:
        raise HTTPException(404)
    orders.mark_paid(order_id, "dev_simulated")
    return RedirectResponse(f"{config.WEB_URL}/studio/{order['protocol_id']}/pack?order={order_id}")
