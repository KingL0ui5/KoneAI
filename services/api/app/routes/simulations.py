"""Scenes: prompt -> brief -> robot cell, and the ops that edit it."""

from __future__ import annotations

import math

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from app import store
from app.config import is_real, settings
from app.contracts import PaletteAsset, Pose, Scene, SceneObject, SceneOp, SceneOps
from app.integrations import keenable
from app.jobs import queue
from app.jobs.pricing import config_hash
from app.llm.generate import brief_from_prompt
from app.sim.robot import ARM_PRESETS, MAX_SIZE_M, MIN_FACE_M, TORQUE_LIMIT, Arm, check_item
from app.sim.scene import ITEM_COLORS, MAX_ITEMS, apply_checks, default_scene, item_object, layout_items, preview, support_z, yaw_of

router = APIRouter(prefix="/api")

CELL_HALF = 3.5

# Fixtures that ship with the editor. Their sizes are ours, not sourced.
BUILTIN_ASSETS = [
    PaletteAsset(asset_id="builtin_bollard", name="Safety bollard", kind="fixture", shape="cylinder", size_m=(0.14, 0.14, 1.0), mass_kg=1, color="#f5c518"),
    PaletteAsset(asset_id="builtin_barrier", name="Barrier block", kind="fixture", shape="box", size_m=(1.2, 0.3, 0.5), mass_kg=1, color="#9ca3af"),
]


def load_scene(scene_id: str) -> Scene:
    data = store.load("scenes", scene_id)
    if data is None:
        raise HTTPException(404, "Scene not found")
    return Scene.model_validate(data)


def save_scene(scene: Scene) -> None:
    store.save("scenes", scene.scene_id, scene.model_dump(by_alias=True))


def bundle(scene: Scene) -> dict:
    _, render = preview(scene)
    arm = Arm.from_params(scene.robot.params)
    job = queue.latest(scene.scene_id)
    done = queue.latest(scene.scene_id, done_only=True)
    return {
        "scene": scene.model_dump(by_alias=True),
        "render": render,
        "robot": {
            "payload_kg": arm.payload_kg,
            "reach_m": round(arm.reach, 2),
            "presets": ARM_PRESETS,
            "shoulder_torque_limit_nm": TORQUE_LIMIT["j2"],
            "limits": {"min_face_m": MIN_FACE_M, "max_size_m": MAX_SIZE_M},
        },
        "builtin_assets": [a.model_dump() for a in BUILTIN_ASSETS],
        "config_hash": config_hash(scene),
        "practice": {"latest": _job_summary(job), "ready": done is not None, "stale": done is not None and done["config_hash"] != config_hash(scene)},
        "services": {"keenable": "api key" if is_real(settings().keenable_api_key) else "keyless public endpoints", "llm": is_real(settings().llm_api_key)},
    }


def _job_summary(job: dict | None) -> dict | None:
    return job and {k: job.get(k) for k in ("job_id", "status", "config_hash", "created_at")}


class CreateScene(BaseModel):
    scene_id: str
    prompt: str = ""


@router.post("/scenes")
async def create_scene(body: CreateScene) -> dict:
    scene_id = "".join(c for c in body.scene_id if c.isalnum() or c in "-_")[:40]
    if not scene_id:
        raise HTTPException(400, "Invalid scene id")
    existing = store.load("scenes", scene_id)
    if existing and (not body.prompt or existing.get("prompt") == body.prompt):
        return bundle(Scene.model_validate(existing))
    scene = default_scene(scene_id, body.prompt, await brief_from_prompt(body.prompt))
    save_scene(scene)
    return bundle(scene)


@router.get("/scenes/{scene_id}")
def get_scene(scene_id: str) -> dict:
    return bundle(load_scene(scene_id))


@router.get("/scenes/{scene_id}/mjcf", response_class=PlainTextResponse)
def get_mjcf(scene_id: str) -> str:
    return preview(load_scene(scene_id))[0]


