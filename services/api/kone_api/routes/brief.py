"""The agent: prompt -> brief, and follow-up chat edits to the brief."""

from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException

from kone_api.integrations import anthropic
from kone_api.llm.generate import make_brief
from kone_api.llm.refine import refine_brief
from kone_api import labware
from kone_api.store import briefs, save, scenes
from kone_sim.scene import add_labware

router = APIRouter(prefix="/api")


@router.post("/brief")
async def brief(body: dict):
    prompt = str(body.get("prompt", "")).strip()
    if not prompt:
        raise HTTPException(422, "Describe your warehouse and what you pack.")
    return await make_brief(prompt)


_LABWARE_ASK = re.compile(r"^(?:please\s+)?(add|find|search|place|put)\b(.*\b(?:rack|plate|tube|dish|bottle|pipette|tip|reservoir|labware)\w*.*)", re.I)


def labware_query(text: str) -> str | None:
    """Without a Claude key: "add a tube rack" -> "tube rack"."""
    m = _LABWARE_ASK.match(text.strip())
    if not m:
        return None
    q = re.sub(r"^\s*(?:for\s+)?(?:an?|the|some|one)\s+", "", m.group(2), flags=re.I)
    q = re.sub(r"\s+(?:and\s+(?:add|place|put)\b.*|(?:on|to|onto)\s+(?:the|my)\s+(?:bench|table|scene).*)$", "", q, flags=re.I)
    return q.strip(" .!?") or None


async def place_labware(scene_id: str, queries: list[str]) -> tuple[str, dict | None]:
    """Search for each piece (the asset menu's search, with its cache) and stand the first result on the bench.
    Returns the sentence for the reply and the scene bundle if anything was added."""
    from kone_api.routes.simulations import _robot_card

    notes, added = [], False
    for q in [q.strip() for q in queries if isinstance(q, str) and q.strip()][:3]:
        try:
            found = await labware.search(q)
        except Exception as e:  # a failed web lookup must not lose the rest of the reply
            notes.append(f"The search for \"{q}\" failed ({e}).")
            continue
        asset = next((a for a in found.get("assets", []) if a.get("spec")), None)
        if not asset:
            notes.append(f"Nothing was found for \"{q}\".")
            continue
        old = scenes[scene_id]
        try:
            scene = add_labware(old, asset["spec"], name=str(asset["name"])[:120], source_url=asset.get("source_url"))
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            notes.append(f"{asset['name']} was not added: {e}.")
            continue
        scene["revision"] = old["revision"] + 1
        scenes[scene_id] = scene
        added = True
        notes.append(f"Added {asset['name']} ({asset['note']}) to the bench.")
    if not added:
        return " ".join(notes), None
    save()
    return " ".join(notes), {"scene": scenes[scene_id], "brief": briefs.get(scene_id), "robot_card": _robot_card(scenes[scene_id])}


@router.post("/brief/chat")
async def brief_chat(body: dict):
    if not body.get("brief") or not body.get("messages"):
        raise HTTPException(422, "brief and messages are required")
    scene_id = body.get("scene_id") if body.get("scene_id") in scenes else None
    if not anthropic.configured():
        last = body["messages"][-1]
        query = labware_query(str(last.get("content") or "")) if scene_id and last.get("role") == "user" else None
        if not query:
            raise HTTPException(503, "Chat edits need a Claude key; edit the description and read it again instead.")
        out = {"reply": "", "changed": False, "brief": body["brief"], "add_labware": [query]}
    else:
        try:
            out = await refine_brief(body["brief"], body["messages"])
        except RuntimeError as e:
            raise HTTPException(502, str(e)) from e
    queries = out.pop("add_labware", None) or []
    if queries and scene_id:
        note, bundle = await place_labware(scene_id, queries)
        out["reply"] = f"{out['reply']} {note}".strip()
        if bundle:
            out["scene"] = bundle
    return out
