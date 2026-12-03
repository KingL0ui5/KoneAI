"""Prompt -> warehouse_brief/v1. The brief only records what the user said; sizes and weights the user did not
state start as labelled estimates and are then replaced by Keenable lookups."""

from __future__ import annotations

import json
import math
import re

import httpx

from app.config import is_real, settings
from app.contracts import BriefItem, WarehouseBrief
from app.llm.prompts import BRIEF_SYSTEM

# Typical values used only until (or unless) a Keenable lookup replaces them. Always flagged as estimates.
TYPICAL: list[tuple[str, str, tuple[float, float, float], float]] = [
    (r"phone ?case", "box", (0.16, 0.08, 0.02), 0.05),
    (r"reel|spool|drum", "cylinder", (0.3, 0.3, 0.15), 4.0),
    (r"tin|can\b|bucket|tub\b", "cylinder", (0.18, 0.18, 0.2), 5.0),
    (r"paper", "box", (0.31, 0.22, 0.26), 12.5),
    (r"tote|crate", "box", (0.6, 0.4, 0.3), 2.0),
    (r"small (box|parcel|carton)", "box", (0.25, 0.2, 0.15), 1.5),
    (r"large (box|parcel|carton)|big box", "box", (0.6, 0.4, 0.4), 12.0),
]
GENERIC = ("box", (0.4, 0.3, 0.25), 5.0)
DEFAULT_ITEMS = ["shipping carton", "cable reel", "box of A4 printer paper"]

_UNIT = {"mm": 0.001, "cm": 0.01, "m": 1.0}
_N = r"(\d+(?:\.\d+)?)"
_DIMS = re.compile(rf"{_N}\s*[x×]\s*{_N}\s*[x×]\s*{_N}\s*(mm|cm|m)\b", re.I)
_ACROSS = re.compile(rf"{_N}\s*(mm|cm|m)\s*(?:across|wide|diameter|in diameter)", re.I)
_MASS = re.compile(rf"{_N}\s*(kg|g)\b", re.I)
_VERBS = re.compile(r"\b(?:pack|handle|store|stock|move|shelve|stack|ship|receive|sell|carry|lift|load|unload|put away|put)(?:s|es|ing)?\b", re.I)
_STOP = re.compile(r"\b(?:into|onto|on to|in to|from|on the|to the|in our|in the|off the|every|each day|per day|so that|which|that|we|but|then)\b|[.;!?]", re.I)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "item"


def _singular(name: str) -> str:
    words = name.split()
    if not words:
        return name
    # The head noun is the word before "of" ("boxes of paper"), otherwise the last word.
    k = words.index("of") - 1 if "of" in words[1:] else len(words) - 1
    w = words[k]
    for end, rep in (("ies", "y"), ("sses", "ss"), ("xes", "x"), ("s", "")):
        if w.lower().endswith(end) and len(w) > len(end) + 1 and not w.lower().endswith("ss"):
            w = w[: -len(end)] + rep
            break
    words[k] = w
    return " ".join(words)


def _estimate(name: str) -> tuple[str, tuple[float, float, float], float]:
    for pattern, shape, size, mass in TYPICAL:
        if re.search(pattern, name, re.I):
            return shape, size, mass
    return GENERIC


def _split(segment: str) -> list[str]:
    """Splits a list like 'a (1×2×3 cm), b and c' on commas and 'and', ignoring anything inside brackets."""
    parts, depth, cur = [], 0, ""
    tokens = re.split(r"(\(|\)|,|\band\b|&)", segment)
    for tok in tokens:
        if tok == "(":
            depth += 1
        elif tok == ")":
            depth = max(0, depth - 1)
        if depth == 0 and tok in (",", "and", "&"):
            parts.append(cur)
            cur = ""
        else:
            cur += tok
    parts.append(cur)
    return [p.strip() for p in parts if p.strip()]