@router.post("/scenes/{scene_id}/items/{item_id}/lookup")
async def lookup_item(scene_id: str, item_id: str, refresh: bool = False) -> dict:
    """Replaces an item's estimated size and weight with figures from a real product page, when one states them."""
    scene = load_scene(scene_id)
    name = next((i.name for i in scene.brief.items if i.item_id == item_id), None)
    if name is None:
        raise HTTPException(404, "Item not in the brief")
    # "Try another page" skips the source already shown, so a wrong-looking figure can be replaced.
    used = next((i.source_url for i in scene.brief.items if i.item_id == item_id), None)
    spec = await keenable.lookup_spec(name, use_cache=not refresh, exclude=(used,) if refresh and used else ())

    scene = load_scene(scene_id)  # re-read: other lookups may have finished while this one was waiting
    item = next((i for i in scene.brief.items if i.item_id == item_id), None)
    if item is None:
        raise HTTPException(404, "Item not in the brief")
    item.lookup_status, item.lookup_note = spec.status, spec.note
    if spec.status == "sourced":
        notes = []
        if spec.mass_kg is not None:
            item.mass_kg, item.mass_estimated = spec.mass_kg, False
        else:
            notes.append("the page states no weight, so the weight is still an estimate")
        if spec.size_m is not None and item.size_source != "prompt":
            item.size_m, item.size_source, item.shape = spec.size_m, "keenable", spec.shape or item.shape
        elif spec.size_m is None and item.size_source != "prompt":
            notes.append("the page states no full dimensions, so the size is still an estimate")
        item.source_url, item.source_title, item.retrieved_at, item.evidence = spec.source_url, spec.source_title, spec.retrieved_at, spec.evidence
        item.lookup_note = "; ".join(notes) or None
    apply_checks(scene)
    layout_items(scene)
    scene.revision += 1
    save_scene(scene)
    return bundle(scene)


def _find(scene: Scene, instance_id: str) -> SceneObject:
    o = next((o for o in scene.objects if o.instance_id == instance_id), None)
    if o is None:
        raise HTTPException(404, f"No object {instance_id}")
    return o


def _clamp(v: float) -> float:
    return round(min(CELL_HALF, max(-CELL_HALF, v)), 4)


def _half(o: SceneObject, yaw: float) -> tuple[float, float]:
    c, s = abs(math.cos(yaw)), abs(math.sin(yaw))
    return (o.size_m[0] * c + o.size_m[1] * s) / 2, (o.size_m[0] * s + o.size_m[1] * c) / 2


