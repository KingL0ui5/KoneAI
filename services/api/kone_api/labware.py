"""Labware search: query -> Keenable pages -> ``labware_spec/v1`` (published outer size and grid, with its source URL)
-> icon-menu assets. Only published dimensions are used; no CAD or mesh files are downloaded."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from kone_api import bom
from kone_api.integrations import keenable
from kone_api.labware_defaults import DEFAULTS, KIND_DEFAULT
from kone_api.labware_parse import parse_dimensions

ROUND_KINDS = ("tube", "dish", "beaker", "bottle")
GRID_KINDS = ("well_plate", "tube_rack", "tip_box", "box")
NEEDS_GRID = ("well_plate", "tube_rack", "tip_box")
GLYPHS = {"well_plate": "plate", "tube_rack": "rack", "tube": "bottle", "tip_box": "tips", "dish": "dish", "beaker": "beaker",
          "bottle": "bottle", "box": "box"}
KEYWORDS = [  # first match wins: "tip" and "rack" come before "tube" so "tip box" and "tube rack" land on the right kind
    ("tip_box", r"\btips?\b"), ("well_plate", r"plate|(?<![a-z])wells?\b"), ("tube_rack", r"\bracks?\b"),
    ("tube", r"\btubes?\b|falcon|conical|centrifuge"), ("dish", r"\bdish(es)?\b|petri"), ("beaker", r"beaker"),
    ("bottle", r"bottle|flask"),
]
MIN_MM, MAX_MM, MAX_ASSETS = 2.0, 1000.0, 4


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
    if kind in ROUND_KINDS:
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
    if not all(MIN_MM <= v <= MAX_MM for v in size):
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
        parts.append("layout or height not stated")
    parts.append("standard size" if spec["confidence"] == "default" else urlparse(url or "").netloc.removeprefix("www.") or "web")
    return {"id": spec["id"], "kind": "labware", "name": spec["name"], "note": " · ".join(parts), "glyph": GLYPHS[spec["kind"]],
            "placeholder": True, "source_url": url, "spec": spec}


def _page_spec(query: str, page: dict) -> dict | None:
    structured = page.get("structured") or {}
    name = " ".join(str(structured.get("product_name") or page.get("title") or query).split())[:80]
    kind = classify(f"{query} {name}")
    reads = [("structured", {k: v for k, v in structured.items() if v is not None}), ("text", parse_dimensions(page.get("content") or ""))]
    for method, fields in reads:
        source = {"url": page["url"], "title": page.get("title"), "retrieved_at": page.get("retrieved_at"), "method": method}
        if fields and (spec := spec_from_fields(name, kind, fields, source)):
            return spec
    return None


async def search(query: str, refresh: bool = False) -> dict:
    """Labware matching a query, sized from the pages Keenable finds; the kind's standard size when no page states one."""
    q = " ".join(query.split())
    web = await bom.cached(f"labware:{q.lower()}", lambda: keenable.labware_pages(q), refresh)
    specs: dict[str, dict] = {}
    for page in web.get("pages", []):
        spec = _page_spec(q, page)
        if spec and spec["id"] not in specs:
            specs[spec["id"]] = spec
    return {"query": q, "assets": [to_asset(s) for s in list(specs.values())[:MAX_ASSETS]] or [to_asset(default_spec(classify(q)))],
            "search_provider": "Keenable" + ("" if keenable.keyed() else " (keyless public endpoint)"),
            "searched": web.get("searched", []), **({"error": web["error"]} if web.get("error") else {})}


def catalog() -> dict:
    """Standard sizes for the menu's built-in tiles."""
    return {"assets": [to_asset(default_spec(k)) for k in DEFAULTS]}
