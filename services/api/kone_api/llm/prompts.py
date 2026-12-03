"""Prompts and tool schemas for the agent. The agent only ever fills in ``warehouse_brief/v1``."""

from __future__ import annotations

from kone_sim.scene import ITEM_MAX, ITEM_MIN

_ITEM = {
    "type": "object", "required": ["item_id", "shape", "size_m", "mass_kg", "mass_estimated"],
    "properties": {
        "item_id": {"type": "string", "description": "short snake_case singular name, e.g. phone_case"},
        "shape": {"enum": ["box", "cylinder"]},
        "size_m": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3,
                   "description": "metres. box: length, width, height lying flat (height is the smallest). "
                                  "cylinder: diameter, diameter, height"},
        "mass_kg": {"type": "number"},
        "mass_estimated": {"type": "boolean", "description": "true unless the customer stated the weight"},
    },
}
_BRIEF_PROPS = {
    "floor_area_m2": {"type": "number"},
    "aisles": {"type": "integer", "minimum": 1, "maximum": 20},
    "shelf_rows_per_aisle": {"type": "integer", "minimum": 1, "maximum": 4},
    "items": {"type": "array", "items": _ITEM},
    "assumptions": {"type": "array", "items": {"type": "string"},
                    "description": "only values you assumed or estimated yourself, never what the customer stated; "
                                   "one short plain sentence each, at most five"},
}

BRIEF_TOOL = {
    "name": "warehouse_brief", "description": "Record what the customer described.",
    "input_schema": {"type": "object", "required": ["floor_area_m2", "aisles", "shelf_rows_per_aisle", "items", "assumptions"],
                     "properties": _BRIEF_PROPS},
}

REFINE_TOOL = {
    "name": "update_brief", "description": "Reply to the customer and return the complete, updated brief.",
    "input_schema": {"type": "object", "required": ["reply", "changed", "brief"], "properties": {
        "reply": {"type": "string", "description": "one or two plain sentences for the customer: what changed, or the answer to their question"},
        "changed": {"type": "boolean", "description": "false when the brief is returned unchanged"},
        "brief": {"type": "object", "required": BRIEF_TOOL["input_schema"]["required"], "properties": _BRIEF_PROPS},
        "add_labware": {"type": "array", "maxItems": 3, "items": {"type": "string"},
                        "description": "only when the customer asks to find or add labware for the bench: one short web search query per piece, e.g. \"96-well PCR plate\""},
    }},
}

_RULES = f"""You work for Robot Policy Studio. A small warehouse describes what it packs; we show a small tabletop robot arm
packing those items from a tote into a shipping carton at one packing station.

Rules:
- List every item the customer packs, including ones that look too big or heavy. Do not filter: our code checks each
  item against the robot's limits ({ITEM_MIN * 100:.0f} to {ITEM_MAX * 100:.0f} cm, up to 500 g) and tells the customer.
- Use the customer's numbers exactly. Estimate only what is missing (a typical weight for that kind of item, a
  missing dimension) and list each estimate in assumptions.
- If the floor area is not given, assume 500 m2 and say so. Choose aisles to suit the floor area (about one per 250 m2).
- Plain language. Never mention JSON, schemas, policies or training."""

BRIEF_SYSTEM = _RULES + "\n\nFill in the brief from the customer's description."

REFINE_SYSTEM = _RULES + """

The customer already has a brief and now asks for a change or asks a question. Apply the change to the brief and
return the whole brief. You can add, remove or resize items, change weights and change the warehouse size. You
cannot change the robot, the task or prices: if asked, say so in the reply and return the brief unchanged.

If the customer asks to find, add or place a piece of labware on the bench (a rack, plate, tube, dish, bottle, pipette,
tip box, reservoir), put one search query per piece in add_labware, return the brief unchanged with changed false, and
say in the reply that you are looking for it. Do not say it was added: our code searches, places it and reports the
result after your reply."""
