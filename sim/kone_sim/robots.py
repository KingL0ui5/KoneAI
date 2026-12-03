"""Robot catalogue: which robot a scene's ``robot.asset_id`` names and how the sim treats it.

The SO-101-class arm is built from primitives in ``scene.py``. Every other robot is loaded unmodified from a
MuJoCo Menagerie checkout at ``$MENAGERIE_DIR`` (default ``~/mujoco_menagerie``;
``git clone https://github.com/google-deepmind/mujoco_menagerie``). MuJoCo is imported only inside the functions
that need it, so ``scene.py`` stays importable without it.

Roles:
  table_arm      bolted to the packing table, packs tote -> carton (station.StationSim)
  mobile_picker  drives between two low benches and packs (tidybot.TidyBotSim)
  view_only      stands in front of the table with its base pinned; no controller yet (station.HoldSim)
"""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

SO101 = "arm_so101_class"
MESHDIR_PREFIX = "menagerie"  # meshdir written into compiled scenes: menagerie/<model dir>/assets
_VIEW_ONLY_NOTE = "View only: it stands with its base pinned in place. There is no walking controller for it yet."


@dataclass(frozen=True)
class RobotSpec:
    asset_id: str
    name: str
    role: str
    note: str
    model_dir: str = ""  # Menagerie directory
    xml: str = ""
    keyframe: str = ""  # the model's own keyframe used as its standing pose
    grasp_body: str = "gripper"  # body the grasp-assist weld attaches items to


ROBOTS = {r.asset_id: r for r in [
    RobotSpec(SO101, "SO-101 arm", "table_arm", "Desktop arm on the packing table, with preset link lengths."),
    RobotSpec("tidybot", "Stanford TidyBot", "mobile_picker",
              "Wheeled base with a 7-joint arm. Drives between two benches. Scripted proof of concept.",
              "stanford_tidybot", "tidybot.xml", "retract", "base"),
    RobotSpec("spot_arm", "Boston Dynamics Spot with arm", "view_only", _VIEW_ONLY_NOTE, "boston_dynamics_spot", "spot_arm.xml", "home"),
    RobotSpec("talos", "PAL TALOS", "view_only", _VIEW_ONLY_NOTE, "pal_talos", "talos_position.xml", "walk_pose"),
    RobotSpec("g1_hands", "Unitree G1 with hands", "view_only", _VIEW_ONLY_NOTE, "unitree_g1", "g1_with_hands.xml", "stand"),
]}


def robot_spec(asset_id: str | None) -> RobotSpec:
    try:
        return ROBOTS[asset_id or SO101]
    except KeyError:
        raise ValueError(f"unsupported robot {asset_id!r}; known: {sorted(ROBOTS)}") from None


def menagerie_dir() -> Path:
    return Path(os.environ.get("MENAGERIE_DIR", "~/mujoco_menagerie")).expanduser()


def available(spec: RobotSpec) -> bool:
    return not spec.model_dir or (menagerie_dir() / spec.model_dir / spec.xml).exists()


def menu() -> list[dict]:
    """The robots a customer can choose from, for the website's robot menu."""
    return [{"asset_id": r.asset_id, "name": r.name, "role": r.role, "note": r.note, "available": available(r)} for r in ROBOTS.values()]


def _model_path(spec: RobotSpec) -> Path:
    if not available(spec):
        raise ValueError(f"{spec.name} needs a MuJoCo Menagerie checkout at {menagerie_dir()} (set MENAGERIE_DIR)")
    return menagerie_dir() / spec.model_dir / spec.xml


@dataclass(frozen=True)
class Keyframe:
    """A reference pose of a Menagerie robot, keyed by its own (unprefixed) joint and actuator names."""
    joints: dict[str, tuple[float, ...]]
    ctrl: dict[str, float]
    base_pos: tuple[float, ...] | None  # pose of the floating base, if the robot has one
    base_quat: tuple[float, ...] | None


