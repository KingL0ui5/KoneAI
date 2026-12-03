"""Builds the robot cell from a brief and compiles it to MuJoCo XML.

`scene_to_mjcf` is the only scene compiler: the editor preview, practice runs and the live sim all use its
output. Warehouse scenery is never compiled; the browser draws it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import mujoco

from app.contracts import BriefItem, PaletteAsset, Pose, RobotInstance, Scene, SceneObject, WarehouseBrief
from app.sim.robot import DEFAULT_ARM, HOME, Arm, check_item

SHELF_SIZE = (2.0, 0.6, 1.0)  # width, depth, height of the top board
PALLET_SIZE = (0.8, 1.2, 0.144)  # EPAL 1 footprint and height
ITEM_COLORS = ["#c9a26b", "#6f8dff", "#ff6a3d", "#8bbf9f", "#c3b5ff", "#e0b23f"]
PARK = 40.0  # spare items wait this far from the cell until they are spawned


def yaw_of(quat) -> float:
    return 2 * math.atan2(quat[3], quat[0])


def quat_of(yaw: float) -> tuple[float, float, float, float]:
    return (math.cos(yaw / 2), 0.0, 0.0, math.sin(yaw / 2))


def _rgba(hex_color: str) -> str:
    h = hex_color.lstrip("#")
    try:
        r, g, b = (int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        r = g = b = 0.6
    return f"{r:.3f} {g:.3f} {b:.3f} 1"


def _footprint(o: SceneObject) -> tuple[float, float]:
    """Half extents of the object's axis-aligned footprint, allowing for its yaw."""
    c, s = abs(math.cos(yaw_of(o.pose.quat))), abs(math.sin(yaw_of(o.pose.quat)))
    return (o.size_m[0] * c + o.size_m[1] * s) / 2, (o.size_m[0] * s + o.size_m[1] * c) / 2


def support_z(scene: Scene, x: float, y: float, half: tuple[float, float], ignore: str | None = None) -> float:
    """Height of the highest surface under a footprint centred at (x, y), so dropped objects rest on things."""
    top = 0.0
    for o in scene.objects:
        if o.instance_id == ignore:
            continue
        hx, hy = _footprint(o)
        if abs(x - o.pose.pos[0]) < hx + half[0] * 0.5 and abs(y - o.pose.pos[1]) < hy + half[1] * 0.5:
            top = max(top, o.pose.pos[2] + o.size_m[2])
    return round(top, 4)


def item_object(instance_id: str, src: BriefItem | PaletteAsset, pos, color: str) -> SceneObject:
    return SceneObject(
        instance_id=instance_id,
        kind="item",
        asset_id=src.item_id if isinstance(src, BriefItem) else src.asset_id,
        name=src.name,
        pose=Pose(pos=pos),
        shape=src.shape,
        size_m=src.size_m,
        mass_kg=src.mass_kg,
        color=color,
        source_url=src.source_url,
        source_title=src.source_title,
        retrieved_at=src.retrieved_at,
        evidence=src.evidence,
    )


MAX_ITEMS = 16
MAX_STACK_H = 0.8


