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

from kone_sim.labware_gen import ROUND_KINDS, labware_mjcf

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

MAX_LABWARE = 8  # pieces of labware on one bench
LABWARE_MARGIN = 0.02  # gap kept around a piece that is placed for the customer
LABWARE_STEP = 0.05  # grid of the spots tried for it
LABWARE_MAX_SLOTS = 1536  # the largest standard plate; every slot becomes a site
ROBOT_CLEAR = 0.15  # no labware is placed this close to the robot base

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
    "kinova_gen3": {"xml": "gen3.xml", "ee": ("site", "pinch_site"), "tool": 0.0, "base": (-0.30, 0.0), "reach": (0.30, 0.75)},
    "ufactory_lite6": {"xml": "lite6_gripper_wide.xml", "ee": ("site", "end_effector"), "tool": 0.0, "base": (-0.12, 0.0), "reach": (0.16, 0.40)},
    "franka_fr3": {"xml": "fr3.xml", "ee": ("site", "attachment_site"), "tool": 0.03, "base": (-0.30, 0.0), "reach": (0.30, 0.72)},
    "ufactory_xarm7": {"xml": "xarm7.xml", "ee": ("site", "link_tcp"), "tool": 0.0, "base": (-0.30, 0.0), "reach": (0.30, 0.62)},
    "kuka_iiwa_14": {"xml": "iiwa14.xml", "ee": ("site", "attachment_site"), "tool": 0.03, "base": (-0.30, 0.0), "reach": (0.40, 0.78)},
    "universal_robots_ur10e": {"xml": "ur10e.xml", "ee": ("site", "attachment_site"), "tool": 0.03, "base": (-0.25, 0.0), "reach": (0.35, 1.05)},
    # Z1 is held back: its model has no frame whose z axis runs along the tool (the gripper points along link06's x), and
    # with the axes relabelled it still held the tool straight down at only half of the reach points (none 20 cm up).
    "unitree_z1": {"xml": "z1_gripper.xml", "ee": ("body", "link06"), "tool": 0.19, "base": (-0.12, 0.0), "reach": (0.18, 0.50), "ready": False},
    "rethink_robotics_sawyer": {"xml": "sawyer.xml", "ee": ("site", "attachment_site"), "tool": 0.03, "base": (-0.25, 0.0), "reach": (0.35, 0.95)},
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
    for b in spec.bodies:  # MuJoCo only skips parent-child contacts under a moving parent; a fixed base that overlaps its first link would brake it
        if b.name.startswith(f"{rn}/") and b.parent.name == "world":
            for c in b.bodies:
                spec.add_exclude(bodyname1=b.name, bodyname2=c.name)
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


def brief_to_scene(brief: dict, scene_id: str = "scene_demo", revision: int = 1) -> dict:
    items = [check_item(i) for i in brief["items"]]
    accepted = [i for i in items if i["accepted"]]
    points = [(TOTE["pos"][0] + a * (TOTE["size"][0] / 2 - 0.03), TOTE["pos"][1] + b * (TOTE["size"][1] / 2 - 0.03), z)
              for a in (-1, 1) for b in (-1, 1) for z in (0.012, 0.16)]
    points += [(*CARTON["pos"], z) for z in (0.03, 0.12)]
    params, why = choose_params(points)
    objects = [
        {"instance_id": "table_0", "asset_id": "table_120x60", "pose": {"pos": [0.25, 0, 0], "quat": [1, 0, 0, 0]},
         "params": {"size": [1.2, 0.9], "height": TABLE_Z}},
        {"instance_id": "tote_0", "asset_id": "tote_small", "pose": {"pos": [*TOTE["pos"], TABLE_Z], "quat": [1, 0, 0, 0]},
         "params": {"size": TOTE["size"], "wall": TOTE["wall"], "fiducial_id": 3}},
        {"instance_id": "carton_0", "asset_id": "shipping_carton", "pose": {"pos": [*CARTON["pos"], TABLE_Z], "quat": [1, 0, 0, 0]},
         "params": {"size": CARTON["size"], "wall": CARTON["wall"], "fiducial_id": 7, "mass": 0.25}},
    ]
    for n, it in enumerate(accepted):
        objects.append(item_object(it, n))
    area = float(brief.get("floor_area_m2", 500))
    w = math.sqrt(area * 1.6)
    return {
        "schema": "scene/v1", "scene_id": scene_id, "revision": revision,
        "robot": {"instance_id": "robot_0", "asset_id": "arm_so101_class", "params": params, "params_reason": why,
                  "base_pose": {"pos": [0, 0, TABLE_Z], "quat": [1, 0, 0, 0]}},
        "objects": objects,
        "zones": [{"zone_id": "shipping_carton", "pos": [*CARTON["pos"], TABLE_Z], "size": [*CARTON["size"], CARTON["wall"]],
                   "fiducial_id": 7, "attached_to": "carton_0"}],
        "task": {"template_id": brief.get("task", {}).get("template_id", "pick_place_v1"),
                 "params": {"pick_objects": [o["instance_id"] for o in objects if o["asset_id"].startswith("item_")],
                            "place_zone": "shipping_carton"}},
        "scenery": {"floor_size_m": [round(w, 1), round(area / w, 1)], "aisles": int(brief.get("aisles", 6)),
                    "shelf_rows_per_aisle": int(brief.get("shelf_rows_per_aisle", 2)), "station_pos": [0, 0, 0]},
        "items": items,
    }


