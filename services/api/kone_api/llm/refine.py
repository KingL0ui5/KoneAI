"""Follow-up chat: the customer changes the brief in plain words ("add a second kind of box", "the reels weigh 300 g")."""

from __future__ import annotations

import json

from kone_api.integrations import anthropic
from kone_api.llm.generate import finish_brief
from kone_api.llm.prompts import REFINE_SYSTEM, REFINE_TOOL

_BRIEF_KEYS = ("floor_area_m2", "aisles", "shelf_rows_per_aisle", "items", "assumptions")


async def refine_brief(brief: dict, messages: list[dict]) -> dict:
    """Returns {"reply", "changed", "brief"}; the brief is re-checked against the robot's limits by our own code."""
    current = {k: brief.get(k) for k in _BRIEF_KEYS}
    current["items"] = [{k: i[k] for k in ("item_id", "shape", "size_m", "mass_kg", "mass_estimated")} for i in brief.get("items", [])]
    convo = [{"role": m["role"], "content": str(m["content"])[:2000]} for m in messages[-10:] if m.get("role") in ("user", "assistant")]
    while convo and convo[0]["role"] != "user":
        convo.pop(0)
    out = await anthropic.tool_call(REFINE_SYSTEM + "\n\nCurrent brief:\n" + json.dumps(current), convo, REFINE_TOOL)
    new = finish_brief({**out["brief"], "task": brief.get("task")} if brief.get("task") else out["brief"], "claude")
    queries = [q for q in out.get("add_labware") or [] if isinstance(q, str) and q.strip()][:3]
    return {"reply": out["reply"], "changed": bool(out.get("changed", True)), "brief": new, "add_labware": queries}
