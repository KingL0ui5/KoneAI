"""labware_spec/v1 -> MJCF labware built only from primitives (boxes, cylinders) and sites; no mesh files.

Pure Python (no MuJoCo import) so the backend can import it. Units are SI, z is up, quaternions are [w, x, y, z].
Each piece has two layers: visible geoms that never collide (group 1) and a few invisible collision primitives
(group 3). Every grid slot gets a site, but the per-slot cylinders (wells, rack holes, tip stubs) are drawn only
when rows * cols <= MAX_DRAWN_SLOTS (400, so a 384-well plate is still drawn); above that (1536-well plates) one
tinted patch covers the slot area.

Collision models: well plates and tip boxes are one solid box; tube racks and boxes are an open-top shell (floor and
four walls) plus, for grids of up to MAX_DIVIDERS partitions, the partitions between slots, so a tube dropped into a
slot stays upright in it; tubes, dishes and beakers are one solid cylinder; a bottle is two (body and neck); a
pipette on its stand is two boxes (base plate and the column above it); an instrument is one solid box.
"""

from __future__ import annotations

import math

GRID_KINDS = ("well_plate", "tube_rack", "tip_box", "box")
ROUND_KINDS = ("tube", "dish", "beaker", "bottle")
OTHER_KINDS = ("pipette", "instrument")
MAX_DRAWN_SLOTS = 400
MAX_DIVIDERS = 24  # most partitions (rows - 1 + cols - 1) a rack or box gets
MIN_SIZE, MAX_SIZE = 0.001, 1.0  # allowed range of each outer dimension, metres
EPS = 0.0002  # a face that slot cylinders show through stops this far below their tops
DISH_H = 0.015  # a "dish" of 30 mm or taller is drawn as a stack of dishes about this high
DENSITY = {"well_plate": 250.0, "tube_rack": 100.0, "tip_box": 150.0, "box": 100.0,  # kg per m3 of outer volume
           "tube": 250.0, "dish": 150.0, "beaker": 300.0, "bottle": 300.0, "pipette": 2200.0, "instrument": 60.0}
WALL = 0.003  # wall of racks and boxes
PLATE = 0.004  # floor and top plate of racks and boxes
TIP_BOX_FILL = 0.8  # share of a tip box's height that is solid; the tips stand above it
WHITE, CLEAR, WELL, DARK, TIP = "0.93 0.94 0.95 1", "0.80 0.90 0.95 0.35", "0.45 0.66 0.80 1", "0.12 0.13 0.15 1", "0.97 0.84 0.35 1"
GREY, CAP, GLASS = "0.42 0.45 0.50 1", "0.16 0.38 0.72 1", "0.75 0.86 0.92 0.7"
SHAFT, CASE, GO = "0.80 0.82 0.85 1", "0.86 0.87 0.89 1", "0.20 0.70 0.45 1"
ROUND_RGBA = {"tube": "0.80 0.90 0.95 0.45", "dish": "0.85 0.92 0.95 0.35", "beaker": "0.80 0.90 0.95 0.3", "bottle": "0.70 0.50 0.25 0.6"}


def _v(xs) -> str:
    return " ".join(f"{x:.5g}" for x in xs)


def _layer(rgba: str | None) -> str:
    return f'rgba="{rgba}" contype="0" conaffinity="0" group="1"' if rgba else 'rgba="0 0 0 0" group="3"'


def _box(n: str, name: str, lx: float, ly: float, z0: float, z1: float, rgba: str | None = None, xy=(0.0, 0.0)) -> str:
    """Axis-aligned box of full size lx x ly between z0 and z1; without rgba it is an invisible collider."""
    return (f'<geom name="{n}/{name}" type="box" size="{_v((lx / 2, ly / 2, (z1 - z0) / 2))}" '
            f'pos="{_v((*xy, (z0 + z1) / 2))}" {_layer(rgba)}/>')


def _cyl(n: str, name: str, r: float, z0: float, z1: float, rgba: str | None = None, xy=(0.0, 0.0)) -> str:
    return (f'<geom name="{n}/{name}" type="cylinder" size="{_v((r, (z1 - z0) / 2))}" '
            f'pos="{_v((*xy, (z0 + z1) / 2))}" {_layer(rgba)}/>')