def parse_rules(prompt: str) -> dict:
    area = re.search(r"([\d][\d,.]*)\s*(?:m²|m2|sq\.?\s*m|square met)", prompt, re.I)
    items = []
    verb = _VERBS.search(prompt)
    if verb:
        rest = prompt[verb.end() :]
        # Cut at the first stop word that is outside brackets.
        depth, cut = 0, len(rest)
        for m in re.finditer(r"\(|\)|" + _STOP.pattern, rest, re.I):
            if m.group() == "(":
                depth += 1
            elif m.group() == ")":
                depth = max(0, depth - 1)
            elif depth == 0:
                cut = m.start()
                break
        for chunk in _split(rest[:cut]):
            name = re.sub(r"\(.*?\)", "", chunk)
            name = re.sub(rf"{_N}\s*(?:mm|cm|m|kg|g)\b", "", name)
            name = re.sub(r"^(?:a|an|the|our|some|lots of|many|mostly|mainly|also|\d+)\s+", "", name.strip(), flags=re.I).strip(" -:")
            if not name or len(name) > 50:
                continue
            item: dict = {"name": _singular(name), "shape": None, "size_cm": None, "mass_kg": None}
            if d := _DIMS.search(chunk):
                k = _UNIT[d.group(4).lower()] * 100
                item["size_cm"] = sorted((float(d.group(i)) * k for i in (1, 2, 3)), reverse=True)
            elif a := _ACROSS.search(chunk):
                item["diameter_cm"] = float(a.group(1)) * _UNIT[a.group(2).lower()] * 100
                item["shape"] = "cylinder"
            if w := _MASS.search(chunk):
                item["mass_kg"] = float(w.group(1)) * (1 if w.group(2).lower() == "kg" else 0.001)
            items.append(item)
    return {"floor_area_m2": float(area.group(1).replace(",", "")) if area else None, "items": items[:6]}


async def parse_llm(prompt: str) -> dict:
    s = settings()
    async with httpx.AsyncClient(timeout=40) as client:
        res = await client.post(
            f"{s.llm_base_url}/chat/completions",
            headers={"Authorization": f"Bearer {s.llm_api_key}"},
            json={"model": s.llm_model, "messages": [{"role": "system", "content": BRIEF_SYSTEM}, {"role": "user", "content": prompt}], "response_format": {"type": "json_object"}, "temperature": 0.1},
        )
    res.raise_for_status()
    text = res.json()["choices"][0]["message"]["content"]
    return json.loads(re.sub(r"^\s*```(?:json)?|```\s*$", "", text))


def _num(v, lo: float, hi: float) -> float | None:
    return float(v) if isinstance(v, (int, float)) and lo <= v <= hi else None


async def brief_from_prompt(prompt: str) -> WarehouseBrief:
    parsed_by, assumptions, parsed = "rules", [], None
    if is_real(settings().llm_api_key) and prompt.strip():
        try:
            parsed, parsed_by = await parse_llm(prompt), "llm"
        except Exception as e:  # noqa: BLE001 - any LLM failure falls back to the rules parser
            assumptions.append(f"language model unavailable ({type(e).__name__}); prompt read by rules instead")
    if not isinstance(parsed, dict):
        parsed = parse_rules(prompt)

    raw = [i for i in parsed.get("items") or [] if isinstance(i, dict) and isinstance(i.get("name"), str) and i["name"].strip()]
    if not raw:
        raw = [{"name": n} for n in DEFAULT_ITEMS]
        assumptions.append("no items recognised in the prompt; showing example items")

    items: list[BriefItem] = []
    for r in raw[:6]:
        name = r["name"].strip()
        shape, size, mass = _estimate(name)
        size_source = "estimate"
        stated = r.get("size_cm")
        if isinstance(stated, list) and len(stated) == 3 and all(_num(v, 0.2, 400) for v in stated):
            size, size_source = tuple(sorted((v / 100 for v in stated), reverse=True)), "prompt"
            shape = r.get("shape") if r.get("shape") in ("box", "cylinder") else "box"
        elif _num(r.get("diameter_cm"), 0.5, 400):
            d = r["diameter_cm"] / 100
            # The user gave the diameter only; height keeps the typical proportion until a lookup replaces it.
            size, shape = (d, d, round(d * (size[2] / size[0] if shape == "cylinder" else 0.5), 3)), "cylinder"
        elif r.get("shape") in ("box", "cylinder") and r["shape"] != shape:
            shape = r["shape"]
            size = (size[0], size[0], size[2]) if shape == "cylinder" else size
        stated_mass = _num(r.get("mass_kg"), 0.001, 2000)
        item_id = _slug(name)
        if any(i.item_id == item_id for i in items):
            continue
        items.append(
            BriefItem(
                item_id=item_id,
                name=name,
                shape=shape,
                size_m=size,
                mass_kg=stated_mass or mass,
                mass_estimated=stated_mass is None,
                size_source=size_source,
                lookup_status="skipped" if stated_mass and size_source == "prompt" else "pending",
                evidence="stated in the prompt" if stated_mass and size_source == "prompt" else None,
            )
        )

    area = _num(parsed.get("floor_area_m2"), 50, 100000)
    if area is None:
        assumptions.append("floor area assumed (none given)")
    floor = min(20000.0, max(100.0, area or 1200.0))
    assumptions.append("one robot cell has physics; the rest of the warehouse is scenery")
    return WarehouseBrief(
        floor_area_m2=floor,
        aisles=min(12, max(2, round(math.sqrt(floor) / 5))),
        items=items,
        assumptions=assumptions,
        parsed_by=parsed_by,
    )
