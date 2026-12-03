"""Brief -> scene/v1 generator and the single scene compiler ``scene_to_mjcf``.

Shared by the backend, the sim server and training. MuJoCo is imported only inside the two functions that load a
Menagerie arm (``arm_info``, ``scene_model``); everything else is pure Python.
Units are SI, z is up, quaternions are [w, x, y, z].
"""

from __future__ import annotations

import copy
import functools
import hashlib
import math
from pathlib import Path
from typing import Any

from kone_sim.robots import SO101, robot_spec

TABLE_Z = 0.75
G = 9.81

# Values copied from MuJoCo Menagerie robotstudio_so101/so101.xml (class "sts3215"), which cites LeRobot's
# position gains. Not bench-measured by us.
ACTUATOR = {"kp": 998.22, "kv": 2.731, "force": 2.94, "damping": 0.60, "frictionloss": 0.052, "armature": 0.028}

# Menagerie SO-101: shoulder_lift -> elbow_flex = 0.1126 m, elbow_flex -> wrist_flex = 0.1349 m.
ARM_ASSET: dict[str, Any] = {
    "schema": "asset/v1",
    "asset_id": "arm_so101_class",
    "category": "robot_arm",
    "mjcf_template": "kone_sim.scene:robot_mjcf",
    "base_model": "mujoco_menagerie/robotstudio_so101",
    "params": {
        "upper_arm_length": {"value": 0.11, "options": [0.11, 0.15, 0.19], "unit": "m"},
        "forearm_length": {"value": 0.13, "options": [0.13, 0.17, 0.21], "unit": "m"},
    },
    "fixed": {"actuator_model": "sts3215_v1", "camera": "cam_usb_generic", "controller": "controller_generic"},
    "printed_parts": [
        {"part": "upper_arm_link", "stl_template": None, "length_param": "upper_arm_length"},
        {"part": "forearm_link", "stl_template": None, "length_param": "forearm_length"},
    ],
    "spec": {
        "payload": {"value": 0.5, "unit": "kg", "confidence": "vendor page, unverified",
                    "source_url": "https://www.roboticscenter.ai/en/hardware/so-101/specs", "retrieved_at": None}
    },
}

JOINT_RANGE = {"shoulder_pan": (-3.1, 3.1), "shoulder_lift": (-1.75, 1.75), "elbow_flex": (-1.7, 1.7),
               "wrist_flex": (-1.75, 1.75), "wrist_roll": (-2.8, 2.8), "gripper": (-0.1, 1.2)}
SHOULDER_H = 0.10  # base -> shoulder_lift axis
TOOL_LEN = 0.14  # wrist_flex axis -> tool centre point
ITEM_MIN, ITEM_MAX = 0.02, 0.15
LINK_MASS_PER_M = 0.45  # printed link + share of servo, rough estimate
SERVO_MASS = 0.055

TOTE = {"pos": [0.10, 0.20], "size": [0.20, 0.16], "wall": 0.03}
CARTON = {"pos": [0.10, -0.20], "size": [0.22, 0.18], "wall": 0.08}

# The part of the table top where loose objects may be put (live drags and saved layouts are kept inside it).
LAYOUT_LO, LAYOUT_HI = (-0.3, -0.42), (0.8, 0.42)
# The same for any layout, stored in the scene as ``workspace``: that area plus the height of the surface.
WORKSPACE = {"surface_z": TABLE_Z, "min": list(LAYOUT_LO), "max": list(LAYOUT_HI)}
# Mobile picker layout: tote and carton on two low benches either side of the robot. A table-height top is
# above the TidyBot arm's top-down reach, so the benches are 0.5 m high.
BENCH_Z, BENCH_Y = 0.5, 1.2
VIEW_ONLY_STAND_X = -1.2  # view-only robots stand this far in front of the table, facing it

COLOURS = ["0.90 0.45 0.20 1", "0.25 0.60 0.90 1", "0.35 0.75 0.40 1", "0.80 0.35 0.75 1", "0.90 0.80 0.25 1"]


