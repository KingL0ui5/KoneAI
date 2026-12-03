"""Pipetting cell: a three-axis pipetting head runs the transfers of a ``run_plan/v1`` in MuJoCo.

What is simulated: the head's motion (three slide joints with position actuators) and where the tip end really is when
it aspirates or dispenses. What is not: liquid. Volumes and concentrations are tracked as numbers, and a transfer whose
tip is outside the opening of its well or tube is counted as missed. Nothing collides, and the bench arm from the
studio is not used here.

The scripted controller below is the baseline. Its error grows with speed and with labware that is not exactly where
the controller thinks it is; that gap is what a learned controller would have to close.
"""

from __future__ import annotations

import math

import mujoco
import numpy as np

DT = 0.002
SAFE_Z = 0.075  # travel height of the tip end above the deck, metres
Z_SPEED = 0.15  # m/s
SAMPLE_HZ = 25
PITCH = 0.009  # 96-well grid, also used for the tip rack and the 8-tube strip
# Deck layout, metres. x runs along plate columns, y away from the user; plate rows run towards -y.
TIP_RACK_A1 = (0.030, 0.265)
TUBE_RACK_0 = (0.210, 0.265)
TUBE_PITCH = 0.020
STRIP_D1 = (0.210, 0.205)
PLATE_CORNER = (0.196, 0.175)  # the plate's A1 corner
TRASH = (0.080, 0.110)
# Working height of the tip end and how far off-centre it may be (millimetres) before the transfer counts as missed.
# 2.2 mm: a 5.34 mm well opening (Opentrons definition of the NEST 96-well PCR plate) less a 1 mm tip end.
# 4.5 mm: a 10 mm tube opening (Opentrons definition of the 1.5 mL Eppendorf tube rack) less the same tip.
WORK = {"reaction_plate": (0.003, 2.2), "dilution_strip": (0.004, 2.2), "tube_rack": (0.008, 4.5), "tip_rack": (0.050, 1.0)}

_XML = """<mujoco model="pipette_cell">
  <option timestep="{dt}"/>
  <default><geom contype="0" conaffinity="0"/></default>
  <worldbody>
    <geom name="deck" type="box" size="0.21 0.16 0.004" pos="0.20 0.17 -0.004" rgba="0.9 0.93 0.93 1"/>
    <body name="gx" pos="0 0 0.25" gravcomp="1">
      <joint name="jx" type="slide" axis="1 0 0" range="0 0.42" damping="160"/>
      <geom type="box" size="0.015 0.17 0.012" pos="0 0.17 0" mass="2.0" rgba="0.05 0.13 0.15 1"/>
      <body name="gy" gravcomp="1">
        <joint name="jy" type="slide" axis="0 1 0" range="0 0.34" damping="100"/>
        <geom type="box" size="0.03 0.03 0.03" mass="1.0" rgba="0.05 0.61 0.55 1"/>
        <body name="head" gravcomp="1">
          <joint name="jz" type="slide" axis="0 0 1" range="0 0.16" damping="40"/>
          <geom type="capsule" fromto="0 0 -0.06 0 0 -0.20" size="0.008" mass="0.25" rgba="0.8 0.85 0.85 1"/>
          <geom name="tip" type="capsule" fromto="0 0 -0.20 0 0 -0.2494" size="0.0006" mass="0.01" rgba="0.6 0.8 0.96 1"/>
          <site name="tip_end" pos="0 0 -0.25" size="0.001"/>
        </body>
      </body>
    </body>
  </worldbody>
  <actuator>
    <position name="ax" joint="jx" kp="2000" ctrlrange="0 0.42"/>
    <position name="ay" joint="jy" kp="2000" ctrlrange="0 0.34"/>
    <position name="az" joint="jz" kp="1500" ctrlrange="0 0.16"/>
  </actuator>
</mujoco>"""


def cell_mjcf() -> str:
    return _XML.format(dt=DT)


def position(place: dict, plan: dict) -> tuple[float, float]:
    """Nominal centre of a well, tube or strip position, in deck metres."""
    lab, well = place["labware"], place["well"]
    if lab == "reaction_plate":
        x_mm, y_mm = plan["wells"][well]["xy_mm"]
        return PLATE_CORNER[0] + x_mm / 1000, PLATE_CORNER[1] - y_mm / 1000
    if lab == "dilution_strip":
        return STRIP_D1[0] + PITCH * (int(well[1:]) - 1), STRIP_D1[1]
    tubes = next(l["tubes"] for l in plan["labware"] if l["id"] == "tube_rack")
    return TUBE_RACK_0[0] + TUBE_PITCH * tubes.index(well), TUBE_RACK_0[1]


