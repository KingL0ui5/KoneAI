"""Keenable is the source of physical facts: search for real product pages, then fetch them with a JSON schema
so each page returns its stated dimensions and weight. Every value keeps the URL it came from.

This is the search -> fetch -> extract pipeline over Keenable's REST API. With a real KEENABLE_API_KEY the keyed
endpoints are used; otherwise the keyless public endpoints (rate-limited per IP).
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field

import httpx

from app import store
from app.config import is_real, settings
from app.contracts import now_iso

API = "https://api.keenable.ai"
APP_TITLE = "KoneAI"


class KeenableError(Exception):
    pass


_gate = asyncio.Lock()
_last_call = 0.0


async def _post(path: str, body: dict) -> dict:
    """One Keenable call. Keyless calls are limited to 10 URLs a second per IP, so they are spaced out and a
    429 is retried after the delay the API asks for."""
    global _last_call
    key = settings().keenable_api_key
    keyed = is_real(key)
    headers = {"X-API-Key": key} if keyed else {"X-Keenable-Title": APP_TITLE}
    async with _gate:
        for attempt in range(4):
            wait = _last_call + (0.0 if keyed else 1.2) - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                async with httpx.AsyncClient(timeout=60) as client:
                    res = await client.post(f"{API}{path}{'' if keyed else '/public'}", json=body, headers=headers)
            except httpx.HTTPError as e:
                raise KeenableError(f"Keenable unreachable: {type(e).__name__}") from e
            finally:
                _last_call = time.monotonic()
            if res.status_code != 429 or attempt == 3:
                break
            try:
                delay = float(res.headers.get("Retry-After", "2"))
            except ValueError:
                delay = 2.0
            if delay > 8:
                break
            await asyncio.sleep(delay)
    if res.status_code == 402:
        raise KeenableError("Keenable account is out of credits")
    if res.status_code == 429:
        raise KeenableError("Keenable rate limit reached; try again shortly")
    if res.status_code >= 400:
        raise KeenableError(f"Keenable returned {res.status_code}: {res.text[:200]}")
    return res.json()


async def search(query: str, max_results: int = 5) -> list[dict]:
    data = await _post("/v1/search", {"query": query, "max_results": max_results, "snippet_max_length": 200})
    return data.get("results", [])


async def fetch(urls: list[str], schema: dict, prompt: str | None = None) -> list[dict]:
    content: dict = {"schema": schema, "max_chars": 300}
    if prompt:
        content["prompt"] = prompt
    data = await _post("/v1/fetch", {"urls": urls, "content": content})
    return data.get("results", [])


_NUM = {"type": ["number", "null"]}
SPEC_SCHEMA = {
    "type": "object",
    "properties": {
        "product_name": {"type": ["string", "null"], "description": "The specific product or standard the figures describe"},
        "is_same_kind_of_item": {"type": "boolean", "description": "true only if the page gives figures for one unit of the requested item itself, not a different product, an accessory, or packaging rules"},
        "shape": {"type": ["string", "null"], "enum": ["box", "cylinder", None], "description": "cylinder for reels, drums, tins, rolls; box otherwise"},
        "length_cm": {**_NUM, "description": "Longest side of one unit in centimetres, exactly as stated on the page (convert units). null if not stated, or if the page only gives maximum or minimum allowed sizes"},
        "width_cm": {**_NUM, "description": "Second side in centimetres. null if not stated"},
        "height_cm": {**_NUM, "description": "Height or thickness in centimetres. null if not stated"},
        "diameter_cm": {**_NUM, "description": "Diameter in centimetres for round items. null if not stated or not round"},
        "weight_kg": {**_NUM, "description": "Actual weight of one unit in kilograms as stated on the page (convert units). null if not stated, or if the page only gives a maximum, limit, capacity or range"},
        "evidence": {"type": ["string", "null"], "description": "Short verbatim quote from the page that states the size and weight"},
    },
    "required": ["product_name", "is_same_kind_of_item", "shape", "length_cm", "width_cm", "height_cm", "diameter_cm", "weight_kg", "evidence"],
}


@dataclass
class Spec:
    """What a lookup found. `size_m` and `mass_kg` are None when no page stated them."""

    status: str  # sourced | not_found | error
    size_m: tuple[float, float, float] | None = None
    mass_kg: float | None = None
    shape: str | None = None
    product_name: str | None = None
    source_url: str | None = None
    source_title: str | None = None
    retrieved_at: str | None = None
    evidence: str | None = None
    note: str | None = None
    pages_read: int = 0
    extra: dict = field(default_factory=dict)


def _ok(v, lo: float, hi: float) -> bool:
    return isinstance(v, (int, float)) and lo <= v <= hi


def _parse(s: dict) -> tuple[tuple[float, float, float] | None, float | None, str]:
    """Plausibility-checked (size in metres lying flat, mass in kg, shape) from one page's structured answer."""
    mass = float(s["weight_kg"]) if _ok(s.get("weight_kg"), 0.001, 2000) else None
    dia, h = s.get("diameter_cm"), s.get("height_cm")
    sides = sorted((float(v) for v in (s.get("length_cm"), s.get("width_cm"), s.get("height_cm")) if _ok(v, 0.2, 400)), reverse=True)
    if s.get("shape") == "cylinder" and _ok(dia, 0.5, 400):
        height = float(h) if _ok(h, 0.2, 400) else (sides[-1] if sides else None)
        return ((round(dia / 100, 4), round(dia / 100, 4), round(height / 100, 4)) if height else None), mass, "cylinder"
    if len(sides) == 3:
        return (round(sides[0] / 100, 4), round(sides[1] / 100, 4), round(sides[2] / 100, 4)), mass, "box"
    return None, mass, "cylinder" if s.get("shape") == "cylinder" else "box"