DEFAULT_ROBOT = "robotstudio_so101"
MENAGERIE = Path(__file__).resolve().parents[1] / "assets" / "menagerie"  # filled by scripts/fetch_menagerie.py
# MuJoCo Menagerie arms the station can run in place of the built-in arm. ``ee`` is the tool frame (a site or a
# body) whose z axis runs along the tool, ``tool`` the distance from it to the tool point, ``base`` where the arm
# stands relative to the scene's robot base (larger arms sit further back so the tote and carton are in easy
# reach), ``reach`` the horizontal distances from its base it is sent to.
ARMS: dict[str, dict[str, Any]] = {
    "franka_emika_panda": {"xml": "panda.xml", "ee": ("body", "hand"), "tool": 0.105, "base": (-0.30, 0.0), "reach": (0.30, 0.72)},
    "universal_robots_ur5e": {"xml": "ur5e.xml", "ee": ("site", "attachment_site"), "tool": 0.03, "base": (-0.30, 0.0), "reach": (0.30, 0.75)},
    # Gen3 loads and draws, but the controller does not complete the task with it yet (it runs into joint limits),
    # so it is not offered: ``ready`` False keeps it out of supported_robots().
    "kinova_gen3": {"xml": "gen3.xml", "ee": ("site", "pinch_site"), "tool": 0.0, "base": (-0.30, 0.0), "reach": (0.30, 0.75), "ready": False},
    "ufactory_lite6": {"xml": "lite6_gripper_wide.xml", "ee": ("site", "end_effector"), "tool": 0.0, "base": (-0.12, 0.0), "reach": (0.16, 0.40)},
}


def robot_model(scene: dict) -> str:
    """Which arm the scene uses: ``scene.robot.model`` when it names a Menagerie arm, else the built-in one."""
    m = scene["robot"].get("model")
    return m if m in ARMS else DEFAULT_ROBOT


def supported_robots() -> list[str]:
    """The built-in arm plus every Menagerie arm that completes the task and whose model files are on disk."""
    return [DEFAULT_ROBOT] + [a for a, c in ARMS.items() if c.get("ready", True) and (MENAGERIE / a / c["xml"]).is_file()]


def arm_base(scene: dict) -> list[float]:
    """World position of the arm's base."""
    pos = list(scene["robot"]["base_pose"]["pos"])
    dx, dy = ARMS.get(robot_model(scene), {}).get("base", (0.0, 0.0))
    return [pos[0] + dx, pos[1] + dy, pos[2]]


@functools.lru_cache
def arm_info(arm: str) -> dict:
    """Facts read from the arm's own Menagerie model: the body that carries the tool, and its ``home`` pose."""
    import mujoco
    import numpy as np

    cfg = ARMS[arm]
    m = mujoco.MjModel.from_xml_path(str(MENAGERIE / arm / cfg["xml"]))
    kind, name = cfg["ee"]
    body = m.site_bodyid[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, name)] if kind == "site" else mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, name)
    key = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_KEY, "home")
    qpos = m.key_qpos[key] if key >= 0 else m.qpos0
    home = {mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_JOINT, j): float(qpos[m.jnt_qposadr[j]]) for j in range(m.njnt)}
    ctrl = [float(x) for x in (m.key_ctrl[key] if key >= 0 else np.zeros(m.nu))]
    return {"ee_body": mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_BODY, body), "home": home, "ctrl": ctrl}


def scene_model(scene: dict) -> mujoco.MjModel:
    """The compiled model for a scene: the station, with either the built-in arm or a Menagerie arm attached."""
    import mujoco

    arm = robot_model(scene)
    if arm == DEFAULT_ROBOT:
        return mujoco.MjModel.from_xml_string(scene_to_mjcf(scene))
    rn = scene["robot"]["instance_id"]
    spec = mujoco.MjSpec.from_string(scene_to_mjcf(scene, robot=False))
    child = mujoco.MjSpec.from_file(str(MENAGERIE / arm / ARMS[arm]["xml"]))
    for key in list(child.keys):  # the arm's keyframes do not fit the combined model; arm_info() reads them instead
        child.delete(key)
    frame = spec.worldbody.add_frame(pos=arm_base(scene), quat=scene["robot"]["base_pose"]["quat"])
    spec.attach(child, prefix=f"{rn}/", frame=frame)
    for o in scene["objects"]:
        if o["asset_id"].startswith("item_"):
            eq = spec.add_equality()
            eq.name, eq.type, eq.objtype = f"grasp/{o['instance_id']}", mujoco.mjtEq.mjEQ_WELD, mujoco.mjtObj.mjOBJ_BODY
            eq.name1, eq.name2, eq.active = f"{rn}/{arm_info(arm)['ee_body']}", o["instance_id"], False
            eq.solref = [0.004, 1]
    return spec.compile()


