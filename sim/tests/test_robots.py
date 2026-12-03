"""Robots other than the SO-101 arm: the catalogue, Menagerie-based scenes, view-only robots and the TidyBot.

Everything that needs a MuJoCo Menagerie checkout is skipped when there is none.
"""

import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from kone_sim import server
from kone_sim.robots import ROBOTS, SO101, compile_mjcf, menagerie_dir, menu, robot_spec
from kone_sim.scene import brief_to_scene, config_hash, scene_to_mjcf
from kone_sim.station import HoldSim, StationSim, make_sim, run_episode

needs_menagerie = pytest.mark.skipif(not (menagerie_dir() / "stanford_tidybot").exists(), reason="no MuJoCo Menagerie checkout")

BRIEF = {
    "schema": "warehouse_brief/v1", "floor_area_m2": 2000, "aisles": 8, "shelf_rows_per_aisle": 2,
    "items": [
        {"item_id": "phone_case", "shape": "box", "size_m": [0.15, 0.08, 0.02], "mass_kg": 0.05, "mass_estimated": True},
        {"item_id": "cable_reel", "shape": "cylinder", "size_m": [0.10, 0.10, 0.04], "mass_kg": 0.2, "mass_estimated": True},
        {"item_id": "small_box", "shape": "box", "size_m": [0.12, 0.10, 0.06], "mass_kg": 0.15, "mass_estimated": True},
    ],
    "task": {"template_id": "pick_place_v1", "from": "tote", "to": "shipping_carton"},
}
MENAGERIE = [r.asset_id for r in ROBOTS.values() if r.model_dir]
VIEW_ONLY = [r.asset_id for r in ROBOTS.values() if r.role == "view_only"]


def test_catalogue_and_default_robot():
    assert robot_spec(None).asset_id == SO101 and [r["asset_id"] for r in menu()][0] == SO101
    assert brief_to_scene(BRIEF)["robot"]["asset_id"] == SO101
    assert isinstance(make_sim(brief_to_scene(BRIEF)), StationSim)
    with pytest.raises(ValueError, match="unsupported robot"):
        brief_to_scene(BRIEF, robot="r2d2")


@needs_menagerie
@pytest.mark.parametrize("robot", MENAGERIE)
def test_menagerie_scene_compiles_and_lists_its_meshes(robot):
    scene = brief_to_scene(BRIEF, robot=robot)
    xml = scene_to_mjcf(scene)
    m = compile_mjcf(xml)
    names = {m.body(b).name for b in range(1, m.nbody)}
    station = {o["instance_id"] for o in scene["objects"]}
    assert station <= names and all(n.startswith("robot_0/") for n in names - station)
    assert str(menagerie_dir()) not in xml  # the MJCF (and its hash) is the same on every machine
    assert config_hash(scene) == f"{robot}_pick_place_v1"

    sim = make_sim(scene)
    manifest = json.loads(json.dumps(sim.manifest()))
    mesh_geoms = [g for name, geoms in manifest["bodies"].items() if name.startswith("robot_0/") for g in geoms if g["type"] == "mesh"]
    assert mesh_geoms and all(g["mesh"] in manifest["meshes"] for g in mesh_geoms)
    assert len(sim.mesh_buffer()) == manifest["mesh_bytes"]
    for span in manifest["meshes"].values():
        assert span["vertices"][0] + 4 * span["vertices"][1] <= manifest["mesh_bytes"]
        assert span["faces"][0] + 4 * span["faces"][1] <= manifest["mesh_bytes"]
    assert set(manifest["bodies"]) - {"world"} <= set(sim.state()["bodies"])