def item_object(item: dict, n: int) -> dict:
    """One accepted brief item as a scene object, dropped into the tote."""
    h = item["size_m"][2]
    return {"instance_id": f"part_{n}", "asset_id": f"item_{item['item_id']}",
            "pose": {"pos": [TOTE["pos"][0] + 0.02 * ((n % 3) - 1), TOTE["pos"][1] + 0.015 * ((n % 2) * 2 - 1),
                             TABLE_Z + 0.02 + h / 2 + 0.07 * n], "quat": [1, 0, 0, 0]},
            "params": {"shape": item["shape"], "size": item["size_m"], "mass": item["mass_kg"],
                       "rgba": COLOURS[n % len(COLOURS)]}}


def bench_only(scene: dict) -> dict:
    """Copy of the scene without the packing task: no tote, no shipping carton and no items to pack. What is left is
    the table, the robot and the labware; the only task is then the one the protocol describes."""
    scene = copy.deepcopy(scene)
    gone = {o["instance_id"] for o in scene["objects"] if o["asset_id"].startswith(("tote", "shipping_carton", "item_"))}
    scene["objects"] = [o for o in scene["objects"] if o["instance_id"] not in gone]
    scene["zones"] = [z for z in scene.get("zones", []) if z.get("attached_to") not in gone]
    scene["items"] = []
    return scene


def apply_layout(scene: dict, poses: dict) -> dict:
    """Copy of the scene with its loose objects (the items, the shipping carton and labware) put where the customer
    left them. Poses for anything else are ignored. Positions are kept on the table; the carton and labware stay
    upright on the table top."""
    scene = copy.deepcopy(scene)
    for o in scene["objects"]:
        pose, aid = poses.get(o["instance_id"]), o["asset_id"]
        if pose is None or not aid.startswith(("item_", "shipping_carton", "labware")):
            continue
        pos, quat = [float(x) for x in pose["pos"]], [float(x) for x in pose["quat"]]
        norm = math.sqrt(sum(q * q for q in quat))
        if len(pos) != 3 or len(quat) != 4 or not all(math.isfinite(x) for x in pos + quat) or norm < 1e-6:
            raise ValueError(f"bad pose for {o['instance_id']}")
        quat = [q / norm for q in quat]
        pos = [min(max(pos[0], LAYOUT_LO[0]), LAYOUT_HI[0]), min(max(pos[1], LAYOUT_LO[1]), LAYOUT_HI[1]),
               min(max(pos[2], TABLE_Z), TABLE_Z + 0.4)]
        if aid.startswith(("shipping_carton", "labware")):
            yaw = _yaw(quat)
            pos[2], quat = TABLE_Z, [math.cos(yaw / 2), 0.0, 0.0, math.sin(yaw / 2)]
            for zone in scene["zones"]:
                if zone.get("attached_to") == o["instance_id"]:
                    zone["pos"] = [round(x, 4) for x in pos]
        o["pose"] = {"pos": [round(x, 4) for x in pos], "quat": [round(q, 5) for q in quat]}
    return scene


def _yaw(quat) -> float:
    w, x, y, z = quat
    return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


def _half(size, quat=(1, 0, 0, 0)) -> tuple[float, float]:
    """Half extents in x and y of the axis-aligned box around a size[0] x size[1] footprint turned by the pose's yaw."""
    c, s = abs(math.cos(_yaw(quat))), abs(math.sin(_yaw(quat)))
    return (size[0] * c + size[1] * s) / 2, (size[0] * s + size[1] * c) / 2


def labware_footprint(spec: dict) -> tuple[float, float]:
    """Footprint (x, y) of a piece; round kinds are drawn with the smaller of the two as their diameter."""
    l, w = spec["size_m"][:2]
    return (min(l, w), min(l, w)) if spec["kind"] in ROUND_KINDS else (l, w)


def _occupied(scene: dict) -> list[tuple[float, float, float, float]]:
    """(x, y, half x, half y) of what labware must not be placed on: the tote, the carton, the robot base, other labware."""
    rects = [(*p[:2], ROBOT_CLEAR, ROBOT_CLEAR) for p in (scene["robot"]["base_pose"]["pos"], arm_base(scene))]
    for o in scene["objects"]:
        aid, (x, y), quat = o["asset_id"], o["pose"]["pos"][:2], o["pose"]["quat"]
        if aid.startswith(("tote", "shipping_carton")):
            rects.append((x, y, *(h + 0.004 for h in _half(o["params"]["size"], quat))))
        elif aid == "labware":
            rects.append((x, y, *_half(labware_footprint(o["params"]["spec"]), quat)))
    return rects