def max_reach(params: dict) -> float:
    """Horizontal reach of the tool point with the tool pointing straight down at table height."""
    l = params["upper_arm_length"] + params["forearm_length"] - 0.01
    dz = 0.04 + TOOL_LEN - SHOULDER_H
    return math.sqrt(max(l * l - dz * dz, 0.0))


def arm_ik(l1: float, l2: float, x: float, y: float, z: float) -> tuple[float, float, float, float]:
    """Analytic IK for a tool point at (x, y, z) in the base frame with the tool pointing straight down.
    Returns shoulder_pan, shoulder_lift, elbow_flex, wrist_flex. Points beyond reach are pulled onto the reach sphere."""
    r, wz = math.hypot(x, y), z + TOOL_LEN - SHOULDER_H
    d = math.hypot(r, wz)
    dmax = l1 + l2 - 0.004
    if d > dmax:
        r, wz, d = r * dmax / d, wz * dmax / d, dmax
    d = max(d, abs(l1 - l2) + 0.01)
    alpha = math.atan2(wz, r) + math.acos(min(1.0, max(-1.0, (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d))))
    beta = math.atan2(wz - l1 * math.sin(alpha), r - l1 * math.cos(alpha))
    q1, phi = math.pi / 2 - alpha, -beta
    return math.atan2(y, x), q1, phi - q1, math.pi / 2 - phi


def arm_feasible(l1: float, l2: float, x: float, y: float, z: float, margin: float = 0.05) -> bool:
    """True if the tool can be at the point, pointing down, inside reach and every joint range."""
    if math.hypot(math.hypot(x, y), z + TOOL_LEN - SHOULDER_H) > l1 + l2 - 0.012:
        return False
    return all(lo + margin < q < hi - margin for q, (lo, hi) in zip(arm_ik(l1, l2, x, y, z), JOINT_RANGE.values()))


def choose_params(points: list[tuple[float, float, float]]) -> tuple[dict, str]:
    """Shortest preset pair whose joints can put the tool on every given point (base frame). Whether it can carry
    the items is not estimated here: the validation suite tests that in physics, with the servo's torque limit."""
    fits = [{"upper_arm_length": u, "forearm_length": f}
            for u in ARM_ASSET["params"]["upper_arm_length"]["options"]
            for f in ARM_ASSET["params"]["forearm_length"]["options"]
            if all(arm_feasible(u, f, *p) for p in points)]
    if not fits:
        return ({"upper_arm_length": 0.19, "forearm_length": 0.21},
                "longest arm: the shorter presets cannot reach every corner of the tote and carton with the tool pointing down")
    best = min(fits, key=lambda p: (round(p["upper_arm_length"] + p["forearm_length"], 3), p["forearm_length"]))
    return best, "shortest arm whose joints can reach every corner of the tote and the carton"


def check_item(item: dict, payload_kg: float = 0.5) -> dict:
    """Envelope check; returns the item with accepted / reject_reason filled in."""
    item = dict(item)
    size = item["size_m"]
    reason = None
    if max(size) > ITEM_MAX + 1e-9:
        reason = f"larger than the {ITEM_MAX * 100:.0f} cm item limit"
    elif max(size) < ITEM_MIN:
        reason = f"smaller than the {ITEM_MIN * 100:.0f} cm item limit"
    elif item.get("mass_kg", 0) > payload_kg:
        reason = f"heavier than the {payload_kg * 1000:.0f} g payload"
    item["accepted"] = reason is None
    if reason:
        item["reject_reason"] = reason
    else:
        item.pop("reject_reason", None)
    return item


