import math

import mujoco
import numpy as np
import pytest

from app.contracts import BriefItem, WarehouseBrief
from app.sim.cell import CellSim, PlannerParams
from app.sim.practice import run_episode
from app.sim.robot import Arm, check_item
from app.sim.scene import default_scene, scene_to_mjcf

FAST = {"speed": 2.0, "descend_speed": 0.5, "clearance": 0.3, "settle_s": 0.3}


def scene(*items):
    items = items or (BriefItem(item_id="carton", name="carton", size_m=(0.4, 0.3, 0.25), mass_kg=6, count=2), BriefItem(item_id="reel", name="reel", shape="cylinder", size_m=(0.25, 0.25, 0.12), mass_kg=3, count=1))
    return default_scene("t", "", WarehouseBrief(floor_area_m2=1000, aisles=4, items=list(items)))


@pytest.mark.parametrize("target", [(1.5, 0.2, 0.4, 0.3), (0.3, 1.5, 1.3, -1.0), (-1.2, -0.8, 0.9, 2.0)])
def test_ik_matches_the_compiled_model(target):
    sc = scene()
    model = mujoco.MjModel.from_xml_string(scene_to_mjcf(sc)[0])
    data = mujoco.MjData(model)
    x, y, z, yaw = target
    q = Arm.from_params(sc.robot.params).ik(x, y, z, yaw)
    for j, v in zip(["j1", "j2", "j3", "j4", "j5"], q):
        data.qpos[model.joint(j).qposadr[0]] = v
    mujoco.mj_forward(model, data)
    site = model.site("tcp").id
    assert np.allclose(data.site_xpos[site], [x, y, z], atol=1e-4)
    rot = data.site_xmat[site].reshape(3, 3)
    assert rot[2, 2] == pytest.approx(-1, abs=1e-6)  # cup points straight down
    # The cup is flipped to face down, so its x axis reads yaw + 180 degrees; a box is symmetric under that.
    assert math.sin(math.atan2(rot[1, 0], rot[0, 0]) - yaw) == pytest.approx(0, abs=1e-6)


def test_out_of_reach_is_refused():
    assert Arm(1.1, 1.1).ik(3.0, 0, 0.5) is None


def test_longer_links_lower_the_payload():
    assert Arm(1.3, 1.3).payload_kg < Arm(0.9, 0.9).payload_kg


def test_items_outside_the_envelope_are_rejected_with_a_reason():
    sc = scene(BriefItem(item_id="big", name="big", size_m=(1.0, 0.5, 0.5), mass_kg=5), BriefItem(item_id="heavy", name="heavy", size_m=(0.4, 0.3, 0.3), mass_kg=60), BriefItem(item_id="ok", name="ok", size_m=(0.4, 0.3, 0.3), mass_kg=5))
    big, heavy, ok = sc.brief.items
    assert not big.accepted and "80 cm" in big.reject_reason
    assert not heavy.accepted and "payload" in heavy.reject_reason
    assert ok.accepted and {o.asset_id for o in sc.objects if o.kind == "item"} == {"ok"}
    assert check_item((0.15, 0.04, 0.02), 0.05, Arm(1.1, 1.1))


def test_brief_mass_is_the_mass_in_the_physics():
    sc = scene(BriefItem(item_id="a", name="a", size_m=(0.3, 0.3, 0.2), mass_kg=0.21, count=1))
    model = mujoco.MjModel.from_xml_string(scene_to_mjcf(sc)[0])
    assert model.body_mass[model.body("a_0").id] == pytest.approx(0.21)


def test_planner_shelves_everything():
    result = run_episode(scene().model_dump_json(by_alias=True), FAST, seed=1, disturbed=False)
    assert result.shelved == result.expected == 3 and result.drops == 0


def test_planner_goes_after_a_dragged_item():
    sim = CellSim(scene(), PlannerParams(**FAST))
    while sim.held is None:
        sim.step()
    body = sim.items[sim.held].body
    sim.drag(body, [1.0, -1.0, 0.5])  # pulled off the cup by the cursor
    assert sim.held is None
    for _ in range(100):
        sim.step()
    sim.drop(body)
    for _ in range(50 * 40):
        sim.step()
    assert sim.shelved(sim.index(body)) and sim.planner.status()["items_shelved"] == 3


def test_grasp_does_not_teleport_the_item():
    sim = CellSim(scene(), PlannerParams(**FAST))
    while sim.held is None:
        sim.step()
    before = sim.data.xpos[sim.body[sim.held]].copy()
    sim.step()
    assert np.linalg.norm(sim.data.xpos[sim.body[sim.held]] - before) < 0.02
