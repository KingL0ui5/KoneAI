"""Packing station: scene compiler, kinematics, the live sim contracts and the scripted controller."""

import mujoco
import numpy as np
import pytest

from kone_sim.scene import ARM_ASSET, arm_feasible, brief_to_scene, check_item, config_hash, scene_to_mjcf
from kone_sim.station import StationSim, run_episode

BRIEF = {
    "schema": "warehouse_brief/v1", "floor_area_m2": 2000, "aisles": 8, "shelf_rows_per_aisle": 2,
    "items": [
        {"item_id": "phone_case", "shape": "box", "size_m": [0.15, 0.08, 0.02], "mass_kg": 0.05, "mass_estimated": True},
        {"item_id": "cable_reel", "shape": "cylinder", "size_m": [0.10, 0.10, 0.04], "mass_kg": 0.2, "mass_estimated": True},
        {"item_id": "small_box", "shape": "box", "size_m": [0.12, 0.10, 0.06], "mass_kg": 0.15, "mass_estimated": True},
        {"item_id": "large_box", "shape": "box", "size_m": [0.40, 0.30, 0.30], "mass_kg": 3.0, "mass_estimated": True},
    ],
    "task": {"template_id": "pick_place_v1", "from": "tote", "to": "shipping_carton"},
}


@pytest.fixture(scope="module")
def scene():
    return brief_to_scene(BRIEF, scene_id="scene_test")


def test_item_envelope():
    assert check_item(BRIEF["items"][0])["accepted"]
    big = check_item(BRIEF["items"][3])
    assert not big["accepted"] and "15 cm" in big["reject_reason"]
    assert not check_item({**BRIEF["items"][0], "mass_kg": 0.8})["accepted"]


def test_scene_uses_presets_and_only_accepted_items(scene):
    for name, value in scene["robot"]["params"].items():
        assert value in ARM_ASSET["params"][name]["options"]
    assert [o["asset_id"] for o in scene["objects"] if o["asset_id"].startswith("item_")] == \
        ["item_phone_case", "item_cable_reel", "item_small_box"]
    assert config_hash(scene).startswith("so101_u")


def test_mjcf_compiles_with_six_position_servos(scene):
    model = mujoco.MjModel.from_xml_string(scene_to_mjcf(scene))
    assert model.nu == 6
    assert model.neq == 3  # one grasp-assist weld per item


def test_ik_puts_the_tool_on_target(scene):
    sim = StationSim(scene)
    for target in ([0.2, 0.1, 0.80], [0.1, -0.2, 0.90], [0.15, 0.25, 0.78]):
        assert arm_feasible(sim.l1, sim.l2, *(np.array(target) - sim.base))
        sim.data.qpos[sim.jadr] = sim.ik(np.array(target), 0.0, 0.9)
        mujoco.mj_forward(sim.model, sim.data)
        assert np.allclose(sim.tcp(), target, atol=2e-3)


def test_contract_messages(scene):
    sim = StationSim(scene, session_id="sess_test")
    sim.step()
    manifest, state = sim.manifest(), sim.state()
    assert manifest["schema"] == "sim_manifest/v1" and state["schema"] == "sim_state/v1"
    assert set(manifest["draggable"]) == {"part_0", "part_1", "part_2", "carton_0"}
    assert set(manifest["bodies"]) - {"world"} <= set(state["bodies"])
    assert state["status"]["items_total"] == 3


def test_inputs_drag_spawn_reset(scene):
    sim = StationSim(scene)
    sim.apply_input({"events": [{"type": "drag", "body": "part_0", "target_pos": [0.3, 0.0, 0.9]}]})
    adr = sim.items["part_0"]["qadr"]
    assert np.allclose(sim.data.qpos[adr:adr + 3], [0.3, 0.0, 0.9])
    arm = [float(sim.data.qpos[a]) for a in sim.jadr]
    sim.apply_input({"events": [{"type": "spawn", "item_id": "cable_reel"}, {"type": "spawn", "item_id": "large_box"}]})
    assert len(sim.items) == 4  # the rejected item cannot be spawned
    assert np.allclose([sim.data.qpos[a] for a in sim.jadr], arm)  # the arm keeps its pose across the rebuild
    sim.apply_input({"events": [{"type": "reset"}]})
    assert sim.data.time == 0.0


def test_controller_packs_everything(scene):
    results = [run_episode(scene, seed) for seed in range(4)]
    assert sum(r["success"] for r in results) >= 3
    assert sum(r["limit_hits"] for r in results) == 0


def test_controller_recovers_from_disturbance(scene):
    results = [run_episode(scene, seed, "live_disturbance") for seed in range(4)]
    assert sum(r["packed"] for r in results) >= 9  # of 12 items