def _shell(n: str, pre: str, l: float, w: float, h: float, rgba: str | None = None) -> list[str]:
    """Open-top box shell: four walls and a floor inside them."""
    t, f = min(WALL, 0.2 * min(l, w)), min(PLATE, 0.3 * h)
    return [_box(n, f"{pre}floor", l - 2 * t, w - 2 * t, 0, f, rgba),
            *(_box(n, f"{pre}wall_x{i}", t, w, 0, h, rgba, (s * (l - t) / 2, 0)) for i, s in enumerate((-1, 1))),
            *(_box(n, f"{pre}wall_y{i}", l - 2 * t, t, 0, h, rgba, (0, s * (w - t) / 2)) for i, s in enumerate((-1, 1)))]


def _grid_cyls(n: str, pre: str, slots: list, r: float, z0: float, z1: float, rgba: str) -> list[str]:
    return [_cyl(n, f"{pre}_{s}", r, z0, z1, rgba, (x, y)) for s, x, y in slots] if len(slots) <= MAX_DRAWN_SLOTS else []


def _row_name(r: int) -> str:
    s = ""
    while r >= 0:
        s, r = chr(65 + r % 26) + s, r // 26 - 1
    return s


def _checked(spec: dict) -> tuple[str, float, float, float, dict | None]:
    """Validated (kind, L, W, H, grid); the grid is kept only for grid kinds."""
    sid, kind, size, grid = spec.get("id") or spec.get("name") or "?", spec.get("kind"), spec.get("size_m"), spec.get("grid")
    if kind not in GRID_KINDS + ROUND_KINDS + OTHER_KINDS:
        raise ValueError(f"labware {sid}: unknown kind {kind!r}")
    if (not isinstance(size, (list, tuple)) or len(size) != 3
            or not all(isinstance(x, (int, float)) and math.isfinite(x) and x > 0 for x in size)):
        raise ValueError(f"labware {sid}: size_m must be three positive numbers, got {size!r}")
    l, w, h = (float(x) for x in size)
    if min(l, w, h) < MIN_SIZE or max(l, w, h) > MAX_SIZE:
        raise ValueError(f"labware {sid}: every size_m value must be between {MIN_SIZE:g} m and {MAX_SIZE:g} m, got {size!r}")
    if kind not in GRID_KINDS or not grid:
        return kind, l, w, h, None
    rows, cols, pitch = grid.get("rows"), grid.get("cols"), grid.get("pitch_m")
    if not (isinstance(rows, int) and isinstance(cols, int) and rows >= 1 and cols >= 1
            and isinstance(pitch, (int, float)) and math.isfinite(pitch) and pitch > 0):
        raise ValueError(f"labware {sid}: grid needs rows >= 1, cols >= 1 and pitch_m > 0, got {grid!r}")
    for key in ("hole_diameter_m", "depth_m"):
        x = grid.get(key)
        if x is not None and not (isinstance(x, (int, float)) and math.isfinite(x) and x > 0):
            raise ValueError(f"labware {sid}: grid {key} must be a positive number or null, got {x!r}")
    if (cols - 1) * pitch > l - MIN_SIZE or (rows - 1) * pitch > w - MIN_SIZE:
        raise ValueError(f"labware {sid}: a {rows} x {cols} grid at {pitch:.5g} m pitch does not fit a {l:.5g} x {w:.5g} m footprint")
    return kind, l, w, h, grid


def _slots(grid: dict | None) -> list[tuple[str, float, float]]:
    """(name, x, y) of every slot in row-major order; row A is at the most negative y."""
    if not grid:
        return []
    rows, cols, p = grid["rows"], grid["cols"], grid["pitch_m"]
    return [(f"{_row_name(r)}{c + 1}", (c - (cols - 1) / 2) * p, (r - (rows - 1) / 2) * p) for r in range(rows) for c in range(cols)]


def slot_names(spec: dict) -> list[str]:
    """Names of the grid slots in row-major order: A1, A2, ... (rows are letters, columns are numbers)."""
    return [s for s, _, _ in _slots(_checked(spec)[4])]