def _cache_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:60] or "item"


async def lookup_spec(name: str, use_cache: bool = True, exclude: tuple[str, ...] = ()) -> Spec:
    """Finds real dimensions and weight for a named item. Never invents values: unknown fields stay None."""
    key = _cache_key(name)
    if use_cache and (hit := store.load("keenable", key)):
        return Spec(**hit)
    try:
        results = await search(f"{name} dimensions weight specifications", 5 + len(exclude))
        urls = [r["url"] for r in results if r.get("url") and r["url"] not in exclude][:5]
        if not urls:
            return Spec(status="not_found", note="Keenable found no pages for this item")
        pages = await fetch(urls, SPEC_SCHEMA, f'Requested item: "{name}". Report the physical size and weight of one unit of it, using only figures stated on the page.')
    except KeenableError as e:
        return Spec(status="error", note=str(e))

    best: tuple[int, Spec] | None = None
    readable = 0
    for page in pages:
        s = page.get("structured")
        if page.get("error") or not isinstance(s, dict) or page.get("url") in exclude:
            continue
        readable += 1
        if s.get("is_same_kind_of_item") is not True:
            continue
        size, mass, shape = _parse(s)
        score = (2 if mass else 0) + (1 if size else 0)
        if score and (best is None or score > best[0]):
            best = (
                score,
                Spec(
                    status="sourced",
                    size_m=size,
                    mass_kg=mass,
                    shape=shape,
                    product_name=s.get("product_name"),
                    source_url=page.get("url"),
                    source_title=page.get("title"),
                    retrieved_at=now_iso(),
                    evidence=(s.get("evidence") or "")[:300] or None,
                ),
            )
        if score == 3:
            break
    if best is None:
        return Spec(status="not_found", note=f"Read {readable} of {len(urls)} pages; none stated a size or weight", pages_read=readable)
    spec = best[1]
    spec.pages_read = readable
    store.save("keenable", key, spec.__dict__)
    return spec


PRICE_SCHEMA = {
    "type": "object",
    "properties": {
        "product_name": {"type": ["string", "null"]},
        "supplier": {"type": ["string", "null"], "description": "The shop or manufacturer selling it on this page"},
        "price": {**_NUM, "description": "Listed unit price as a number, exactly as stated. null if no price is shown"},
        "currency": {"type": ["string", "null"], "description": "ISO currency code of the listed price, e.g. GBP, EUR, USD"},
    },
    "required": ["product_name", "supplier", "price", "currency"],
}


async def lookup_part(query: str) -> dict:
    """A supplier page for a BOM line: source_url always when found; price only if the page lists one."""
    key = "part_" + _cache_key(query)
    if hit := store.load("keenable", key):
        return hit
    try:
        results = await search(f"{query} buy price", 4)
        urls = [r["url"] for r in results if r.get("url")][:4]
        pages = await fetch(urls, PRICE_SCHEMA) if urls else []
    except KeenableError as e:
        return {"status": "error", "note": str(e)}
    chosen = None
    for page in pages:
        s = page.get("structured")
        if page.get("error") or not isinstance(s, dict):
            continue
        cand = {
            "status": "sourced",
            "source_url": page.get("url"),
            "source_title": page.get("title"),
            "supplier": s.get("supplier"),
            "product_name": s.get("product_name"),
            "price": s.get("price") if _ok(s.get("price"), 0.01, 1e6) and s.get("currency") else None,
            "currency": s.get("currency") if _ok(s.get("price"), 0.01, 1e6) else None,
            "retrieved_at": now_iso(),
        }
        if chosen is None or (cand["price"] and not chosen["price"]):
            chosen = cand
        if cand["price"]:
            break
    if chosen is None:
        return {"status": "not_found", "note": "no readable supplier page found"}
    store.save("keenable", key, chosen)
    return chosen