def _station(table: list[dict], tote: list[float], carton: list[float]) -> list[dict]:
    q = [1, 0, 0, 0]
    return table + [
        {"instance_id": "tote_0", "asset_id": "tote_small", "pose": {"pos": tote, "quat": q},
         "params": {"size": TOTE["size"], "wall": TOTE["wall"], "fiducial_id": 3}},
        {"instance_id": "carton_0", "asset_id": "shipping_carton", "pose": {"pos": carton, "quat": q},
         "params": {"size": CARTON["size"], "wall": CARTON["wall"], "fiducial_id": 7, "mass": 0.25}},
    ]


def _table(instance_id: str, pos: list[float], size: list[float], height: float) -> dict:
    return {"instance_id": instance_id, "asset_id": "table_120x60", "pose": {"pos": pos, "quat": [1, 0, 0, 0]},
            "params": {"size": size, "height": height}}


def brief_to_scene(brief: dict, scene_id: str = "scene_demo", revision: int = 1, robot: str | None = None) -> dict:
    """The station for a brief. ``robot`` is an asset id from ``robots.ROBOTS`` (default: the SO-101-class arm);
    the layout follows the robot's role."""
    spec = robot_spec(robot)
    items = [check_item(i) for i in brief["items"]]
    accepted = [i for i in items if i["accepted"]]
    tote, carton, workspace = [*TOTE["pos"], TABLE_Z], [*CARTON["pos"], TABLE_Z], WORKSPACE
    table = [_table("table_0", [0.25, 0, 0], [1.2, 0.9], TABLE_Z)]
    if spec.asset_id == SO101:
        points = [(TOTE["pos"][0] + a * (TOTE["size"][0] / 2 - 0.03), TOTE["pos"][1] + b * (TOTE["size"][1] / 2 - 0.03), z)
                  for a in (-1, 1) for b in (-1, 1) for z in (0.012, 0.16)]
        points += [(*CARTON["pos"], z) for z in (0.03, 0.12)]
        params, why = choose_params(points)
        base_pose = {"pos": [0, 0, TABLE_Z], "quat": [1, 0, 0, 0]}
    elif spec.role == "mobile_picker":
        params, why = {}, spec.note
        table = [_table("table_0", [0, BENCH_Y, 0], [1.2, 0.6], BENCH_Z), _table("table_1", [0, -BENCH_Y, 0], [1.2, 0.6], BENCH_Z)]
        tote, carton = [0, BENCH_Y, BENCH_Z], [0, -BENCH_Y, BENCH_Z]
        # Up to the middle of each bench: further back the base would have to drive its arm into the bench edge.
        workspace = {"surface_z": BENCH_Z, "min": [-0.5, -BENCH_Y - 0.05], "max": [0.5, BENCH_Y + 0.05]}
        base_pose = {"pos": [0, 0, 0], "quat": [1, 0, 0, 0]}
    else:
        params, why = {}, spec.note
        base_pose = {"pos": [VIEW_ONLY_STAND_X, 0, 0], "quat": [1, 0, 0, 0]}
    objects = _station(table, tote, carton)
    for n, it in enumerate(accepted):
        objects.append(item_object(it, n, tote))
    area = float(brief.get("floor_area_m2", 500))
    w = math.sqrt(area * 1.6)
    return {
        "schema": "scene/v1", "scene_id": scene_id, "revision": revision,
        "robot": {"instance_id": "robot_0", "asset_id": spec.asset_id, "params": params, "params_reason": why, "base_pose": base_pose},
        "objects": objects,
        "workspace": workspace,
        "zones": [{"zone_id": "shipping_carton", "pos": carton, "size": [*CARTON["size"], CARTON["wall"]],
                   "fiducial_id": 7, "attached_to": "carton_0"}],
        "task": {"template_id": brief.get("task", {}).get("template_id", "pick_place_v1"),
                 "params": {"pick_objects": [o["instance_id"] for o in objects if o["asset_id"].startswith("item_")],
                            "place_zone": "shipping_carton"}},
        "scenery": {"floor_size_m": [round(w, 1), round(area / w, 1)], "aisles": int(brief.get("aisles", 6)),
                    "shelf_rows_per_aisle": int(brief.get("shelf_rows_per_aisle", 2)), "station_pos": [0, 0, 0]},
        "items": items,
    }