def _dividers(n: str, pre: str, l: float, w: float, z0: float, z1: float, grid: dict, th: float, rgba: str | None = None) -> list[str]:
    """Partitions between the slots of a rack or box, inside its walls; none above MAX_DIVIDERS."""
    rows, cols, p, t = grid["rows"], grid["cols"], grid["pitch_m"], min(WALL, 0.2 * min(l, w))
    if rows + cols - 2 > MAX_DIVIDERS:
        return []
    return [*(_box(n, f"{pre}div_x{c}", th, w - 2 * t, z0, z1, rgba, ((c - (cols - 2) / 2) * p, 0)) for c in range(cols - 1)),
            *(_box(n, f"{pre}div_y{r}", l - 2 * t, th, z0, z1, rgba, (0, (r - (rows - 2) / 2) * p)) for r in range(rows - 1))]


def _round_geoms(n: str, kind: str, r: float, h: float) -> list[str]:
    rgba = ROUND_RGBA[kind]
    if kind == "tube":
        return [_cyl(n, "tip", 0.6 * r, 0, 0.08 * h, rgba), _cyl(n, "body", 0.9 * r, 0.08 * h, 0.9 * h, rgba),
                _cyl(n, "cap", r, 0.9 * h, h, CAP), _cyl(n, "col", r, 0, h)]
    if kind == "dish":
        count = min(round(h / DISH_H), 20) if h >= 2 * DISH_H else 1
        each = h / count
        return [*(_cyl(n, f"dish_{i}", 0.96 * r, i * each, (i + 0.6) * each, rgba) for i in range(count)),
                *(_cyl(n, f"lid_{i}", r, (i + 0.6) * each, (i + 1) * each, GLASS) for i in range(count)), _cyl(n, "col", r, 0, h)]
    if kind == "beaker":
        t = min(0.004, 0.1 * h)
        return [_cyl(n, "bottom", r, 0, t, GLASS), _cyl(n, "body", 0.97 * r, t, h - t / 2, rgba), _cyl(n, "rim", r, h - t / 2, h, GLASS),
                _cyl(n, "col", r, 0, h)]
    return [_cyl(n, "body", r, 0, 0.7 * h, rgba), _cyl(n, "neck", 0.45 * r, 0.7 * h, 0.88 * h, rgba), _cyl(n, "cap", 0.55 * r, 0.88 * h, h, CAP),
            _cyl(n, "col", r, 0, 0.7 * h), _cyl(n, "col_neck", 0.55 * r, 0.7 * h, h)]


def _pipette_geoms(n: str, l: float, w: float, h: float) -> list[str]:
    """A single-channel pipette hanging tip-down from the arm of a stand: base plate, post, arm, then the pipette."""
    tb, r, x, xp, tp = min(0.012, 0.08 * h), min(0.22 * min(l, w), 0.05 * h), 0.1 * l, -0.32 * l, 0.1 * l
    at = (x, 0.0)
    return [_box(n, "base", l, w, 0, tb, GREY), _box(n, "post", tp, 0.25 * w, tb, 0.86 * h, GREY, (xp, 0)),
            _box(n, "arm", x - xp, 0.25 * w, 0.80 * h, 0.83 * h, GREY, ((x + xp) / 2, 0)),
            _cyl(n, "tip_end", 0.1 * r, tb + 0.02 * h, 0.13 * h, TIP, at), _cyl(n, "tip", 0.2 * r, 0.13 * h, 0.22 * h, TIP, at),
            _cyl(n, "shaft_0", 0.3 * r, 0.22 * h, 0.36 * h, SHAFT, at), _cyl(n, "shaft_1", 0.5 * r, 0.36 * h, 0.46 * h, SHAFT, at),
            _cyl(n, "shaft_2", 0.75 * r, 0.46 * h, 0.52 * h, SHAFT, at), _cyl(n, "handle", r, 0.52 * h, 0.9 * h, WHITE, at),
            _box(n, "hook", 2.2 * r, r, 0.83 * h, 0.86 * h, WHITE, (x - 1.1 * r, 0)),
            _box(n, "display", 0.3 * r, 1.1 * r, 0.66 * h, 0.76 * h, DARK, (x + 0.9 * r, 0)),
            _cyl(n, "stem", 0.3 * r, 0.9 * h, 0.95 * h, GREY, at), _cyl(n, "button", 0.6 * r, 0.95 * h, h, CAP, at),
            _box(n, "col", l, w, 0, tb), _box(n, "col_column", x + r - xp + tp / 2, 2 * r, tb, h, None, ((x + r + xp - tp / 2) / 2, 0))]