def apply_op(scene: Scene, op: SceneOp) -> None:
    if op.op == "move_object":
        if op.pose is None or op.target is None:
            raise HTTPException(400, "move_object needs target and pose")
        x, y = _clamp(op.pose.pos[0]), _clamp(op.pose.pos[1])
        if op.target == scene.robot.instance_id:
            scene.robot.base_pose = Pose(pos=(x, y, 0), quat=op.pose.quat)
            return
        o = _find(scene, op.target)
        yaw = yaw_of(op.pose.quat)
        if o.kind == "item":
            o.pose = Pose(pos=(x, y, support_z(scene, x, y, _half(o, yaw), ignore=o.instance_id)), quat=op.pose.quat)
            return
        # Things resting on a shelf or pallet travel with it.
        ox, oy, _ = o.pose.pos
        hx, hy = _half(o, yaw_of(o.pose.quat))
        dyaw = yaw - yaw_of(o.pose.quat)
        c, s = math.cos(dyaw), math.sin(dyaw)
        for r in scene.objects:
            if r.kind == "item" and abs(r.pose.pos[0] - ox) <= hx and abs(r.pose.pos[1] - oy) <= hy and r.pose.pos[2] >= o.size_m[2] - 0.05:
                dx, dy = r.pose.pos[0] - ox, r.pose.pos[1] - oy
                ryaw = yaw_of(r.pose.quat) + dyaw
                r.pose = Pose(pos=(round(x + c * dx - s * dy, 4), round(y + s * dx + c * dy, 4), r.pose.pos[2]), quat=(math.cos(ryaw / 2), 0, 0, math.sin(ryaw / 2)))
        o.pose = Pose(pos=(x, y, 0), quat=op.pose.quat)
    elif op.op == "add_object":
        if op.pose is None or op.asset_id is None:
            raise HTTPException(400, "add_object needs asset_id and pose")
        x, y = _clamp(op.pose.pos[0]), _clamp(op.pose.pos[1])
        n = len(scene.objects)
        while any(o.instance_id == f"{op.asset_id}_{n}" for o in scene.objects):
            n += 1
        brief_item = next((i for i in scene.brief.items if i.item_id == op.asset_id), None)
        asset = next((a for a in [*scene.assets, *BUILTIN_ASSETS] if a.asset_id == op.asset_id), None)
        src = brief_item or asset
        if src is None:
            raise HTTPException(404, f"No asset {op.asset_id}")
        if brief_item is not None and not brief_item.accepted:
            raise HTTPException(422, f"The robot can't handle this item: {brief_item.reject_reason}")
        if brief_item is not None or asset.kind == "item":
            if sum(o.kind == "item" for o in scene.objects) >= MAX_ITEMS:
                raise HTTPException(422, f"The cell holds at most {MAX_ITEMS} items")
            color = ITEM_COLORS[[i.item_id for i in scene.brief.items].index(op.asset_id) % len(ITEM_COLORS)] if brief_item else asset.color
            half = (src.size_m[0] / 2, src.size_m[1] / 2)
            scene.objects.append(item_object(f"{op.asset_id}_{n}", src, (x, y, support_z(scene, x, y, half)), color))
        else:
            scene.objects.append(
                SceneObject(instance_id=f"{op.asset_id}_{n}", kind="fixture", asset_id=asset.asset_id, name=asset.name, pose=Pose(pos=(x, y, 0)), shape=asset.shape, size_m=asset.size_m, color=asset.color, source_url=asset.source_url, source_title=asset.source_title, retrieved_at=asset.retrieved_at, evidence=asset.evidence)
            )
    elif op.op == "remove_object":
        o = _find(scene, op.target or "")
        if o.kind in ("shelf", "pallet"):
            raise HTTPException(422, "The shelf and the inbound pallet are part of the task and can't be removed")
        scene.objects.remove(o)
    elif op.op == "set_param":
        if op.param not in ARM_PRESETS or op.value not in ARM_PRESETS[op.param]:
            raise HTTPException(422, f"{op.param} must be one of {ARM_PRESETS.get(op.param or '', [])}")
        scene.robot.params[op.param] = op.value
        before = {i.item_id: i.accepted for i in scene.brief.items}
        apply_checks(scene)
        if before != {i.item_id: i.accepted for i in scene.brief.items}:
            layout_items(scene)
    elif op.op == "set_brief":
        patch = op.patch or {}
        if "floor_area_m2" in patch:
            scene.brief.floor_area_m2 = min(20000.0, max(100.0, float(patch["floor_area_m2"])))
        if "aisles" in patch:
            scene.brief.aisles = min(20, max(1, int(patch["aisles"])))
    elif op.op == "set_item":
        item = next((i for i in scene.brief.items if i.item_id == op.target), None)
        if item is None:
            raise HTTPException(404, "Item not in the brief")
        if "count" in (op.patch or {}):
            item.count = min(8, max(1, int(op.patch["count"])))
            layout_items(scene)


@router.post("/scenes/{scene_id}/ops")
def scene_ops(scene_id: str, body: SceneOps) -> dict:
    scene = load_scene(scene_id)
    if body.base_revision != scene.revision:
        raise HTTPException(409, f"Stale revision {body.base_revision}; the scene is at {scene.revision}")
    for op in body.ops:
        apply_op(scene, op)
    scene.revision += 1
    save_scene(scene)
    return bundle(scene)


def item_check(size, mass: float, scene: Scene) -> str | None:
    return check_item(size, mass, Arm.from_params(scene.robot.params))