def item_object(item: dict, n: int, tote: list[float] | None = None) -> dict:
    """One accepted brief item as a scene object, dropped into the tote (``tote`` is the tote's position)."""
    h = item["size_m"][2]
    tx, ty, tz = tote or [*TOTE["pos"], TABLE_Z]
    return {"instance_id": f"part_{n}", "asset_id": f"item_{item['item_id']}",
            "pose": {"pos": [tx + 0.02 * ((n % 3) - 1), ty + 0.015 * ((n % 2) * 2 - 1),
                             tz + 0.02 + h / 2 + 0.07 * n], "quat": [1, 0, 0, 0]},
            "params": {"shape": item["shape"], "size": item["size_m"], "mass": item["mass_kg"],
                       "rgba": COLOURS[n % len(COLOURS)]}}


def apply_layout(scene: dict, poses: dict) -> dict:
    """Copy of the scene with its loose objects (the items and the shipping carton) put where the customer left them.
    Poses for anything else are ignored. Positions are kept inside the scene's workspace; the carton stays upright
    on its surface."""
    scene = copy.deepcopy(scene)
    ws = scene.get("workspace", WORKSPACE)
    lo, hi, surface = ws["min"], ws["max"], ws["surface_z"]
    for o in scene["objects"]:
        pose, aid = poses.get(o["instance_id"]), o["asset_id"]
        if pose is None or not aid.startswith(("item_", "shipping_carton")):
            continue
        pos, quat = [float(x) for x in pose["pos"]], [float(x) for x in pose["quat"]]
        norm = math.sqrt(sum(q * q for q in quat))
        if len(pos) != 3 or len(quat) != 4 or not all(math.isfinite(x) for x in pos + quat) or norm < 1e-6:
            raise ValueError(f"bad pose for {o['instance_id']}")
        quat = [q / norm for q in quat]
        pos = [min(max(pos[0], lo[0]), hi[0]), min(max(pos[1], lo[1]), hi[1]), min(max(pos[2], surface), surface + 0.4)]
        if aid.startswith("shipping_carton"):
            w, x, y, z = quat
            yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
            pos[2], quat = surface, [math.cos(yaw / 2), 0.0, 0.0, math.sin(yaw / 2)]
            for zone in scene["zones"]:
                if zone.get("attached_to") == o["instance_id"]:
                    zone["pos"] = [round(x, 4) for x in pos]
        o["pose"] = {"pos": [round(x, 4) for x in pos], "quat": [round(q, 5) for q in quat]}
    return scene


def config_hash(scene: dict) -> str:
    p = scene["robot"]["params"]
    if scene["robot"].get("asset_id", SO101) != SO101:
        return f"{scene['robot']['asset_id']}_{scene['task']['template_id']}"
    return f"so101_u{round(p['upper_arm_length'] * 1000):03d}_f{round(p['forearm_length'] * 1000):03d}_{scene['task']['template_id']}"


def _v(xs) -> str:
    return " ".join(f"{x:.5g}" for x in xs)


