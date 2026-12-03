"""Menagerie arms in the station. Skipped for arms whose model files have not been fetched (scripts/fetch_menagerie.py)."""

import pytest

from kone_sim.scene import ARMS, DEFAULT_ROBOT, brief_to_scene, mjcf_sha256, supported_robots
from kone_sim.station import StationSim, run_episode

BRIEF = {"schema": "warehouse_brief/v1", "floor_area_m2": 40, "aisles": 2, "shelf_rows_per_aisle": 2, "source": "test",
         "task": {"template_id": "pick_place_v1", "from": "tote", "to": "shipping_carton"}, "assumptions": [],
         "items": [{"item_id": "well_plate", "shape": "box", "size_m": [0.128, 0.085, 0.014], "mass_kg": 0.046, "mass_estimated": True, "accepted": True},
                   {"item_id": "tube_rack", "shape": "box", "size_m": [0.10, 0.06, 0.05], "mass_kg": 0.12, "mass_estimated": True, "accepted": True}]}
FETCHED = [a for a in supported_robots() if a != DEFAULT_ROBOT]


def scene(arm):
    s = brief_to_scene(BRIEF, "menagerie_test")
    s["robot"]["model"] = arm
    return s


def test_default_arm_is_always_supported_and_unready_arms_are_not():
    assert supported_robots()[0] == DEFAULT_ROBOT
    assert not any(not ARMS[a].get("ready", True) for a in FETCHED)


@pytest.mark.parametrize("arm", FETCHED)
def test_arm_is_drawn_from_its_meshes_and_streamed_by_name(arm):
    sim = StationSim(scene(arm), controller=False)
    man, state = sim.manifest(), sim.state()
    geoms = [g for name, gs in man["bodies"].items() if name.startswith("robot_0/") for g in gs]
    assert geoms and all(g["type"] != "mesh" or g["mesh"] in man["meshes"] for g in geoms)
    assert any(g["type"] == "mesh" for g in geoms) and man["robot"] == arm
    assert all(name in state["bodies"] for name in man["bodies"] if name != "world")
    assert state["status"]["phase"] == "parked"


@pytest.mark.parametrize("arm", FETCHED)
def test_arm_packs_every_item(arm):
    result = run_episode(scene(arm), seed=0)
    assert result["success"] and result["limit_hits"] == 0, result


@pytest.mark.parametrize("arm", FETCHED)
def test_each_arm_gets_its_own_test_report(arm):
    assert mjcf_sha256(scene(arm)) != mjcf_sha256(brief_to_scene(BRIEF, "menagerie_test"))
