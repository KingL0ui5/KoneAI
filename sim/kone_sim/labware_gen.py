"""labware_spec/v1 -> MJCF labware built only from primitives (boxes, cylinders) and sites; no mesh files.

Pure Python (no MuJoCo import) so the backend can import it. Units are SI, z is up, quaternions are [w, x, y, z].
Each piece has two layers: visible geoms that never collide (group 1) and a few invisible collision primitives
(group 3). Every grid slot gets a site, but the per-slot cylinders (wells, rack holes, tip stubs) are drawn only
when rows * cols <= MAX_DRAWN_SLOTS (400, so a 384-well plate is still drawn); above that (1536-well plates) only the
top face is drawn.
"""

from __future__ import annotations

import math

GRID_KINDS = ("well_plate", "tube_rack", "tip_box", "box")
ROUND_KINDS = ("tube", "dish", "beaker", "bottle")
MAX_DRAWN_SLOTS = 400
WALL = 0.003  # wall of racks and boxes
PLATE = 0.004  # floor and top plate of racks and boxes
TIP_BOX_FILL = 0.6  # share of a tip box's height that is solid; the tips stand above it
WHITE, CLEAR, WELL, DARK, TIP = "0.93 0.94 0.95 1", "0.80 0.90 0.95 0.35", "0.55 0.78 0.88 0.6", "0.12 0.13 0.15 1", "0.85 0.87 0.90 1"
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
    """Validated (kind, L, W, H, grid); the grid is dropped for round kinds."""
    sid, kind, size, grid = spec.get("id") or spec.get("name") or "?", spec.get("kind"), spec.get("size_m"), spec.get("grid")
    if kind not in GRID_KINDS + ROUND_KINDS:
        raise ValueError(f"labware {sid}: unknown kind {kind!r}")
    if (not isinstance(size, (list, tuple)) or len(size) != 3
            or not all(isinstance(x, (int, float)) and math.isfinite(x) and x > 0 for x in size)):
        raise ValueError(f"labware {sid}: size_m must be three positive numbers, got {size!r}")
    l, w, h = (float(x) for x in size)
    if kind in ROUND_KINDS or not grid:
        return kind, l, w, h, None
    rows, cols, pitch = grid.get("rows"), grid.get("cols"), grid.get("pitch_m")
    if not (isinstance(rows, int) and isinstance(cols, int) and rows >= 1 and cols >= 1
            and isinstance(pitch, (int, float)) and math.isfinite(pitch) and pitch > 0):
        raise ValueError(f"labware {sid}: grid needs rows >= 1, cols >= 1 and pitch_m > 0, got {grid!r}")
    if (cols - 1) * pitch >= l or (rows - 1) * pitch >= w:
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


def _geoms(n: str, kind: str, l: float, w: float, h: float, grid: dict | None, slots: list) -> list[str]:
    hole = lambda k: (grid.get("hole_diameter_m") or 2 * k * grid["pitch_m"]) / 2  # noqa: E731
    edge = min(l - (grid["cols"] - 1) * grid["pitch_m"], w - (grid["rows"] - 1) * grid["pitch_m"]) / 2 if grid else 0.0
    if kind == "well_plate":
        depth = min((grid and grid.get("depth_m")) or 0.75 * h, h - 0.0005)
        wells = _grid_cyls(n, "well", slots, min(hole(0.38), edge), h - depth, h, WELL) if grid else []
        return [_box(n, "base", l, w, 0, h - depth, WHITE), _box(n, "deck", l, w, h - depth, h, CLEAR), *wells, _box(n, "col", l, w, 0, h)]
    if kind == "tube_rack":
        t, eps = min(PLATE, 0.2 * h), 0.0002
        posts = [_box(n, f"post_{i}", 2 * WALL, 2 * WALL, t, h - t, WHITE, (a * (l / 2 - WALL), b * (w / 2 - WALL)))
                 for i, (a, b) in enumerate((a, b) for a in (-1, 1) for b in (-1, 1))]
        holes = _grid_cyls(n, "hole", slots, min(hole(0.4), edge), h - t, h, DARK) if grid else []
        return [_box(n, "floor", l, w, 0, t, WHITE), _box(n, "top", l, w, h - t, h if not holes else h - eps, WHITE),
                *posts, *holes, *_shell(n, "col_", l, w, h)]
    if kind == "tip_box":
        hb = TIP_BOX_FILL * h
        tips = _grid_cyls(n, "tip", slots, min(0.3 * grid["pitch_m"], 0.003, edge), hb, h, TIP) if grid else []
        return [_box(n, "base", l, w, 0, hb, WHITE), *(tips or [_box(n, "lid", l, w, hb, h, CLEAR)]), _box(n, "col", l, w, 0, hb)]
    if kind == "box":
        return _shell(n, "", l, w, h, WHITE) + _shell(n, "col_", l, w, h)
    r, rgba = l / 2, ROUND_RGBA[kind]
    body = [_cyl(n, "body", r, 0, 0.75 * h, rgba), _cyl(n, "neck", 0.4 * r, 0.75 * h, h, rgba)] if kind == "bottle" else [_cyl(n, "body", r, 0, h, rgba)]
    return [*body, _cyl(n, "col", r, 0, h)]


def labware_mjcf(spec: dict, instance_id: str, pos=(0.0, 0.0, 0.0), quat=(1.0, 0.0, 0.0, 0.0), movable: bool = False) -> str:
    """One piece of labware as a <body> at its pose; the body origin is the centre of its footprint at its base (z = 0)."""
    kind, l, w, h, grid = _checked(spec)
    n, slots = instance_id, _slots(grid)
    parts = []
    if movable:
        m = min(max(0.1 * l * w * h * 1000.0, 0.005), 2.0)
        inertia = (m * (w * w + h * h) / 12, m * (l * l + h * h) / 12, m * (l * l + w * w) / 12)
        parts += [f'<freejoint name="{n}/free"/>', f'<inertial pos="{_v((0, 0, h / 2))}" mass="{m:.5g}" diaginertia="{_v(inertia)}"/>']
    parts += _geoms(n, kind, l, w, h, grid, slots)
    points = slots if kind in GRID_KINDS else [("opening", 0.0, 0.0)]
    parts += [f'<site name="{n}/{s if kind in ROUND_KINDS else "slot_" + s}" pos="{_v((x, y, h))}" size="0.001" rgba="1 0 0 0.5" group="4"/>'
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
