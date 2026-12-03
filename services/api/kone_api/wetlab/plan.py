"""``protocol/v1`` -> ``run_plan/v1``: the plate map and every pipetting move. Plain code, no AI and no web.

The robot demo is the standard-curve dilution series, because that is where a pipetting error grows: each step
passes its error on to the next one.
"""

from __future__ import annotations

import math

ROWS = "ABCDEFGH"
# Standard 96-well microplate geometry, in millimetres from the plate's A1 corner.
PLATE = {"format": 96, "rows": 8, "cols": 12, "pitch_mm": 9.0, "a1_offset_mm": [14.38, 11.24], "footprint_mm": [127.76, 85.48],
         "standard": "ANSI/SLAS 1-2004 (footprint) and 4-2004 (well positions)"}
# Used only where the source does not state a value. Every use is listed in plan["assumptions"].
DEFAULTS = {"reaction_volume_ul": 20.0, "template_volume_ul": 2.0, "points": 5, "dilution_factor": 10.0, "replicates": 3}
DILUTION_WELL_UL = 100.0  # volume made at each dilution point
UNKNOWN_SAMPLES = 2


def well_xy_mm(well: str) -> list[float]:
    """Centre of a well, millimetres from the plate's A1 corner (x along the columns, y along the rows)."""
    row, col = ROWS.index(well[0]), int(well[1:]) - 1
    return [round(PLATE["a1_offset_mm"][0] + PLATE["pitch_mm"] * col, 2), round(PLATE["a1_offset_mm"][1] + PLATE["pitch_mm"] * row, 2)]


def _num(value, default, assumptions: list[str], what: str, unit: str = "", lo: float = 0.0, hi: float = 1e9):
    if isinstance(value, (int, float)) and lo < value <= hi:
        return value
    assumptions.append(f"{what}: {default:g}{unit} (our default; the source does not state it)")
    return default


