"""Keenable: web search and structured page reads. Every number we show from the web comes through here and keeps
its source URL and the time it was read."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

API = "https://api.keenable.ai"
NOT_SUPPLIERS = ("cards.keenable.ai",)  # summary cards, not a page you can buy from
MARKETPLACES = ("amazon.", "aliexpress.", "ebay.", "alibaba.", "temu.", "walmart.")

PRICE_SCHEMA = {
    "type": "object",
    "properties": {
        "product_name": {"type": ["string", "null"], "description": "Name of the main product sold on this page"},
        "price": {"type": ["number", "null"], "description": "Current price of ONE unit of the main product as shown on the page. null if the page shows no price."},
        "currency": {"type": ["string", "null"], "description": "ISO 4217 code of that price, e.g. USD, EUR, GBP"},
        "pack_quantity": {"type": ["integer", "null"], "description": "How many units that price buys (1 unless it is a multi-pack)"},
        "in_stock": {"type": ["boolean", "null"]},
    },
    "required": ["product_name", "price", "currency", "pack_quantity", "in_stock"],
}

SERVO_SCHEMA = {
    "type": "object",
    "properties": {
        "model": {"type": ["string", "null"], "description": "Servo model number, e.g. STS3215"},
        "stall_torque_kg_cm": {"type": ["number", "null"], "description": "Stall (locked rotor) torque in kg·cm"},
        "stall_torque_voltage_v": {"type": ["number", "null"], "description": "Voltage at which that stall torque is quoted"},
        "no_load_speed_rpm": {"type": ["number", "null"], "description": "No-load speed in RPM at the same voltage"},
        "gear_ratio": {"type": ["string", "null"], "description": "Gear ratio, e.g. 1:345"},
        "weight_g": {"type": ["number", "null"]},
        "resolution_steps_per_rev": {"type": ["integer", "null"], "description": "Position sensor resolution, steps per revolution"},
    },
    "required": ["model", "stall_torque_kg_cm", "stall_torque_voltage_v", "no_load_speed_rpm", "gear_ratio", "weight_g",
                 "resolution_steps_per_rev"],
}

LABWARE_SCHEMA = {
    "type": "object",
    "properties": {
        "product_name": {"type": ["string", "null"], "description": "Name of the main piece of labware or lab instrument described on this page"},
        "manufacturer": {"type": ["string", "null"], "description": "Manufacturer or brand of that labware"},
        "length_mm": {"type": ["number", "null"], "description": "Outer length (longest footprint side) in millimetres; the overall length of a handheld pipette. null for round items."},
        "width_mm": {"type": ["number", "null"], "description": "Outer width (shorter footprint side) in millimetres. null for round items."},
        "height_mm": {"type": ["number", "null"], "description": "Overall outer height in millimetres"},
        "diameter_mm": {"type": ["number", "null"], "description": "Outer diameter in millimetres, for round items (tube, dish, beaker, bottle)"},
        "rows": {"type": ["integer", "null"], "description": "Number of rows of wells or holes (along the width), e.g. 8 for a 96-well plate"},
        "columns": {"type": ["integer", "null"], "description": "Number of columns of wells or holes (along the length), e.g. 12 for a 96-well plate"},
        "pitch_mm": {"type": ["number", "null"], "description": "Centre-to-centre spacing of neighbouring wells or holes in millimetres"},
        "well_diameter_mm": {"type": ["number", "null"], "description": "Diameter of one well or hole at its opening in millimetres"},
        "well_depth_mm": {"type": ["number", "null"], "description": "Depth of one well or hole in millimetres"},
        "volume_ml": {"type": ["number", "null"], "description": "Volume of one well, tube or vessel in millilitres"},
    },
    "required": ["product_name", "manufacturer", "length_mm", "width_mm", "height_mm", "diameter_mm", "rows", "columns", "pitch_mm",
                 "well_diameter_mm", "well_depth_mm", "volume_ml"],
}

FX_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
FX_SCHEMA = {
    "type": "object",
    "properties": {c: {"type": ["number", "null"], "description": f"Euro foreign exchange reference rate: how many {c} for 1 EUR"}
                   for c in ("USD", "GBP", "CNY", "JPY", "CAD", "AUD")},
    "required": ["USD", "GBP", "CNY", "JPY", "CAD", "AUD"],
}


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _endpoint(kind: str) -> tuple[str, dict]:
    key = os.environ.get("KEENABLE_API_KEY", "")
    return (f"{API}/v1/{kind}", {"X-API-Key": key}) if key else (f"{API}/v1/{kind}/public", {"X-Keenable-Title": "robot-policy-studio"})


def keyed() -> bool:
    return bool(os.environ.get("KEENABLE_API_KEY"))


async def search(query: str, n: int = 5) -> list[dict]:
    url, headers = _endpoint("search")
    async with httpx.AsyncClient(timeout=25) as c:
        r = await c.post(url, headers=headers, json={"query": query, "max_results": n, "snippet_max_length": 240})
        r.raise_for_status()
        return r.json().get("results", [])


async def read_structured(urls: list[str], schema: dict, max_age_hours: float | None = 24) -> list[dict]:
    """One result per URL, in order: {"url", "title", "structured"} or {"url", "error"}."""
    url, headers = _endpoint("fetch")
    body: dict = {"urls": urls, "content": {"schema": schema}}
    if max_age_hours is not None:
        body["retrieval"] = {"max_age_hours": max_age_hours}
    async with httpx.AsyncClient(timeout=90) as c:
        r = await c.post(url, headers=headers, json=body)
        if r.status_code >= 400:
            return [{"url": u, "error": {"code": r.json().get("code", str(r.status_code))}} for u in urls]
        return r.json().get("results", [])


async def find_price(query: str, max_unit_price: float, must_contain: str = "", candidates: int = 5) -> dict:
    """Search for a part, read the top pages and return one that states a usable price. A shop's own page is preferred
    over a marketplace listing; a page whose product name lacks ``must_contain`` is treated as the wrong product."""
    results = [r for r in await search(query, candidates + 1) if urlparse(r["url"]).netloc not in NOT_SUPPLIERS][:candidates]
    out = {"query": query, "retrieved_at": now(), "source_url": None, "unit_price": None, "currency": None,
           "price_confidence": "estimate", "alternatives": [r["url"] for r in results]}
    if not results:
        return out
    out.update(source_url=results[0]["url"], source_title=results[0].get("title"), supplier=urlparse(results[0]["url"]).netloc)
    pages = await read_structured([r["url"] for r in results], PRICE_SCHEMA)
    priced = []
    for res, page in zip(results, pages):
        s = page.get("structured") or {}
        price, cur, name = s.get("price"), (s.get("currency") or "").upper(), s.get("product_name") or res.get("title") or ""
        if not isinstance(price, (int, float)) or price <= 0 or len(cur) != 3 or must_contain.lower() not in name.lower():
            continue
        pack = max(int(s.get("pack_quantity") or 1), 1)
        if price / pack > max_unit_price:  # a kit or a different product, not this part
            continue
        host = urlparse(res["url"]).netloc
        priced.append({"source_url": res["url"], "source_title": name, "supplier": host, "unit_price": round(price / pack, 2),
                       "currency": cur, "page_price": price, "pack_quantity": pack, "in_stock": s.get("in_stock"),
                       "price_confidence": "reseller" if any(m in host for m in MARKETPLACES) else "listed"})
    priced.sort(key=lambda c: c["price_confidence"] != "listed")  # stable: shop pages first, search order otherwise
    if priced:
        out.update(priced[0], other_prices=[{k: c[k] for k in ("supplier", "unit_price", "currency", "source_url")} for c in priced[1:]])
    return out


async def servo_spec() -> dict:
    """STS3215 figures read from the web, to cross-check the motor model used in simulation."""
    results = await search("Feetech STS3215 servo specifications stall torque kg.cm no-load speed", 5)
    pages = await read_structured([r["url"] for r in results], SERVO_SCHEMA) if results else []
    readings = []
    for res, page in zip(results, pages):
        s = page.get("structured") or {}
        if isinstance(s.get("stall_torque_kg_cm"), (int, float)) and 1 < s["stall_torque_kg_cm"] < 100:
            readings.append({**s, "stall_torque_nm": round(s["stall_torque_kg_cm"] * 0.0980665, 2), "source_url": res["url"],
                             "source_title": res.get("title"), "retrieved_at": now()})
    return {"actuator_id": "sts3215_v1", "readings": readings, "searched": [r["url"] for r in results]}


async def eur_rates() -> dict:
    """ECB euro reference rates (units of currency per 1 EUR), read through Keenable."""
    page = (await read_structured([FX_URL], FX_SCHEMA))[0]
    rates = {k: v for k, v in (page.get("structured") or {}).items() if isinstance(v, (int, float)) and v > 0}
    return {"rates": {"EUR": 1.0, **rates}, "source_url": FX_URL, "retrieved_at": now(), "ok": bool(rates)}


# --- wet-lab flow: plain web search and page text ------------------------------------------------------------------

_slots = asyncio.Semaphore(5)  # Keenable asks clients to send at most five calls at once


async def web_search(query: str, n: int = 8, snippet: int = 400, site: str | None = None) -> list[dict]:
    """Search results as {"title", "url", "snippet", "published_at"}; ``site`` limits them to one domain."""
    url, headers = _endpoint("search")
    body: dict = {"query": query, "max_results": n, "snippet_max_length": snippet}
    if site:
        body["site"] = site
    async with _slots, httpx.AsyncClient(timeout=25) as c:
        r = await c.post(url, headers=headers, json=body)
        r.raise_for_status()
    return [x for x in r.json().get("results", []) if x.get("url") and urlparse(x["url"]).netloc not in NOT_SUPPLIERS]


async def read_pages(urls: list[str], max_chars: int = 8000, max_age_hours: float | None = 168) -> dict[str, dict]:
    """Pages as markdown text: {url: {"title", "text"}}, only for the pages that could be read."""
    if not urls:
        return {}
    url, headers = _endpoint("fetch")
    body: dict = {"urls": urls, "content": {"max_chars": max_chars}}
    if max_age_hours is not None:
        body["retrieval"] = {"max_age_hours": max_age_hours}
    async with _slots, httpx.AsyncClient(timeout=90) as c:
        r = await c.post(url, headers=headers, json=body)
    if r.status_code >= 400:
        return {}
    out = {}
    for asked, page in zip(urls, r.json().get("results", [])):
        if page.get("content") and not page.get("error"):
            out[asked] = {"title": page.get("title") or "", "text": page["content"]}
    return out


async def labware_pages(query: str, n: int = 8) -> dict:
    """Pages that may state a piece of labware's dimensions: {"pages": [{"url", "title", "structured", "content",
    "retrieved_at"}], "searched": [urls]}. Without an API key Keenable returns the page text instead of "structured"."""
    results = [r for r in await search(f"{query} dimensions mm technical data", n + 2) if urlparse(r["url"]).netloc not in NOT_SUPPLIERS][:n]
    urls = [r["url"] for r in results]

    async def batch(part: list[str]) -> list[dict]:
        async with _slots:
            return await read_structured(part, LABWARE_SCHEMA)

    read = [page for part in await asyncio.gather(*(batch(urls[i:i + 4]) for i in range(0, len(urls), 4))) for page in part]
    pages = []
    for res, page in zip(results, read):
        structured = page.get("structured") if isinstance(page.get("structured"), dict) else None
        content = page.get("content") if isinstance(page.get("content"), str) else None
        if structured or content:
            pages.append({"url": res["url"], "title": page.get("title") or res.get("title"), "structured": structured,
                          "content": content[:20000] if content else None, "retrieved_at": now()})
    return {"pages": pages, "searched": [r["url"] for r in results]}