def robot_mjcf(robot: dict) -> str:
    """SO-101-class arm from primitives: same joint order and servo model as Menagerie, preset link lengths."""
    n = robot["instance_id"]
    l1, l2 = robot["params"]["upper_arm_length"], robot["params"]["forearm_length"]
    bp = robot["base_pose"]
    j = 'class="sts3215"'
    return f"""
    <body name="{n}/base" pos="{_v(bp['pos'])}" quat="{_v(bp['quat'])}" childclass="arm">
      <geom type="box" size="0.045 0.045 0.03" pos="0 0 0.03" rgba="0.15 0.15 0.17 1"/>
      <body name="{n}/shoulder" pos="0 0 0.06">
        <inertial pos="0 0 0.02" mass="0.1" diaginertia="1e-4 1e-4 1e-4"/>
        <joint name="{n}/shoulder_pan" axis="0 0 1" range="{_v(JOINT_RANGE['shoulder_pan'])}" {j}/>
        <geom type="cylinder" size="0.03 0.02" pos="0 0 0.02" class="servo"/>
        <body name="{n}/upper_arm" pos="0 0 0.04">
          <joint name="{n}/shoulder_lift" axis="0 1 0" range="{_v(JOINT_RANGE['shoulder_lift'])}" {j}/>
          <geom type="capsule" size="0.016" fromto="0 0 0 0 0 {l1}" class="link" mass="{LINK_MASS_PER_M * l1 + SERVO_MASS:.4f}"/>
          <geom type="cylinder" size="0.022 0.022" euler="1.5708 0 0" class="servo"/>
          <body name="{n}/lower_arm" pos="0 0 {l1}">
            <joint name="{n}/elbow_flex" axis="0 1 0" range="{_v(JOINT_RANGE['elbow_flex'])}" {j}/>
            <geom type="capsule" size="0.014" fromto="0 0 0 {l2} 0 0" class="link" mass="{LINK_MASS_PER_M * l2 + SERVO_MASS:.4f}"/>
            <geom type="cylinder" size="0.02 0.02" euler="1.5708 0 0" class="servo"/>
            <body name="{n}/wrist" pos="{l2} 0 0">
              <joint name="{n}/wrist_flex" axis="0 1 0" range="{_v(JOINT_RANGE['wrist_flex'])}" {j}/>
              <geom type="cylinder" size="0.018 0.018" euler="1.5708 0 0" class="servo"/>
              <geom type="capsule" size="0.012" fromto="0 0 0 0.05 0 0" class="hand" mass="0.06"/>
              <body name="{n}/gripper" pos="0.05 0 0">
                <joint name="{n}/wrist_roll" axis="1 0 0" range="{_v(JOINT_RANGE['wrist_roll'])}" {j}/>
                <geom type="box" size="0.012 0.03 0.012" pos="0.012 0 0" class="hand" mass="0.06" rgba="0.15 0.15 0.17 1"/>
                <geom type="box" size="0.035 0.004 0.01" pos="0.055 -0.028 0" class="hand" mass="0.01"/>
                <site name="{n}/gripperframe" pos="{TOOL_LEN - 0.05} 0 0" size="0.004" rgba="1 0 0 0.6"/>
                <body name="{n}/moving_jaw" pos="0.02 0.028 0">
                  <joint name="{n}/gripper" axis="0 0 1" range="{_v(JOINT_RANGE['gripper'])}" {j}/>
                  <geom type="box" size="0.035 0.004 0.01" pos="0.035 0 0" class="hand" mass="0.01"/>
                </body>
              </body>
            </body>
          </body>
        </body>
      </body>
    </body>"""


def _box_container(name: str, size, wall: float, rgba: str, extra: str = "") -> str:
    sx, sy = size[0] / 2, size[1] / 2
    t = 0.004
    g = f'rgba="{rgba}" {extra}'
    return f"""
      <geom name="{name}/floor" type="box" size="{sx} {sy} {t}" pos="0 0 {t}" {g}/>
      <geom type="box" size="{t} {sy} {wall / 2}" pos="{sx} 0 {wall / 2}" {g}/>
      <geom type="box" size="{t} {sy} {wall / 2}" pos="{-sx} 0 {wall / 2}" {g}/>
      <geom type="box" size="{sx} {t} {wall / 2}" pos="0 {sy} {wall / 2}" {g}/>
      <geom type="box" size="{sx} {t} {wall / 2}" pos="0 {-sy} {wall / 2}" {g}/>"""