def layout_items(scene: Scene) -> None:
    """(Re)places the brief's accepted items on the inbound pallet: one stack per item type, packed in rows.
    Stacks of one type share a footprint, so they sit flat. What doesn't fit on the pallet is left out."""
    brief_ids = {i.item_id for i in scene.brief.items}
    scene.objects = [o for o in scene.objects if not (o.kind == "item" and o.asset_id in brief_ids)]
    pallet = next((o for o in scene.objects if o.kind == "pallet"), None)
    if pallet is None:
        return
    px, py, pz = pallet.pose.pos
    yaw = yaw_of(pallet.pose.quat)
    hx, hy = pallet.size_m[0] / 2, pallet.size_m[1] / 2
    gap = 0.04
    cx, cy, row_d = -hx + gap / 2, -hy + gap / 2, 0.0
    room = MAX_ITEMS - sum(o.kind == "item" for o in scene.objects)
    n = 0
    for k, item in enumerate(i for i in scene.brief.items if i.accepted):
        color = ITEM_COLORS[k % len(ITEM_COLORS)]
        sx, sy, sz = item.size_m
        per_stack = max(1, min(4, int(MAX_STACK_H / sz)))
        left = min(item.count, room)
        while left > 0:
            if cx + sx > hx + 1e-9 and cx > -hx + gap:
                cx, cy, row_d = -hx + gap / 2, cy + row_d + gap, 0.0
            if cy + sy > hy + 1e-9 or cx + sx > hx + 1e-9:
                break
            lx, ly = cx + sx / 2, cy + sy / 2
            wx, wy = px + math.cos(yaw) * lx - math.sin(yaw) * ly, py + math.sin(yaw) * lx + math.cos(yaw) * ly
            for level in range(min(per_stack, left)):
                o = item_object(f"{item.item_id}_{n}", item, (round(wx, 4), round(wy, 4), round(pz + pallet.size_m[2] + level * (sz + 0.002), 4)), color)
                o.pose.quat = quat_of(yaw)
                scene.objects.append(o)
                n, left, room = n + 1, left - 1, room - 1
            cx, row_d = cx + sx + gap, max(row_d, sy)


def apply_checks(scene: Scene) -> None:
    arm = Arm.from_params(scene.robot.params)
    for item in scene.brief.items:
        item.reject_reason = check_item(item.size_m, item.mass_kg, arm)
        item.accepted = item.reject_reason is None


def default_scene(scene_id: str, prompt: str, brief: WarehouseBrief) -> Scene:
    scene = Scene(
        scene_id=scene_id,
        prompt=prompt,
        brief=brief,
        robot=RobotInstance(params=dict(DEFAULT_ARM), base_pose=Pose(pos=(0, 0, 0))),
        objects=[
            SceneObject(instance_id="shelf_0", kind="shelf", asset_id="shelf_single", name="Target shelf", pose=Pose(pos=(0, 1.5, 0)), size_m=SHELF_SIZE, color="#2f4a8a"),
            SceneObject(instance_id="pallet_0", kind="pallet", asset_id="pallet_epal1", name="Inbound pallet", pose=Pose(pos=(1.5, 0, 0)), size_m=PALLET_SIZE, color="#b08d57"),
        ],
    )
    apply_checks(scene)
    layout_items(scene)
    return scene


@dataclass
class ItemMeta:
    body: str
    name: str
    asset_id: str
    shape: str
    size: tuple[float, float, float]
    mass: float
    spare: bool = False


@dataclass
class CellMeta:
    arm: Arm
    base_pos: tuple[float, float, float]
    base_yaw: float
    shelf_pos: tuple[float, float, float] | None
    shelf_yaw: float
    shelf_size: tuple[float, float, float]
    items: list[ItemMeta] = field(default_factory=list)
    kinds: dict[str, str] = field(default_factory=dict)


def _shelf_xml(o: SceneObject) -> str:
    w, d, h = o.size_m
    x, y, z = o.pose.pos
    rgba, board = _rgba(o.color), "0.91 0.45 0.16 1"
    posts = "".join(
        f'\n      <geom class="env" type="box" size="0.035 0.035 {h / 2 - 0.02:.4f}" pos="{sx * (w / 2 - 0.035):.4f} {sy * (d / 2 - 0.035):.4f} {h / 2 - 0.02:.4f}" rgba="{rgba}"/>'
        for sx in (-1, 1)
        for sy in (-1, 1)
    )
    return f"""
    <body name="{o.instance_id}" pos="{x:.4f} {y:.4f} {z:.4f}" euler="0 0 {yaw_of(o.pose.quat):.5f}">
      <geom class="env" type="box" size="{w / 2:.4f} {d / 2:.4f} 0.02" pos="0 0 {h - 0.02:.4f}" rgba="{board}"/>
      <geom class="env" type="box" size="{w / 2:.4f} {d / 2:.4f} 0.02" pos="0 0 {h * 0.4:.4f}" rgba="{board}"/>{posts}
    </body>"""


