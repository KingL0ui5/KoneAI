"""Labware search: query -> Keenable pages -> ``labware_spec/v1`` (published outer size and grid, with its source URL)
-> icon-menu assets. Only published dimensions are used; no CAD or mesh files are downloaded."""

from __future__ import annotations

import asyncio
import re
from urllib.parse import urlparse

from kone_api import bom
from kone_api.integrations import anthropic, keenable
from kone_api.labware_defaults import DEFAULTS, KIND_DEFAULT
from kone_api.labware_parse import parse_dimensions

ROUND_KINDS = ("tube", "dish", "beaker", "bottle")
GRID_KINDS = ("well_plate", "tube_rack", "tip_box", "box")
NEEDS_GRID = ("well_plate", "tube_rack", "tip_box")
OTHER_KINDS = ("pipette", "instrument")  # no grid, not round: a pipette upright in its stand, a benchtop machine as a solid box
GLYPHS = {"well_plate": "plate", "tube_rack": "rack", "tube": "bottle", "tip_box": "tips", "dish": "dish", "beaker": "beaker",
          "bottle": "bottle", "box": "box", "pipette": "pipette", "instrument": "instrument"}
KEYWORDS = [  # first match wins: "tip" and "rack" come before "tube" so "tip box" and "tube rack" land on the right kind
    ("tip_box", r"\btips?\b"), ("pipette", r"pipett(e|or)s?\b"),
    ("instrument", r"centrifuge(?!\s+(conical\s+)?tubes?\b)|vortex|thermo ?cycler|thermal ?cycler|pcr (machine|instrument|system)|plate reader|"
                   r"heat(ing)? block|\bbalance\b|shaker|incubator"),
    ("well_plate", r"plate|(?<![a-z])wells?\b"), ("tube_rack", r"\bracks?\b"),
    ("tube", r"\btubes?\b|falcon|conical|centrifuge"), ("dish", r"\bdish(es)?\b|petri"), ("beaker", r"beaker"),
    ("bottle", r"bottle|flask"),
]
MIN_MM, MAX_MM, MAX_ASSETS, MIN_ASSETS = 2.0, 1000.0, 8, 3
PIPETTE_HEIGHT_MM, PIPETTE_FOOT_MM, PIPETTE_MIN_FOOT_MM = (100.0, 400.0), 60.0, 50.0  # it stands upright in a small stand
INSTRUMENT_MIN_MM = 40.0
INSTRUMENT_DEFAULTS = [("centrifuge_mini", r"centrifuge"), ("thermocycler", r"cycler|pcr"), ("vortex", r"vortex")]


def classify(text: str) -> str:
    """Labware kind from keywords in a name or query; ``box`` when nothing matches."""
    low = text.lower()
    return next((kind for kind, pattern in KEYWORDS if re.search(pattern, low)), "box")


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:48].strip("_")