@lru_cache
def keyframe(asset_id: str, name: str | None = None) -> Keyframe:
    import mujoco
    import numpy as np

    spec = robot_spec(asset_id)
    m = mujoco.MjModel.from_xml_path(str(_model_path(spec)))
    kid = m.key(name or spec.keyframe).id
    qpos, ctrl = m.key_qpos[kid], m.key_ctrl[kid]
    joints, base_pos, base_quat = {}, None, None
    for j in range(m.njnt):
        adr = int(m.jnt_qposadr[j])
        if m.jnt_type[j] == mujoco.mjtJoint.mjJNT_FREE:
            quat = qpos[adr + 3:adr + 7]
            base_pos = tuple(float(x) for x in qpos[adr:adr + 3])
            base_quat = tuple(float(x) for x in quat / np.linalg.norm(quat)) if np.linalg.norm(quat) > 1e-9 else (1.0, 0.0, 0.0, 0.0)
        else:
            width = 4 if m.jnt_type[j] == mujoco.mjtJoint.mjJNT_BALL else 1
            joints[m.joint(j).name] = tuple(float(x) for x in qpos[adr:adr + width])
    return Keyframe(joints, {m.actuator(a).name: float(ctrl[a]) for a in range(m.nu)}, base_pos, base_quat)


@lru_cache
def _robot_xml(asset_id: str, prefix: str, pos: tuple, quat: tuple) -> str:
    """MJCF of an otherwise empty world holding the robot at the given pose, every name prefixed."""
    import mujoco

    spec = robot_spec(asset_id)
    child = mujoco.MjSpec.from_file(str(_model_path(spec)))
    for key in list(child.keys):  # sized for the bare robot; the scene adds free bodies
        child.delete(key)
    if spec.role == "view_only":
        # Pin the floating base where the keyframe puts it: there is no balance controller yet.
        kf = keyframe(asset_id)
        for joint in [j for j in child.joints if j.type == mujoco.mjtJoint.mjJNT_FREE]:
            joint.parent.pos, joint.parent.quat = kf.base_pos, kf.base_quat
            child.delete(joint)
    world = mujoco.MjSpec()
    for field in ("timestep", "integrator", "cone", "impratio", "iterations", "ls_iterations", "noslip_iterations"):
        setattr(world.option, field, getattr(child.option, field))
    world.attach(child, prefix=prefix, frame=world.worldbody.add_frame(pos=pos, quat=quat))
    world.compile()
    return world.to_xml()


def menagerie_mjcf(scene: dict, bodies: list[str], welds: list[str], world: str) -> str:
    """Scene MJCF for a Menagerie robot: the robot's own model plus the station's object bodies, grasp welds and
    world geoms (the same XML snippets ``scene_to_mjcf`` writes for the SO-101)."""
    robot = scene["robot"]
    spec = robot_spec(robot.get("asset_id"))
    pose = robot.get("base_pose", {"pos": [0, 0, 0], "quat": [1, 0, 0, 0]})
    root = ET.fromstring(_robot_xml(spec.asset_id, robot["instance_id"] + "/", tuple(pose["pos"]), tuple(pose["quat"])))
    root.set("model", scene["scene_id"])
    root.find("compiler").set("meshdir", f"{MESHDIR_PREFIX}/{spec.model_dir}/assets")
    default = root.find("default")
    if default is None:
        default = ET.Element("default")
        root.insert(1, default)
    # The station's contact settings live in a class so they don't leak into the robot's own defaults.
    default.append(ET.fromstring('<default class="station"><geom condim="4" friction="0.7 0.01 0.001"/></default>'))
    worldbody = root.find("worldbody")
    for snippet in ET.fromstring(f"<w>{world}</w>"):
        snippet.set("class", "station")
        worldbody.append(snippet)
    for body in bodies:
        el = ET.fromstring(body)
        el.set("childclass", "station")
        worldbody.append(el)
    if welds:
        equality = root.find("equality")
        if equality is None:
            equality = ET.SubElement(root, "equality")
        for weld in welds:
            equality.append(ET.fromstring(weld))
    ET.indent(root)
    return ET.tostring(root, encoding="unicode")


def compile_mjcf(xml: str):
    """``MjModel`` from ``scene_to_mjcf`` output. Menagerie meshes are read from the checkout on disk; the XML
    itself only names them relative to it, so it stays the same on every machine."""
    import mujoco

    meshdir = re.search(r'<compiler[^>]*\bmeshdir="([^"]*)"', xml)
    if meshdir and meshdir.group(1).startswith(MESHDIR_PREFIX + "/"):
        on_disk = menagerie_dir() / meshdir.group(1).removeprefix(MESHDIR_PREFIX + "/")
        xml = xml.replace(meshdir.group(0), meshdir.group(0).replace(meshdir.group(1), str(on_disk)), 1)
    return mujoco.MjModel.from_xml_string(xml)