def _pallet_xml(o: SceneObject) -> str:
    w, d, h = o.size_m
    x, y, z = o.pose.pos
    rgba = _rgba(o.color)
    runners = "".join(f'\n      <geom class="env" type="box" size="{w / 2:.4f} 0.07 {h / 2 - 0.011:.4f}" pos="0 {sy * (d / 2 - 0.07):.4f} {h / 2 - 0.011:.4f}" rgba="{rgba}"/>' for sy in (-1, 0, 1))
    return f"""
    <body name="{o.instance_id}" pos="{x:.4f} {y:.4f} {z:.4f}" euler="0 0 {yaw_of(o.pose.quat):.5f}">
      <geom class="env" type="box" size="{w / 2:.4f} {d / 2:.4f} 0.011" pos="0 0 {h - 0.011:.4f}" rgba="{rgba}"/>{runners}
    </body>"""


def _geom(shape: str, size, cls: str, rgba: str, mass: float | None) -> str:
    dims = f"{size[0] / 2:.4f} {size[2] / 2:.4f}" if shape == "cylinder" else f"{size[0] / 2:.4f} {size[1] / 2:.4f} {size[2] / 2:.4f}"
    m = f' mass="{mass:.4f}"' if mass else ""
    return f'<geom class="{cls}" type="{shape}" size="{dims}"{m} rgba="{rgba}"/>'


def scene_to_mjcf(scene: Scene, spares_per_item: int = 0) -> tuple[str, CellMeta]:
    arm = Arm.from_params(scene.robot.params)
    base_yaw = yaw_of(scene.robot.base_pose.quat)
    shelf = next((o for o in scene.objects if o.kind == "shelf"), None)
    meta = CellMeta(
        arm=arm,
        base_pos=scene.robot.base_pose.pos,
        base_yaw=base_yaw,
        shelf_pos=shelf.pose.pos if shelf else None,
        shelf_yaw=yaw_of(shelf.pose.quat) if shelf else 0.0,
        shelf_size=shelf.size_m if shelf else SHELF_SIZE,
        kinds={scene.robot.instance_id: "robot"},
    )
    bodies = [arm.mjcf(scene.robot.instance_id, scene.robot.base_pose.pos, base_yaw)]
    welds: list[str] = []

    def add_item(body: str, o: SceneObject, pos, spare: bool) -> None:
        bodies.append(
            f"""
    <body name="{body}" pos="{pos[0]:.4f} {pos[1]:.4f} {pos[2]:.4f}" euler="0 0 {yaw_of(o.pose.quat):.5f}">
      <freejoint/>
      {_geom(o.shape, o.size_m, "item", _rgba(o.color), o.mass_kg or 1.0)}
    </body>"""
        )
        welds.append(f'    <weld name="grip/{body}" body1="{scene.robot.instance_id}/cup" body2="{body}" active="false" solref="0.004 1"/>')
        meta.items.append(ItemMeta(body, o.name, o.asset_id, o.shape, o.size_m, o.mass_kg or 1.0, spare))
        meta.kinds[body] = "item"

    spare_srcs: dict[str, SceneObject] = {}
    for o in scene.objects:
        meta.kinds[o.instance_id] = o.kind
        x, y, z = o.pose.pos
        if o.kind == "shelf":
            bodies.append(_shelf_xml(o))
        elif o.kind == "pallet":
            bodies.append(_pallet_xml(o))
        elif o.kind == "fixture":
            bodies.append(f'\n    <body name="{o.instance_id}" pos="{x:.4f} {y:.4f} {z + o.size_m[2] / 2:.4f}" euler="0 0 {yaw_of(o.pose.quat):.5f}">\n      {_geom(o.shape, o.size_m, "env", _rgba(o.color), None)}\n    </body>')
        else:
            add_item(o.instance_id, o, (x, y, z + o.size_m[2] / 2 + 0.002), False)
            spare_srcs.setdefault(o.asset_id, o)
    for n, (asset_id, src) in enumerate(spare_srcs.items()):
        for k in range(spares_per_item):
            add_item(f"spare_{asset_id}_{k}", src, (PARK + 2 * n, PARK + 2 * k, src.size_m[2] / 2 + 0.002), True)

    xml = f"""<mujoco model="kone_cell_{scene.scene_id}">
  <compiler angle="radian" autolimits="true"/>
  <option timestep="0.002" integrator="implicitfast" cone="elliptic"/>
  <size nconmax="400"/>
  <default>
    <joint damping="20" armature="1"/>
    <default class="arm"><geom contype="0" conaffinity="0"/></default>
    <default class="cup"><geom contype="2" conaffinity="0" friction="1.2 0.01 0.001"/></default>
    <default class="env"><geom contype="1" conaffinity="1" friction="0.8 0.01 0.001"/></default>
    <default class="item"><geom contype="1" conaffinity="3" friction="0.8 0.01 0.001" condim="4"/></default>
  </default>
  <worldbody>
    <light pos="0 0 6" dir="0 0 -1" directional="true"/>
    <geom name="floor" class="env" type="plane" size="0 0 0.1" rgba="0.9 0.89 0.86 1"/>{"".join(bodies)}
  </worldbody>
  <equality>
{chr(10).join(welds)}
  </equality>
  <actuator>
{Arm.actuators()}
  </actuator>
</mujoco>
"""
    return xml, meta