def _instrument_geoms(n: str, l: float, w: float, h: float) -> list[str]:
    """A benchtop machine: case on four feet, darker lid, and a display and two buttons on the front (the -y face)."""
    hf, rf, lid, inset, p = min(0.006, 0.05 * h), min(0.008, 0.08 * min(l, w)), 0.77 * h, 0.02 * min(l, w), min(0.0003, 0.02 * w)
    front = lambda name, x, lx, z0, z1, rgba: _box(n, name, lx, 2 * p, z0, z1, rgba, (x, -w / 2))  # noqa: E731
    return [*(_cyl(n, f"foot_{i}", rf, 0, hf, DARK, (a * (l / 2 - 1.5 * rf), b * (w / 2 - 1.5 * rf)))
              for i, (a, b) in enumerate((a, b) for a in (-1, 1) for b in (-1, 1))),
            _box(n, "body", l, w, hf, lid, CASE), _box(n, "lid", l - 2 * inset, w - 2 * inset, lid, h, GREY),
            front("display", -0.15 * l, 0.4 * l, 0.42 * h, 0.68 * h, DARK),
            front("button_0", 0.2 * l, 0.06 * l, 0.52 * h, 0.52 * h + 0.06 * l, CAP),
            front("button_1", 0.32 * l, 0.06 * l, 0.52 * h, 0.52 * h + 0.06 * l, GO), _box(n, "col", l, w, 0, h)]


def _geoms(n: str, kind: str, l: float, w: float, h: float, grid: dict | None, slots: list) -> list[str]:
    if kind in ROUND_KINDS:
        return _round_geoms(n, kind, min(l, w) / 2, h)
    if kind in OTHER_KINDS:
        return _pipette_geoms(n, l, w, h) if kind == "pipette" else _instrument_geoms(n, l, w, h)
    edge = min(l - (grid["cols"] - 1) * grid["pitch_m"], w - (grid["rows"] - 1) * grid["pitch_m"]) / 2 if grid else 0.0
    spread = 0.48 * grid["pitch_m"] if grid and len(slots) > 1 else edge  # holes never overlap their neighbours or the outline

    def hole(k: float, most: float = 1.0) -> float:
        return min((grid.get("hole_diameter_m") or 2 * k * grid["pitch_m"]) / 2, most, spread, edge)

    if kind == "well_plate":
        depth = min((grid and grid.get("depth_m")) or 0.75 * h, h - 0.0005)
        inset = min(0.002, 0.25 * edge) if grid else min(0.002, 0.1 * min(l, w))
        wells = []
        if grid:
            r = hole(0.38, edge - inset)
            patch = _box(n, "wells", (grid["cols"] - 1) * grid["pitch_m"] + 2 * r, (grid["rows"] - 1) * grid["pitch_m"] + 2 * r, h - depth, h, WELL)
            wells = _grid_cyls(n, "well", slots, r, h - depth, h, WELL) or [patch]
        return [_box(n, "base", l, w, 0, 0.35 * h, WHITE), _box(n, "deck", l - 2 * inset, w - 2 * inset, 0.35 * h, h - EPS if wells else h, WHITE),
                *wells, _box(n, "col", l, w, 0, h)]
    if kind == "tube_rack":
        t = min(PLATE, 0.2 * h)
        posts = [_box(n, f"post_{i}", 2 * WALL, 2 * WALL, t, h - t, WHITE, (a * (l / 2 - WALL), b * (w / 2 - WALL)))
                 for i, (a, b) in enumerate((a, b) for a in (-1, 1) for b in (-1, 1))]
        holes = _grid_cyls(n, "hole", slots, hole(0.45), h - t, h, DARK) if grid else []
        dividers = _dividers(n, "col_", l, w, t, h, grid, max(grid["pitch_m"] - 2 * hole(0.45), 0.001)) if grid else []
        return [_box(n, "floor", l, w, 0, t, WHITE), _box(n, "top", l, w, h - t, h if not holes else h - min(EPS, t / 2), WHITE),
                *posts, *holes, *_shell(n, "col_", l, w, h), *dividers]
    if kind == "tip_box":
        hb = TIP_BOX_FILL * h
        tips = _grid_cyls(n, "tip", slots, hole(0.3, 0.004), hb, h, TIP) if grid else []
        return [_box(n, "base", l, w, 0, 0.9 * hb, WHITE), _box(n, "deck", l, w, 0.9 * hb, hb, GREY if tips else WHITE),
                *(tips or [_box(n, "lid", l, w, hb, h, CLEAR)]), _box(n, "col", l, w, 0, h)]
    f, th = min(PLATE, 0.3 * h), max(grid["pitch_m"] - 2 * hole(0.45), 0.001) if grid else 0.0
    dividers = lambda pre, rgba: _dividers(n, pre, l, w, f, 0.85 * h, grid, th, rgba) if grid else []  # noqa: E731
    return [*_shell(n, "", l, w, h, WHITE), *dividers("", WHITE), *_shell(n, "col_", l, w, h), *dividers("col_", None)]