def _num(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None


def _m(mm: float | None, digits: int = 6) -> float | None:
    return None if mm is None else round(mm / 1000, digits)


def _fits(grid: dict, length: float, width: float) -> bool:
    return (grid["cols"] - 1) * grid["pitch_mm"] < length and (grid["rows"] - 1) * grid["pitch_mm"] < width


def _grid_m(grid: dict) -> dict:
    return {"rows": int(grid["rows"]), "cols": int(grid["cols"]), "pitch_m": _m(grid["pitch_mm"]),
            "hole_diameter_m": _m(_num(grid.get("hole_diameter_mm"))), "depth_m": _m(_num(grid.get("depth_mm")))}


def _read_grid(fields: dict, length: float, width: float) -> dict | None:
    rows, cols, pitch = _num(fields.get("rows")), _num(fields.get("columns")), _num(fields.get("pitch_mm"))
    if not (rows and cols and pitch) or rows != int(rows) or cols != int(cols):
        return None
    grid = {"rows": int(rows), "cols": int(cols), "pitch_mm": pitch, "hole_diameter_mm": fields.get("well_diameter_mm"),
            "depth_mm": fields.get("well_depth_mm")}
    if not _fits(grid, length, width):
        grid.update(rows=grid["cols"], cols=grid["rows"])
    return grid if _fits(grid, length, width) else None


def default_spec(key_or_kind: str) -> dict:
    """``labware_spec/v1`` with the standard size for a ``DEFAULTS`` key or a kind."""
    key = key_or_kind if key_or_kind in DEFAULTS else KIND_DEFAULT[key_or_kind]
    d = DEFAULTS[key]
    return {"schema": "labware_spec/v1", "id": key, "name": d["name"], "kind": d["kind"], "size_m": [_m(v, 5) for v in d["size_mm"]],
            "grid": _grid_m(d["grid"]) if d.get("grid") else None,
            "source": {"url": d.get("source_url"), "title": d.get("source_title"), "retrieved_at": None, "method": "default"},
            "confidence": "default"}


def spec_from_fields(name: str, kind: str, fields: dict, source: dict) -> dict | None:
    """``labware_spec/v1`` from dimensions read off a page (``parse_dimensions`` key names), or None without a usable outer size."""
    default = DEFAULTS[KIND_DEFAULT[kind]]
    height, confidence, grid = _num(fields.get("height_mm")), "read", None
    if kind == "pipette":
        dims = sorted((v for k in ("length_mm", "width_mm", "height_mm") if (v := _num(fields.get(k)))), reverse=True)
        if not dims or not PIPETTE_HEIGHT_MM[0] <= dims[0] <= PIPETTE_HEIGHT_MM[1]:
            return None
        foot = [max(v, PIPETTE_MIN_FOOT_MM) for v in dims[1:]] if len(dims) == 3 else [PIPETTE_FOOT_MM, PIPETTE_FOOT_MM]
        size, confidence = [*foot, dims[0]], "read" if len(dims) == 3 else "partial"
    elif kind in ROUND_KINDS:
        diameter = _num(fields.get("diameter_mm")) or _num(fields.get("length_mm"))
        if not (diameter and height):
            return None
        size = [diameter, diameter, height]
    else:
        sides = sorted((_num(fields.get("length_mm")), _num(fields.get("width_mm"))), key=lambda v: v or 0, reverse=True)
        if not sides[1]:
            return None
        if not height:
            height, confidence = float(default["size_mm"][2]), "partial"
        size = [*sides, height]
    if not all((INSTRUMENT_MIN_MM if kind == "instrument" else MIN_MM) <= v <= MAX_MM for v in size):
        return None
    if kind in GRID_KINDS:
        grid = _read_grid(fields, size[0], size[1])
        if not grid and kind in NEEDS_GRID:
            confidence = "partial"
    return {"schema": "labware_spec/v1", "id": f"labware_{_slug(name)}", "name": name, "kind": kind, "size_m": [_m(v, 5) for v in size],
            "grid": _grid_m(grid) if grid else None, "source": source, "confidence": confidence}


def _mm(metres: float, digits: int = 1) -> str:
    return f"{round(metres * 1000 + 1e-9, digits):g}"


def to_asset(spec: dict) -> dict:
    """The icon-menu tile for a spec: its size, grid and source in one line."""
    length, width, height = spec["size_m"]
    grid, url = spec["grid"], spec["source"]["url"]
    parts = [f"Ø {_mm(length)} × {_mm(height)} mm" if spec["kind"] in ROUND_KINDS else f"{_mm(length)} × {_mm(width)} × {_mm(height)} mm"]
    if grid:
        parts.append(f"{grid['rows']} × {grid['cols']}, {_mm(grid['pitch_m'], 2)} mm pitch")
    if spec["confidence"] == "partial":
        parts.append("stand footprint not stated" if spec["kind"] == "pipette" else "layout or height not stated")
    parts.append("standard size" if spec["confidence"] == "default" else urlparse(url or "").netloc.removeprefix("www.") or "web")
    return {"id": spec["id"], "kind": "labware", "name": spec["name"], "note": " · ".join(parts), "glyph": GLYPHS[spec["kind"]],
            "placeholder": True, "source_url": url, "spec": spec}


def _page_spec(query: str, page: dict) -> dict | None:
    structured = page.get("structured") or {}
    name = " ".join(str(structured.get("product_name") or page.get("title") or query).split())[:80]
    kind = classify(query)
    if kind not in OTHER_KINDS:  # a search for a pipette or a machine stays one, whatever else the page's name mentions
        kind = classify(f"{query} {name}")
    reads = [("structured", {k: v for k, v in structured.items() if v is not None}), ("text", parse_dimensions(page.get("content") or ""))]
    for method, fields in reads:
        source = {"url": page["url"], "title": page.get("title"), "retrieved_at": page.get("retrieved_at"), "method": method}
        if fields and (spec := spec_from_fields(name, kind, fields, source)):
            return spec
    return None


def _default_keys(query: str) -> list[str]:
    """The catalogue entries that stand for a query: every standard size of its kind, for a machine only the ones it names."""
    kind, low = classify(query), query.lower()
    if kind == "instrument":
        return [k for k, pattern in INSTRUMENT_DEFAULTS if re.search(pattern, low)] or [KIND_DEFAULT[kind]]
    return [KIND_DEFAULT[kind], *(k for k, d in DEFAULTS.items() if d["kind"] == kind and k != KIND_DEFAULT[kind])]


async def search(query: str, refresh: bool = False) -> dict:
    """Labware matching a query, sized from the pages Keenable finds, topped up with the kind's standard sizes when
    fewer than three pages state one."""
    q = " ".join(query.split())
    web = await bom.cached(f"labware:{q.lower()}", lambda: keenable.labware_pages(q), refresh)
    specs: dict[str, dict] = {}
    for page in web.get("pages", []):
        spec = _page_spec(q, page)
        if spec and spec["id"] not in specs:
            specs[spec["id"]] = spec
    found = list(specs.values())[:MAX_ASSETS]
    if len(found) < MIN_ASSETS:
        found += [default_spec(k) for k in _default_keys(q)]
    return {"query": q, "assets": [to_asset(s) for s in found],
            "search_provider": "Keenable" + ("" if keenable.keyed() else " (keyless public endpoint)"),
            "searched": web.get("searched", []), **({"error": web["error"]} if web.get("error") else {})}


SUGGEST_SYSTEM = """You help set up a robot at a wet-lab bench. From the user's description of their method, list the
pieces of labware that method needs on the bench (racks, plates, tubes, tip boxes, bottles, dishes, boxes), as short
web search queries that would find a product page with its dimensions, e.g. "96-well PCR plate" or "50 mL conical
tube rack". Only labware that the described method implies; no instruments, reagents or robots."""
SUGGEST_TOOL = {"name": "labware_queries", "description": "Search queries for the labware this method needs, and the robot arm that suits it.",
                "input_schema": {"type": "object", "required": ["queries"], "properties": {
                    "queries": {"type": "array", "maxItems": 4, "items": {"type": "string"}},
                    "robot": {"type": "string", "description": "id of the arm that suits this method best, from the list given"},
                    "robot_reason": {"type": "string", "description": "one short sentence, in plain words, on why that arm"}}}}
# What each arm is like, for the choice of a robot. Plain descriptions, no vendor figures.
ROBOT_NOTES = {"ufactory_lite6": "compact desktop arm with a short reach; suits light labware close together on a small bench",
               "franka_emika_panda": "7-axis research arm with a longer reach and a two-finger gripper; suits fiddly handling and awkward angles",
               "universal_robots_ur5e": "6-axis collaborative arm with a longer reach; suits larger or heavier pieces spread over a wide bench",
               "robotstudio_so101": "small low-cost desktop arm; suits very light items within a short reach"}
# Without a language model: a word in the method -> the arm it points to.
ROBOT_RULES = [(("bottle", "heavy", "large", "wide", "litre", "liter", "carboy"), "universal_robots_ur5e", "the job has larger or heavier pieces, which need the longer reach"),
               (("pipett", "delicate", "precis", "cap", "lid", "angle"), "franka_emika_panda", "the job needs careful handling, which suits the 7-axis arm")]
# Used when no language model is configured: a word in the method -> the labware it usually means.
SUGGEST_RULES = [("pcr", "96-well PCR plate"), ("plate", "96-well microplate"), ("50 ml", "50 mL conical tube rack"),
                 ("15 ml", "15 mL conical tube rack"), ("tube", "microcentrifuge tube rack"), ("pipett", "pipette tip box 200 uL"),
                 ("tip", "pipette tip box 200 uL"), ("dish", "petri dish 90 mm"), ("cultur", "petri dish 90 mm"),
                 ("bottle", "reagent bottle 250 mL"), ("reagent", "reagent bottle 250 mL"), ("media", "media bottle 500 mL"),
                 ("beaker", "glass beaker 250 mL"), ("cryo", "cryobox 81 place"), ("box", "cryobox 81 place"), ("rack", "tube rack")]


async def suggest(prompt: str, items: list[str], robots: list[str] | None = None, default_robot: str | None = None) -> dict:
    """Labware the described method needs, and the arm that suits it. A few search queries are drawn from the prompt
    (by Claude, or by keyword rules when no model is configured), each looked up through Keenable; the first sized
    result of each is suggested. ``robots`` are the arms on offer; the pick is always one of them."""
    text = " ".join([prompt, *items]).strip()
    robots = robots or []
    queries, by, robot, reason = [], "rules", None, ""
    if anthropic.configured() and text:
        try:
            arms = "\n".join(f"- {r}: {ROBOT_NOTES.get(r, 'robot arm')}" for r in robots)
            out = await anthropic.tool_call(SUGGEST_SYSTEM + (f"\n\nAlso choose the robot arm for this method from:\n{arms}" if robots else ""),
                                            [{"role": "user", "content": text}], SUGGEST_TOOL, max_tokens=400)
            queries, by = [str(q).strip() for q in out.get("queries", []) if str(q).strip()], "claude"
            if out.get("robot") in robots:
                robot, reason = out["robot"], str(out.get("robot_reason") or "").strip()
        except Exception:  # noqa: BLE001 - fall back to the rules below
            queries = []
    low = text.lower()
    if robots and robot is None:
        robot, reason = _rule_robot(low, robots, default_robot)
    if not queries:
        by = "rules"
        queries = list(dict.fromkeys(q for word, q in SUGGEST_RULES if word in low))
    queries = queries[:4]
    found = await asyncio.gather(*(search(q) for q in queries), return_exceptions=True)
    assets, seen = [], set()
    for q, res in zip(queries, found):
        hit = next((a for a in (res.get("assets", []) if isinstance(res, dict) else []) if a["id"] not in seen), None)
        if hit:
            seen.add(hit["id"])
            assets.append({**hit, "query": q})
    return {"queries": queries, "assets": assets, "by": by, "robot": {"id": robot, "reason": reason} if robot else None,
            "search_provider": "Keenable" + ("" if keenable.keyed() else " (keyless public endpoint)")}


PLAN_PIECES, PLAN_TIMEOUT_S = 6, 12.0
PLAN_SYSTEM = """You set up a robot at a wet-lab bench. From the user's description of their method, list the pieces
of labware that have to stand on the bench for it: what the description names and what the method implies (pipetting
needs a tip box, reagents need a bottle, samples in tubes need a rack). Give each a short name in the user's words and
the catalogue entry closest to it. Only labware; no instruments, reagents or robots."""
PLAN_TOOL = {"name": "bench_plan", "description": "The labware this method needs on the bench, and the robot arm that suits it.",
             "input_schema": {"type": "object", "required": ["pieces"], "properties": {
                 "pieces": {"type": "array", "maxItems": PLAN_PIECES, "items": {"type": "object", "required": ["name", "key"], "properties": {
                     "name": {"type": "string", "description": "short name, e.g. '96-well PCR plate'"},
                     "key": {"type": "string", "enum": list(DEFAULTS)}}}},
                 "robot": {"type": "string", "description": "id of the arm that suits this method best, from the list given"},
                 "robot_reason": {"type": "string", "description": "one short sentence, in plain words, on why that arm"}}}}


def plan_key(name: str) -> str:
    """The catalogue entry (a ``DEFAULTS`` key) a labware name stands for."""
    kind = classify(name)
    return "rack_50ml" if kind == "tube_rack" and re.search(r"\b50 ?ml\b", name.lower()) else KIND_DEFAULT[kind]


def _rule_robot(low: str, robots: list[str], default_robot: str | None) -> tuple[str, str]:
    hit = next(((r, why) for words, r, why in ROBOT_RULES if r in robots and any(w in low for w in words)), None)
    return hit or (default_robot if default_robot in robots else robots[0], "a compact arm suits light labware on a small bench")


async def plan_bench(text: str, robots: list[str] | None = None, default_robot: str | None = None) -> dict:
    """What stands on a new bench and which arm works at it, from the description of the method: up to six pieces
    (``name`` and ``key``, a ``DEFAULTS`` key or a kind ``default_spec`` takes) and one of ``robots`` with a reason.
    One Claude call with a short timeout, the keyword rules when no model is configured or the call fails. Nothing
    is looked up on the web, so this is fast enough to run while the scene is built."""
    text, robots = " ".join(text.split())[:4000], robots or []
    low = text.lower()
    pieces, by, robot, reason = [], "rules", None, ""
    if anthropic.configured() and text:
        try:
            arms = "\n".join(f"- {r}: {ROBOT_NOTES.get(r, 'robot arm')}" for r in robots)
            catalogue = "\n".join(f"- {k}: {d['name']} ({d['kind'].replace('_', ' ')})" for k, d in DEFAULTS.items())
            system = PLAN_SYSTEM + f"\n\nCatalogue:\n{catalogue}" + (f"\n\nAlso choose the robot arm for this method from:\n{arms}" if robots else "")
            out = await anthropic.tool_call(system, [{"role": "user", "content": text}], PLAN_TOOL, max_tokens=500, timeout=PLAN_TIMEOUT_S)
            for piece in out.get("pieces", []):
                name, key = " ".join(str(piece.get("name") or "").split())[:80], piece.get("key")
                if name and (key in DEFAULTS or key in KIND_DEFAULT):
                    pieces.append({"name": name, "key": key})
            if pieces:
                by = "claude"
            if out.get("robot") in robots:
                robot, reason = out["robot"], str(out.get("robot_reason") or "").strip()[:300]
        except Exception:  # noqa: BLE001 - fall back to the rules below
            pieces = []
    if not pieces:
        names = list(dict.fromkeys(q for word, q in SUGGEST_RULES if word in low))
        pieces = [{"name": n, "key": plan_key(n)} for n in names]
    if robots and not (robot and reason):
        robot, reason = _rule_robot(low, robots, default_robot)
    return {"pieces": pieces[:PLAN_PIECES], "robot": {"id": robot, "reason": reason} if robot else None, "by": by}


def catalog() -> dict:
    """Standard sizes for the menu's built-in tiles."""
    return {"assets": [to_asset(default_spec(k)) for k in DEFAULTS]}