def tip_position(i: int) -> tuple[float, float]:
    return TIP_RACK_A1[0] + PITCH * (i % 12), TIP_RACK_A1[1] - PITCH * (i // 12)


def layout(plan: dict) -> dict:
    """Where everything is, in millimetres, so a viewer draws exactly what the simulation used."""
    mm = lambda p: [round(p[0] * 1000, 2), round(p[1] * 1000, 2)]  # noqa: E731
    tubes = next(l["tubes"] for l in plan["labware"] if l["id"] == "tube_rack")
    return {"deck_mm": [420, 340],
            "tips": [mm(tip_position(i)) for i in range(96)],
            "tubes": [{"name": t, "xy": mm(position({"labware": "tube_rack", "well": t}, plan))} for t in tubes],
            "strip": [{"name": f"D{i}", "xy": mm(position({"labware": "dilution_strip", "well": f"D{i}"}, plan))} for i in range(1, 9)],
            "plate": {"corner": mm(PLATE_CORNER), "size": plan["plate"]["footprint_mm"],
                      "wells": [{"name": w, "role": info["role"], "xy": mm(position({"labware": "reaction_plate", "well": w}, plan))}
                                for w, info in plan["wells"].items()]},
            "trash": mm(TRASH)}


def run_plan(plan: dict, phases: tuple[str, ...] = ("dilution_series",), speed_mm_s: float = 150.0, labware_offset_mm: tuple[float, float] = (0.0, 0.0),
             settle_s: float = 0.04, repeatability_mm: float = 0.0, systematic_pct: float = 0.0, random_pct: float = 0.0,
             seed: int = 0) -> dict:
    """Run the plan's transfers with the scripted controller and report where the tip really was (``pipetting_run/v1``).

    ``labware_offset_mm`` moves the strip and the plate without telling the controller (a misplaced rack).
    ``repeatability_mm`` is the robot's stated positioning repeatability: each approach lands up to that far from where
    it was sent, in a random direction.
    ``systematic_pct`` and ``random_pct`` are a pipette's volume errors: the serial transfers run high and the diluent
    low by the systematic figure (the worst direction), and every volume gets random noise.
    """
    model = mujoco.MjModel.from_xml_string(cell_mjcf())
    data = mujoco.MjData(model)
    site = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, "tip_end")
    rng = np.random.default_rng(seed)
    speed = min(max(speed_mm_s, 10.0), 1000.0) / 1000
    off = np.array(labware_offset_mm, dtype=float) / 1000
    data.qpos[:] = data.ctrl[:] = [TRASH[0], TRASH[1], SAFE_Z]
    mujoco.mj_forward(model, data)
    traj: list[list[float]] = []
    events: list[dict] = []
    state = {"tip": False, "tips_used": 0, "last_sample": -1.0}

    def step(target):
        data.ctrl[:] = target
        mujoco.mj_step(model, data)
        if data.time - state["last_sample"] >= 1 / SAMPLE_HZ:
            state["last_sample"] = data.time
            p = data.site_xpos[site]
            traj.append([round(data.time, 3), round(p[0] * 1000, 2), round(p[1] * 1000, 2), round(p[2] * 1000, 2), int(state["tip"])])

    def move(to, duration):
        start = data.ctrl.copy()
        n = max(int(duration / DT), 1)
        for i in range(1, n + 1):
            s = i / n
            s = 10 * s**3 - 15 * s**4 + 6 * s**5  # minimum-jerk profile
            step(start + (np.array(to) - start) * s)

    def go(xy, z_work):
        """Travel at the safe height, come down, wait ``settle_s``, and return the tip end's real position."""
        if repeatability_mm:
            r, a = rng.uniform(0, repeatability_mm / 1000), rng.uniform(0, 2 * math.pi)
            xy = (xy[0] + r * math.cos(a), xy[1] + r * math.sin(a))
        dist = math.dist(data.ctrl[:2], xy)
        move([xy[0], xy[1], SAFE_Z], max(dist / speed, 0.12))
        move([xy[0], xy[1], z_work], (SAFE_Z - z_work) / Z_SPEED)
        for _ in range(int(settle_s / DT)):
            step(data.ctrl.copy())
        return data.site_xpos[site].copy()

    def up():
        move([data.ctrl[0], data.ctrl[1], SAFE_Z], (SAFE_Z - data.ctrl[2]) / Z_SPEED)

    def act(kind, step_n, place, true_xy, tol_mm, actual):
        err = float(np.hypot(*(actual[:2] - true_xy)) * 1000)
        events.append({"t": round(data.time, 3), "step": step_n, "kind": kind, "at": place, "xy_error_mm": round(err, 3), "ok": err <= tol_mm})
        return err <= tol_mm

    def new_tip(step_n):
        if state["tip"]:
            go(TRASH, 0.06)
            state["tip"] = False
            events.append({"t": round(data.time, 3), "step": step_n, "kind": "drop_tip", "at": "trash", "xy_error_mm": 0.0, "ok": True})
            up()
        xy = tip_position(state["tips_used"])
        actual = go(xy, WORK["tip_rack"][0])
        state["tip"] = act("pick_tip", step_n, f"tip {state['tips_used'] + 1}", np.array(xy), WORK["tip_rack"][1], actual)
        state["tips_used"] += 1
        up()

    # Liquid as numbers: volume in microlitres and concentration relative to the undiluted standard.
    liquid: dict[str, list[float]] = {}

    def well(place):
        key = f"{place['labware']}:{place['well']}"
        if key not in liquid:
            liquid[key] = [1e6 if place["labware"] == "tube_rack" else 0.0, 1.0 if place["well"] == "standard_stock" else 0.0]
        return liquid[key]

    todo = [s for s in plan["steps"] if s["phase"] in phases]
    for s in todo:
        if s["new_tip"] or not state["tip"]:
            new_tip(s["n"])
        serial = bool(s.get("mix_after"))
        bias = (systematic_pct if serial else -systematic_pct if s["from"]["well"] == "diluent" else 0.0) / 100
        noise = rng.normal(0, random_pct / 100) if random_pct else 0.0
        volume = max(s["volume_ul"] * (1 + bias + noise), 0.0)
        got = 0.0
        for kind, place in (("aspirate", s["from"]), ("dispense", s["to"])):
            z_work, tol = WORK[place["labware"]]
            nominal = np.array(position(place, plan))
            true_xy = nominal + (off if place["labware"] in ("dilution_strip", "reaction_plate") else 0)
            ok = act(kind, s["n"], f"{place['labware']}:{place['well']}", true_xy, tol, go(nominal, z_work))
            src, dst = well(s["from"]), well(s["to"])
            if kind == "aspirate" and ok and state["tip"]:
                got = min(volume, src[0])
                src[0] -= got
                conc = src[1]
            elif kind == "dispense" and ok and got:
                dst[1] = (dst[1] * dst[0] + conc * got) / (dst[0] + got)
                dst[0] += got
            if kind == "dispense" and s.get("mix_after"):
                for _ in range(int(0.3 * s["mix_after"]["cycles"] / DT)):
                    step(data.ctrl.copy())
            up()

    d = plan["dilution_series"]
    standards = []
    for i in range(d["points"]):
        nominal = d["dilution_factor"] ** -i
        sim = liquid.get(f"dilution_strip:D{i + 1}", [0.0, 0.0])[1]
        standards.append({"standard": f"S{i + 1}", "nominal": nominal, "simulated": sim,
                          "error_pct": round((sim / nominal - 1) * 100, 2), "cq_shift_cycles": round(-math.log2(sim / nominal), 3) if sim > 0 else None})
    transfers = [e for e in events if e["kind"] in ("aspirate", "dispense")]
    errs = [e["xy_error_mm"] for e in transfers] or [0.0]
    return {
        "schema": "pipetting_run/v1", "protocol_id": plan.get("protocol_id"), "controller": "scripted_min_jerk", "phases": list(phases),
        "params": {"speed_mm_s": round(speed * 1000, 1), "labware_offset_mm": list(labware_offset_mm), "settle_s": settle_s,
                   "repeatability_mm": repeatability_mm, "systematic_pct": systematic_pct, "random_pct": random_pct, "seed": seed},
        "duration_s": round(data.time, 2), "steps_run": len(todo), "tips_used": state["tips_used"],
        "metrics": {"transfer_points": len(transfers), "missed": sum(1 for e in transfers if not e["ok"]),
                    "mean_xy_error_mm": round(float(np.mean(errs)), 3), "max_xy_error_mm": round(float(np.max(errs)), 3)},
        "standards": standards, "events": events, "trajectory": traj, "trajectory_columns": ["t_s", "x_mm", "y_mm", "z_mm", "has_tip"],
        "layout": layout(plan),
        "notes": ["MuJoCo simulates the head's motion only. Liquid is tracked as numbers; nothing collides.",
                  "A transfer is missed when the tip end is further from the true centre than the opening allows.",
                  "Volume errors, when set, are applied in the worst direction. This is a model, not a measurement."],
    }