GEOM_TYPES = {int(mujoco.mjtGeom.mjGEOM_BOX): "box", int(mujoco.mjtGeom.mjGEOM_CYLINDER): "cylinder", int(mujoco.mjtGeom.mjGEOM_CAPSULE): "capsule", int(mujoco.mjtGeom.mjGEOM_SPHERE): "sphere"}


def set_home(model: mujoco.MjModel, data: mujoco.MjData) -> None:
    for name, q in zip(["j1", "j2", "j3", "j4", "j5"], HOME):
        data.qpos[model.joint(name).qposadr[0]] = q
    data.ctrl[:5] = HOME
    mujoco.mj_forward(model, data)


def body_states(model: mujoco.MjModel, data: mujoco.MjData) -> dict[str, dict]:
    r = lambda a: [round(float(v), 4) for v in a]  # noqa: E731
    return {model.body(b).name: {"pos": r(data.xpos[b]), "quat": r(data.xquat[b])} for b in range(1, model.nbody)}


def render_manifest(model: mujoco.MjModel, data: mujoco.MjData, meta: CellMeta) -> dict:
    """Everything the browser needs to draw the cell: each body's geoms in its local frame, plus current poses."""
    bodies = []
    for b in range(1, model.nbody):
        name = model.body(b).name
        instance = name.split("/")[0]
        geoms = []
        for g in range(model.ngeom):
            if model.geom_bodyid[g] != b or int(model.geom_type[g]) not in GEOM_TYPES:
                continue
            geoms.append(
                {
                    "type": GEOM_TYPES[int(model.geom_type[g])],
                    "size": [round(float(v), 4) for v in model.geom_size[g]],
                    "pos": [round(float(v), 4) for v in model.geom_pos[g]],
                    "quat": [round(float(v), 5) for v in model.geom_quat[g]],
                    "rgba": [round(float(v), 3) for v in model.geom_rgba[g]],
                }
            )
        bodies.append({"name": name, "instance": instance, "kind": meta.kinds.get(instance, "robot"), "geoms": geoms})
    return {"schema": "render/v1", "bodies": bodies, "state": body_states(model, data)}


def preview(scene: Scene) -> tuple[str, dict]:
    """Compiled XML plus a static render manifest with the arm parked at home."""
    xml, meta = scene_to_mjcf(scene)
    model = mujoco.MjModel.from_xml_string(xml)
    data = mujoco.MjData(model)
    set_home(model, data)
    return xml, render_manifest(model, data, meta)