@needs_menagerie
@pytest.mark.parametrize("robot", VIEW_ONLY)
def test_view_only_robot_stands_pinned(robot):
    sim = make_sim(brief_to_scene(BRIEF, robot=robot))
    assert isinstance(sim, HoldSim)
    root = next(b for b in range(1, sim.model.nbody) if sim.model.body(b).name.startswith("robot_0/"))
    assert sim.model.body_dofnum[root] == 0  # the floating base was removed
    height = float(sim.data.xpos[root][2])
    for _ in range(150):
        sim.step()
    status = json.loads(json.dumps(sim.state()))["status"]
    assert (status["phase"], status["items_packed"], status["items_total"]) == ("standing", 0, 3)
    assert not np.isnan(sim.data.qpos).any() and float(sim.data.xpos[root][2]) == pytest.approx(height)
    sim.apply_input({"events": [{"type": "drag", "body": "part_0", "target_pos": [0.3, 0.0, 0.9]}]})  # the station is still live
    adr = sim.items["part_0"]["qadr"]
    assert np.allclose(sim.data.qpos[adr:adr + 3], [0.3, 0.0, 0.9])


@needs_menagerie
def test_view_only_robot_has_nothing_to_validate():
    report = server.validate(brief_to_scene(BRIEF, robot="spot_arm"), episodes=50)
    assert not report["overall_pass"] and report["tests"] == [] and "view only" in report["error"]


@needs_menagerie
def test_tidybot_drives_between_the_benches_and_packs_everything():
    sim = make_sim(brief_to_scene(BRIEF, robot="tidybot"))
    base_y, held = [], set()
    for _ in range(int(sim.MAX_EPISODE_S * 50)):
        sim.step()
        base_y.append(float(sim.data.qpos[sim.qadr[1]]))
        held.add(sim.held)
        if len(sim.packed()) == 3 and sim.held is None:
            break
    assert len(sim.packed()) == 3 and sim.misses == 0
    assert held == {None, "part_0", "part_1", "part_2"}  # each item was carried by the grasp weld
    assert max(base_y) > 0.5 and min(base_y) < -0.5  # it drove to both benches
    carton = next(o["pose"]["pos"] for o in sim.scene["objects"] if o["instance_id"] == "carton_0")
    assert np.linalg.norm(sim.carton_pos() - carton) < 0.03  # without shoving the carton around


@needs_menagerie
def test_tidybot_goes_after_a_dragged_item_and_keeps_its_pose_across_a_spawn():
    sim = make_sim(brief_to_scene(BRIEF, robot="tidybot"))
    while sim.phase != "reaching":
        sim.step()
    target = sim.target
    sim.apply_input({"events": [{"type": "drag", "body": target, "target_pos": [0.3, 1.2, 0.6]}]})
    sim.step()
    sim.step()  # the controller sees the new position one tick after the drag
    assert sim.phase == "driving"  # the cycle restarted for the item's new place
    base = sim.data.qpos[sim.qadr[:3]].copy()
    sim.apply_input({"events": [{"type": "spawn", "item_id": "cable_reel"}]})
    assert len(sim.items) == 4 and np.allclose(sim.data.qpos[sim.qadr[:3]], base, atol=1e-6)


@needs_menagerie
def test_tidybot_validation_episodes():
    results = [run_episode(brief_to_scene(BRIEF, robot="tidybot"), seed) for seed in range(3)]
    assert sum(r["packed"] for r in results) >= 7  # of 9 items


@needs_menagerie
def test_sim_server_serves_the_mesh_buffer_with_the_session_token():
    scene = brief_to_scene(BRIEF, robot="tidybot")
    with TestClient(server.app) as client:
        internal = {"X-Internal-Token": server.SECRET}
        assert client.post("/sessions", json={"session_id": "sess_t", "scene": scene}, headers=internal).json()["controller"] == "scripted_mobile_picker_v1"
        token = server.sign("sess_t", 2**31)
        blob = client.get(f"/sessions/sess_t/meshes?token={token}")
        assert blob.status_code == 200 and len(blob.content) == server.sessions["sess_t"]["sim"].manifest()["mesh_bytes"]
        assert client.get("/sessions/sess_t/meshes?token=nope").status_code == 401
        bad = {**scene, "robot": {**scene["robot"], "asset_id": "r2d2"}}
        assert client.post("/sessions", json={"session_id": "sess_bad", "scene": bad}, headers=internal).status_code == 422
        server.sessions.clear()
