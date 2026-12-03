"""Prompt -> ``warehouse_brief/v1``: Claude when a key is configured, a deterministic parser otherwise."""

from __future__ import annotations

import re

from kone_api.integrations import anthropic
from kone_api.llm.prompts import BRIEF_SYSTEM, BRIEF_TOOL
from kone_sim.scene import check_item

_NUM = r"(\d+(?:[.,]\d+)?)"
_STOP = {"we", "pack", "and", "into", "the", "a", "an", "of", "our", "also", "sometimes", "some", "ship", "sell", "with", "plus", "or", "to"}


def rule_brief(prompt: str) -> dict:
    """Deterministic fallback parser used when no LLM key is configured."""
    text = prompt.replace(",", " , ")
    area = re.search(_NUM + r"\s*(?:m²|m2|sqm|square met)", prompt.replace(",", ""))
    items, assumptions = [], ["masses estimated from size at 300 kg/m³", "one packing station shown"]
    pat = re.compile(r"([A-Za-z][A-Za-z \-]*?)\s*\(\s*" + _NUM + r"(?:\s*[×x]\s*" + _NUM + r")?(?:\s*[×x]\s*" + _NUM + r")?\s*cm(\s+across)?\s*\)")
    for m in pat.finditer(text):
        words = [w for w in re.findall(r"[a-z\-]+", m.group(1).lower()) if w not in _STOP][-2:]
        if not words:
            continue
        dims = [float(d.replace(",", ".")) / 100 for d in m.group(2, 3, 4) if d]
        if m.group(5) or len(dims) == 1:
            shape, size = "cylinder", [dims[0], dims[0], round(max(dims[0] * 0.4, 0.02), 3)]
            if not m.group(5):
                shape, size = "box", [dims[0]] * 3
            else:
                assumptions.append(f"{' '.join(words)}: height assumed to be 40% of the diameter")
        else:
            shape, size = "box", (dims + [dims[-1]])[:3]
        vol = size[0] * size[1] * size[2] * (0.785 if shape == "cylinder" else 1)
        items.append({"item_id": re.sub(r"(?:(?<=[xz])es|(?<=[cs]h)es|(?<=[^s])s)$", "", "_".join(words)), "shape": shape,
                      "size_m": size, "mass_kg": round(max(vol * 300, 0.02), 3), "mass_estimated": True})
    a = float(area.group(1)) if area else 500.0
    if not area:
        assumptions.append("floor area not given; assumed 500 m²")
    return {"floor_area_m2": a, "aisles": max(2, min(12, round(a ** 0.5 / 5.5))), "shelf_rows_per_aisle": 2,
            "items": items, "assumptions": assumptions}


async def make_brief(prompt: str) -> dict:
    prompt = prompt[:4000]
    if anthropic.configured():
        try:
            return finish_brief(await anthropic.tool_call(BRIEF_SYSTEM, [{"role": "user", "content": prompt}], BRIEF_TOOL), "claude")
        except Exception as e:  # fall back, but say so
            return finish_brief(rule_brief(prompt), f"rule_parser (Claude call failed: {type(e).__name__})")
    return finish_brief(rule_brief(prompt), "rule_parser")


def finish_brief(brief: dict, source: str) -> dict:
    brief = {"schema": "warehouse_brief/v1", **{k: v for k, v in brief.items() if k != "schema"}}
    brief.setdefault("task", {"template_id": "pick_place_v1", "from": "tote", "to": "shipping_carton"})
    brief.setdefault("assumptions", [])
    for i in brief.setdefault("items", []):  # boxes lie flat: longest side first, height last
        size = [float(x) for x in i["size_m"]]
        i["size_m"] = sorted(size, reverse=True) if i["shape"] == "box" else size
    brief["items"] = [check_item(i) for i in brief["items"]]
    brief["source"] = source
    return brief