def scene_to_mjcf(scene: dict, robot: bool = True) -> str:
    """The one scene compiler: packing station only (scenery is never compiled). ``robot=False`` leaves the arm,
    its actuators and the grasp welds out, for ``scene_model`` to attach a Menagerie arm instead."""
    with_robot, robot = robot, scene["robot"]
    rn = robot["instance_id"]
    spec = robot_spec(robot.get("asset_id"))
    bodies, welds = [], []
    for o in scene["objects"]:
        n, p, prm = o["instance_id"], o["pose"], o.get("params", {})
        pose = f'pos="{_v(p["pos"])}" quat="{_v(p["quat"])}"'
        aid = o["asset_id"]
        if aid.startswith("table"):
            sx, sy = prm.get("size", [1.2, 0.6])
            h = prm.get("height", TABLE_Z)
            bodies.append(f'<body name="{n}" {pose}><geom name="{n}/top" type="box" size="{sx / 2} {sy / 2} 0.02" '
                          f'pos="0 0 {h - 0.02}" rgba="0.72 0.60 0.45 1"/>'
                          + "".join(f'<geom type="box" size="0.025 0.025 {(h - 0.04) / 2}" pos="{a * (sx / 2 - 0.05)} '
                                    f'{b * (sy / 2 - 0.05)} {(h - 0.04) / 2}" rgba="0.3 0.3 0.32 1" contype="0" conaffinity="0"/>'
                                    for a in (-1, 1) for b in (-1, 1)) + "</body>")
        elif aid.startswith("tote"):
            bodies.append(f'<body name="{n}" {pose}>{_box_container(n, prm["size"], prm["wall"], "0.20 0.35 0.75 1")}</body>')
        elif aid.startswith("shipping_carton"):
            bodies.append(f'<body name="{n}" {pose}><freejoint name="{n}/free"/>'
                          f'{_box_container(n, prm["size"], prm["wall"], "0.78 0.62 0.42 1", "density=\"%g\"" % (prm.get("mass", 0.25) / 0.00035))}'
                          f'</body>')
        elif aid.startswith("item_"):
            s = prm["size"]
            geom = (f'type="cylinder" size="{s[0] / 2} {s[2] / 2}"' if prm["shape"] == "cylinder"
                    else f'type="box" size="{s[0] / 2} {s[1] / 2} {s[2] / 2}"')
            bodies.append(f'<body name="{n}" {pose}><freejoint name="{n}/free"/>'
                          f'<geom name="{n}/geom" {geom} mass="{prm["mass"]}" rgba="{prm.get("rgba", COLOURS[0])}" '
                          f'friction="0.8 0.01 0.001"/></body>')
            if spec.role != "view_only":
                welds.append(f'<weld name="grasp/{n}" body1="{rn}/{spec.grasp_body}" body2="{n}" active="false" solref="0.004 1"/>')
    world = ('<light pos="0.3 0 2.5" dir="0 0 -1" diffuse="0.9 0.9 0.9"/>\n    '
             '<geom name="floor" type="plane" size="5 5 0.1" rgba="0.55 0.56 0.58 1"/>')
    if spec.asset_id != SO101:
        from kone_sim.robots import menagerie_mjcf  # needs MuJoCo and a Menagerie checkout
        return menagerie_mjcf(scene, bodies, welds, world)
    a = ACTUATOR
    acts = "".join(f'<position name="{rn}/{jn}" joint="{rn}/{jn}" class="sts3215" ctrlrange="{lo} {hi}"/>'
                   for jn, (lo, hi) in JOINT_RANGE.items())
    nl = "\n    "
    return f"""<mujoco model="{scene['scene_id']}">
  <compiler angle="radian" autolimits="true"/>
  <option timestep="0.002" integrator="implicitfast"/>
  <default>
    <geom condim="4" friction="0.7 0.01 0.001"/>
    <default class="arm">
      <default class="sts3215">
        <joint damping="{a['damping']}" frictionloss="{a['frictionloss']}" armature="{a['armature']}"/>
        <position kp="{a['kp']}" kv="{a['kv']}" forcerange="{-a['force']} {a['force']}"/>
      </default>
      <default class="link"><geom rgba="0.95 0.75 0.10 1"/></default>
      <default class="servo"><geom rgba="0.12 0.12 0.14 1" mass="{SERVO_MASS}" contype="0" conaffinity="0"/></default>
      <default class="hand"><geom rgba="0.95 0.75 0.10 1" contype="0" conaffinity="0"/></default>
    </default>
  </default>
  <worldbody>
    {world}
    {nl.join(bodies)}
    {robot_mjcf(robot) if with_robot else ""}
  </worldbody>
  <equality>
    {nl.join(welds) if with_robot else ""}
  </equality>
  <actuator>{acts if with_robot else ""}</actuator>
</mujoco>
"""


def mjcf_sha256(scene: dict) -> str:
    """Fingerprint of what is simulated. A Menagerie arm is identified by its id, so every arm gets its own test report."""
    arm = robot_model(scene)
    text = scene_to_mjcf(scene) if arm == DEFAULT_ROBOT else scene_to_mjcf(scene, robot=False) + arm
    return hashlib.sha256(text.encode()).hexdigest()