def _free_spot(scene: dict, hx: float, hy: float) -> tuple[float, float]:
    """First free spot for a footprint with these half extents. Spots the arm can reach come first (the middle of the
    piece well inside its reach), then the rest of the table; in both, rows from the far side of the table (larger x) toward
    the robot, each row from the middle (y = 0) outward."""
    taken, m = _occupied(scene), LABWARE_MARGIN
    (x0, y0), (x1, y1) = (LAYOUT_LO[0] + hx, LAYOUT_LO[1] + hy), (LAYOUT_HI[0] - hx, LAYOUT_HI[1] - hy)
    n = int(max(abs(y0), abs(y1)) / LABWARE_STEP)
    ys = sorted((k * LABWARE_STEP for k in range(-n, n + 1) if y0 <= k * LABWARE_STEP <= y1), key=abs)
    bx, by = arm_base(scene)[:2]
    lo, hi = ARMS[robot_model(scene)]["reach"] if robot_model(scene) in ARMS else (0.1, max_reach(scene["robot"]["params"]) - 0.03)
    spots = [(x1 - i * LABWARE_STEP, y) for i in range(int((x1 - x0) / LABWARE_STEP) + 1 if x1 >= x0 else 0) for y in ys]
    half = math.hypot(hx, hy)
    for x, y in sorted(spots, key=lambda s: not lo + 0.07 < math.hypot(s[0] - bx, s[1] - by) < hi - 0.03 - 0.15 * (hi - lo)):  # stable: reach first
        if not any(abs(x - ox) < hx + m + ohx and abs(y - oy) < hy + m + ohy for ox, oy, ohx, ohy in taken):
            return x, y
    raise ValueError("There is no free space on the bench for this piece.")


def add_labware(scene: dict, spec: dict, name: str | None = None, source_url: str | None = None, pos=None) -> dict:
    """Copy of the scene with one more piece of labware standing on the table. With ``pos`` (x, y) it is put there,
    kept on the table; without, on the first free spot (see ``_free_spot``). ``source_url`` defaults to the spec's
    source page. Raises ValueError for a spec that cannot be built, a full bench or no free space."""
    scene = copy.deepcopy(scene)
    labware_mjcf(spec, "labware_check")
    grid = spec.get("grid") if spec["kind"] not in ROUND_KINDS else None
    if grid and grid["rows"] * grid["cols"] > LABWARE_MAX_SLOTS:
        raise ValueError(f"A piece of labware has at most {LABWARE_MAX_SLOTS} slots.")
    ids = {o["instance_id"] for o in scene["objects"] if o["asset_id"] == "labware"}
    if len(ids) >= MAX_LABWARE:
        raise ValueError(f"The bench holds at most {MAX_LABWARE} pieces of labware.")
    hx, hy = _half(labware_footprint(spec))
    if pos is None:
        x, y = _free_spot(scene, hx, hy)
    else:
        x, y = (float(v) for v in pos)
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("labware pos must be two numbers")
        if 2 * hx > LAYOUT_HI[0] - LAYOUT_LO[0] or 2 * hy > LAYOUT_HI[1] - LAYOUT_LO[1]:
            raise ValueError("There is no free space on the bench for this piece.")
        x, y = min(max(x, LAYOUT_LO[0] + hx), LAYOUT_HI[0] - hx), min(max(y, LAYOUT_LO[1] + hy), LAYOUT_HI[1] - hy)
    n = 0
    while f"labware_{n}" in ids:
        n += 1
    scene["objects"].append({
        "instance_id": f"labware_{n}", "asset_id": "labware",
        "pose": {"pos": [round(x, 4), round(y, 4), TABLE_Z], "quat": [1, 0, 0, 0]},
        "params": {"spec": copy.deepcopy(spec), "name": str(name or spec.get("name") or spec["kind"]),
                   "source_url": source_url or (spec.get("source") or {}).get("url")}})
    return scene


def remove_labware(scene: dict, instance_id: str) -> dict:
    """Copy of the scene without that piece of labware; KeyError if it is not one of the scene's labware."""
    scene = copy.deepcopy(scene)
    keep = [o for o in scene["objects"] if not (o["asset_id"] == "labware" and o["instance_id"] == instance_id)]
    if len(keep) == len(scene["objects"]):
        raise KeyError(instance_id)
    scene["objects"] = keep
    return scene


def config_hash(scene: dict) -> str:
    p = scene["robot"]["params"]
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
            welds.append(f'<weld name="grasp/{n}" body1="{rn}/gripper" body2="{n}" active="false" solref="0.004 1"/>')
        elif aid == "labware":
            bodies.append(labware_mjcf(prm["spec"], n, p["pos"], p["quat"], movable=True))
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
    <light pos="0.3 0 2.5" dir="0 0 -1" diffuse="0.9 0.9 0.9"/>
    <geom name="floor" type="plane" size="5 5 0.1" rgba="0.55 0.56 0.58 1"/>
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