def make_plan(protocol: dict) -> dict:
    """Plate map, labware and the ordered list of transfers for one qPCR plate with a standard curve."""
    assumptions: list[str] = []
    curve = protocol.get("standard_curve") or {}
    rv = _num(protocol.get("reaction_volume_ul"), DEFAULTS["reaction_volume_ul"], assumptions, "Reaction volume", " µL", hi=200)
    tv = _num(protocol.get("template_volume_ul"), DEFAULTS["template_volume_ul"], assumptions, "Template volume per well", " µL", hi=rv - 1)
    points = int(_num(curve.get("points"), DEFAULTS["points"], assumptions, "Standard curve points", hi=7))
    factor = float(_num(curve.get("dilution_factor"), DEFAULTS["dilution_factor"], assumptions, "Dilution factor", "-fold", lo=1.0, hi=1000))
    reps = int(_num(protocol.get("replicates"), DEFAULTS["replicates"], assumptions, "Replicates per sample", hi=4))
    points = max(2, points)
    assumptions.append(f"{UNKNOWN_SAMPLES} unknown samples and one no-template control are placed on the plate for the demo.")
    transfer = round(DILUTION_WELL_UL / factor, 2)
    diluent = round(DILUTION_WELL_UL - transfer, 2)
    mix_ul = round(rv - tv, 2)

    wells: dict[str, dict] = {}
    for i in range(points):
        for r in range(reps):
            wells[f"{ROWS[i]}{r + 1}"] = {"role": "standard", "sample": f"S{i + 1}", "relative_concentration": factor ** -i}
    for r in range(reps):
        wells[f"{ROWS[points]}{r + 1}"] = {"role": "no_template_control", "sample": "NTC", "relative_concentration": 0.0}
    for u in range(UNKNOWN_SAMPLES):
        for r in range(reps):
            wells[f"{ROWS[u]}{r + 6}"] = {"role": "unknown", "sample": f"U{u + 1}", "relative_concentration": None}
    for name, w in wells.items():
        w["xy_mm"] = well_xy_mm(name)

    steps: list[dict] = []

    def move(phase, volume, src, dst, new_tip, mix=None, note=""):
        steps.append({"n": len(steps) + 1, "phase": phase, "action": "transfer", "volume_ul": volume, "from": src, "to": dst,
                      "new_tip": new_tip, **({"mix_after": mix} if mix else {}), **({"note": note} if note else {})})

    tube = lambda t: {"labware": "tube_rack", "well": t}  # noqa: E731
    strip = lambda i: {"labware": "dilution_strip", "well": f"D{i}"}  # noqa: E731
    plate = lambda w: {"labware": "reaction_plate", "well": w}  # noqa: E731

    move("dilution_series", DILUTION_WELL_UL, tube("standard_stock"), strip(1), True, note="S1 is the undiluted standard")
    for i in range(2, points + 1):
        move("dilution_series", diluent, tube("diluent"), strip(i), i == 2, note="same tip: clean diluent into empty tubes")
    for i in range(1, points):
        move("dilution_series", transfer, strip(i), strip(i + 1), True, mix={"cycles": 5, "volume_ul": round(DILUTION_WELL_UL / 2, 1)},
             note=f"S{i} -> S{i + 1}, {factor:g}-fold")
    for n, w in enumerate(wells):
        move("master_mix", mix_ul, tube("master_mix"), plate(w), n == 0, note="same tip: master mix into empty wells" if n == 0 else "")
    for w, info in wells.items():
        src = strip(int(info["sample"][1:])) if info["role"] == "standard" else tube("diluent" if info["role"] == "no_template_control"
                                                                                  else f"sample_{info['sample'][1:]}")
        move("template", tv, src, plate(w), True)

    volumes = sorted({s["volume_ul"] for s in steps})
    tips = sum(1 for s in steps if s["new_tip"])
    n_wells = len(wells)
    plan = {
        "schema": "run_plan/v1", "protocol_id": protocol.get("protocol_id"), "plate": PLATE,
        "reaction": {"total_volume_ul": rv, "master_mix_volume_ul": mix_ul, "template_volume_ul": tv,
                     "master_mix_to_prepare_ul": round(mix_ul * n_wells * 1.1, 1), "excess": "10% extra for pipetting loss"},
        "dilution_series": {"points": points, "dilution_factor": factor, "transfer_ul": transfer, "diluent_ul": diluent,
                            "volume_per_point_ul": DILUTION_WELL_UL, "relative_concentrations": [factor ** -i for i in range(points)]},
        "labware": [
            {"id": "reaction_plate", "kind": "96-well qPCR plate", "wells_used": n_wells},
            {"id": "dilution_strip", "kind": "8-tube PCR strip (9 mm pitch)", "wells_used": points},
            {"id": "tube_rack", "kind": "1.5 mL tube rack", "tubes": ["master_mix", "diluent", "standard_stock"] + [f"sample_{u + 1}" for u in range(UNKNOWN_SAMPLES)]},
            {"id": "tip_rack", "kind": "filter tips", "tips_used": tips},
        ],
        "wells": wells, "steps": steps,
        "totals": {"transfers": len(steps), "tips": tips, "wells": n_wells, "volumes_ul": volumes,
                   "smallest_volume_ul": volumes[0], "largest_volume_ul": volumes[-1]},
        "robot_demo": {"phase": "dilution_series", "steps": [s["n"] for s in steps if s["phase"] == "dilution_series"],
                       "why": "Errors in a dilution series add up from one step to the next, so this is where accuracy matters most."},
        "assumptions": assumptions,
    }
    plan["requirements"] = requirements(plan, protocol)
    return plan


def requirements(plan: dict, protocol: dict) -> dict:
    """What the hardware must be able to do for this plan. The shortlist is checked against these numbers."""
    t = plan["totals"]
    return {"smallest_volume_ul": t["smallest_volume_ul"], "largest_volume_ul": t["largest_volume_ul"], "plate_format": 96,
            "wells_used": t["wells"], "reaction_volume_ul": plan["reaction"]["total_volume_ul"], "tips": t["tips"],
            "transfers": t["transfers"], "dilution_transfer_ul": plan["dilution_series"]["transfer_ul"], "chemistry": protocol.get("chemistry") or "not stated",
            "well_pitch_mm": PLATE["pitch_mm"]}


def dilution_error(points: int, factor: float, transfer_error_pct: float, diluent_error_pct: float | None = None) -> list[dict]:
    """Worst-case concentration error at each standard if every transfer is off by the pipette's stated systematic
    error. A model calculated from the maker's stated figure, not a measurement. Cq shift assumes 100% PCR efficiency."""
    et = abs(transfer_error_pct) / 100
    ed = abs(diluent_error_pct if diluent_error_pct is not None else transfer_error_pct) / 100
    vt = DILUTION_WELL_UL / factor
    vd = DILUTION_WELL_UL - vt
    nominal = vt / (vt + vd)
    worst = vt * (1 + et) / (vt * (1 + et) + vd * (1 - ed))
    out = []
    for i in range(points):
        ratio = (worst / nominal) ** i
        out.append({"standard": f"S{i + 1}", "concentration_error_pct": round((ratio - 1) * 100, 2), "cq_shift_cycles": round(-math.log2(ratio), 3)})
    return out
