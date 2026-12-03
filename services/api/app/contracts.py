"""Shared data contracts. Units are SI, coordinates follow MuJoCo (z up, quaternions [w, x, y, z])."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

Vec3 = tuple[float, float, float]
Quat = tuple[float, float, float, float]


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Sourced(BaseModel):
    """Where a physical fact came from. Estimates carry no source_url."""

    source_url: str | None = None
    source_title: str | None = None
    retrieved_at: str | None = None
    evidence: str | None = None


class BriefItem(Sourced):
    item_id: str
    name: str
    shape: Literal["box", "cylinder"] = "box"
    # Full extents in metres, lying flat: [length, width, height]; cylinders are [diameter, diameter, height].
    size_m: Vec3
    mass_kg: float = Field(gt=0)
    mass_estimated: bool = True
    size_source: Literal["prompt", "keenable", "estimate"] = "estimate"
    lookup_status: Literal["pending", "sourced", "not_found", "error", "skipped"] = "pending"
    lookup_note: str | None = None
    count: int = Field(default=3, ge=1, le=8)
    accepted: bool = True
    reject_reason: str | None = None


class BriefTask(BaseModel):
    template_id: str = "shelve_boxes_v1"
    source: str = "inbound_pallet"
    target: str = "shelf"


class WarehouseBrief(BaseModel):
    schema_: Literal["warehouse_brief/v1"] = Field(default="warehouse_brief/v1", alias="schema")
    floor_area_m2: float = Field(gt=0)
    aisles: int = Field(ge=1)
    shelf_rows_per_aisle: int = Field(default=2, ge=1)
    items: list[BriefItem]
    task: BriefTask = BriefTask()
    assumptions: list[str] = []
    parsed_by: Literal["llm", "rules"] = "rules"

    model_config = {"populate_by_name": True}


class Pose(BaseModel):
    pos: Vec3
    quat: Quat = (1.0, 0.0, 0.0, 0.0)


class RobotInstance(BaseModel):
    instance_id: str = "robot_0"
    asset_id: str = "arm_palletiser_class"
    params: dict[str, float]
    base_pose: Pose


class SceneObject(Sourced):
    instance_id: str
    kind: Literal["shelf", "pallet", "item", "fixture"]
    asset_id: str
    name: str
    pose: Pose
    shape: Literal["box", "cylinder"] = "box"
    size_m: Vec3
    mass_kg: float | None = None
    color: str = "#c9a26b"


class PaletteAsset(Sourced):
    """A warehouse piece that can be dragged into the cell. Sourced ones come from a Keenable lookup."""

    asset_id: str
    name: str
    kind: Literal["item", "fixture"]
    shape: Literal["box", "cylinder"] = "box"
    size_m: Vec3
    mass_kg: float
    mass_estimated: bool = True
    color: str = "#94a3b8"


class Scene(BaseModel):
    schema_: Literal["scene/v1"] = Field(default="scene/v1", alias="schema")
    scene_id: str
    revision: int = 1
    prompt: str = ""
    brief: WarehouseBrief
    robot: RobotInstance
    objects: list[SceneObject]
    assets: list[PaletteAsset] = []
    task: dict = {"template_id": "shelve_boxes_v1", "params": {"source": "pallet_0", "place_zone": "shelf_0"}}

    model_config = {"populate_by_name": True}


class SceneOp(BaseModel):
    op: Literal["add_object", "remove_object", "move_object", "set_param", "set_brief", "set_item"]
    target: str | None = None
    pose: Pose | None = None
    asset_id: str | None = None
    param: str | None = None
    value: float | None = None
    patch: dict | None = None
    reason: str | None = None


class SceneOps(BaseModel):
    schema_: Literal["scene_op/v1"] = Field(default="scene_op/v1", alias="schema")
    base_revision: int
    ops: list[SceneOp]

    model_config = {"populate_by_name": True}