def labware_mjcf(spec: dict, instance_id: str, pos=(0.0, 0.0, 0.0), quat=(1.0, 0.0, 0.0, 0.0), movable: bool = False) -> str:
    """One piece of labware as a <body> at its pose; the body origin is the centre of its footprint at its base (z = 0)."""
    kind, l, w, h, grid = _checked(spec)
    n, slots = instance_id, _slots(grid)
    parts = []
    if movable:
        r = min(l, w) / 2
        m = min(max(DENSITY[kind] * (math.pi * r * r if kind in ROUND_KINDS else l * w) * h, 0.5 if kind == "instrument" else 0.002), 2.0)
        hm = 0.2 * h if kind == "pipette" else h  # a pipette stand's mass sits in its base: a low box of this height
        inertia = (m * (w * w + hm * hm) / 12, m * (l * l + hm * hm) / 12, m * (l * l + w * w) / 12)
        if kind in ROUND_KINDS:
            inertia = (m * (3 * r * r + h * h) / 12, m * (3 * r * r + h * h) / 12, m * r * r / 2)
        parts += [f'<freejoint name="{n}/free"/>', f'<inertial pos="{_v((0, 0, hm / 2))}" mass="{m:.5g}" diaginertia="{_v(inertia)}"/>']
    parts += _geoms(n, kind, l, w, h, grid, slots)
    points = slots if kind in GRID_KINDS else [("top" if kind in OTHER_KINDS else "opening", 0.0, 0.0)]
    parts += [f'<site name="{n}/{"slot_" + s if kind in GRID_KINDS else s}" pos="{_v((x, y, h))}" size="0.001" rgba="1 0 0 0.5" group="4"/>'
              for s, x, y in points]
    nl = "\n      "
    return f'<body name="{n}" pos="{_v(pos)}" quat="{_v(quat)}">{nl}{nl.join(parts)}\n    </body>'


def standalone_mjcf(pieces: list[tuple[dict, str, tuple]], movable: bool = False, extra: str = "") -> str:
    """A complete <mujoco> model holding the given (spec, instance_id, pos) pieces on a ground plane; for tests and previews.
    ``extra`` is raw MJCF appended to the worldbody."""
    nl = "\n    "
    return f"""<mujoco model="labware">
  <compiler angle="radian" autolimits="true"/>
  <option timestep="0.002" integrator="implicitfast"/>
  <default>
    <geom condim="4" friction="0.7 0.01 0.001"/>
  </default>
  <worldbody>
    <light pos="0 0 1.5" dir="0 0 -1" diffuse="0.9 0.9 0.9"/>
    <geom name="floor" type="plane" size="2 2 0.1" rgba="0.55 0.56 0.58 1"/>
    {nl.join(labware_mjcf(spec, iid, pos, movable=movable) for spec, iid, pos in pieces)}
    {extra}
  </worldbody>
</mujoco>
"""
