"""Labware as scene objects: placement, the scene compiler, the live sim (manifest, state, drags) and the controller."""

import copy
import json
from pathlib import Path

import mujoco
import numpy as np
import pytest

from kone_sim.scene import (DEFAULT_ROBOT, LAYOUT_HI, LAYOUT_LO, MAX_LABWARE, TABLE_Z, add_labware, apply_layout, brief_to_scene,
                            mjcf_sha256, remove_labware, scene_model, scene_to_mjcf, supported_robots)
from kone_sim.station import StationSim, run_episode

BRIEF = {"schema": "warehouse_brief/v1", "floor_area_m2": 40, "aisles": 2, "shelf_rows_per_aisle": 2,
         "task": {"template_id": "pick_place_v1", "from": "tote", "to": "shipping_carton"},
         "items": [{"item_id": "cable_reel", "shape": "cylinder", "size_m": [0.10, 0.10, 0.04], "mass_kg": 0.2, "mass_estimated": True},
                   {"item_id": "small_box", "shape": "box", "size_m": [0.12, 0.10, 0.06], "mass_kg": 0.15, "mass_estimated": True}]}
PLATE = json.loads((Path(__file__).resolve().parents[2] / "contracts" / "labware_spec.example.json").read_text())
RACK = {"schema": "labware_spec/v1", "id": "rack_15ml", "name": "15 mL tube rack", "kind": "tube_rack", "size_m": [0.1276, 0.0856, 0.078],
        "grid": {"rows": 4, "cols": 6, "pitch_m": 0.02, "hole_diameter_m": None, "depth_m": None},
        "source": {"url": "https://example.com/rack", "title": "rack", "retrieved_at": None, "method": "default"}, "confidence": "default"}
MENAGERIE = [a for a in supported_robots() if a != DEFAULT_ROBOT]


@pytest.fixture(scope="module")
def base():
    return brief_to_scene(BRIEF, scene_id="scene_labware")


@pytest.fixture(scope="module")
def scene(base):
    return add_labware(add_labware(base, PLATE), RACK, name="My rack", source_url="https://example.com/mine")


def _labware(scene):
    return [o for o in scene["objects"] if o["asset_id"] == "labware"]


def _rect(o):
    size = o["params"]["spec"]["size_m"] if o["asset_id"] == "labware" else o["params"]["size"]
    return (*o["pose"]["pos"][:2], size[0] / 2, size[1] / 2)


def _overlap(a, b):
    return abs(a[0] - b[0]) < a[2] + b[2] and abs(a[1] - b[1]) < a[3] + b[3]


def test_scene_object_and_ids(base, scene):
    assert not _labware(base) and [o["instance_id"] for o in _labware(scene)] == ["labware_0", "labware_1"]
    plate, rack = _labware(scene)
    assert plate["pose"]["pos"][2] == TABLE_Z and plate["pose"]["quat"] == [1, 0, 0, 0]
    assert plate["params"] == {"spec": PLATE, "name": "96-well plate", "source_url": PLATE["source"]["url"]}
    assert rack["params"]["name"] == "My rack" and rack["params"]["source_url"] == "https://example.com/mine"
    assert mjcf_sha256(scene) != mjcf_sha256(base)
    assert scene["task"]["params"]["pick_objects"] == base["task"]["params"]["pick_objects"]


def test_compiles_with_visible_layer_not_colliding(scene):
    m = mujoco.MjModel.from_xml_string(scene_to_mjcf(scene))
    for n in ("labware_0", "labware_1"):
        bid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, n)
        geoms = [g for g in range(m.ngeom) if m.geom_bodyid[g] == bid]
        assert bid > 0 and mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"{n}/free") >= 0
        assert {int(m.geom_group[g]) for g in geoms} == {1, 3}
        for g in geoms:
            if m.geom_group[g] == 1:
                assert m.geom_contype[g] == 0 and m.geom_conaffinity[g] == 0 and m.geom_rgba[g][3] > 0
            else:
                assert m.geom_contype[g] == 1 and m.geom_rgba[g][3] == 0


def test_manifest_and_state(scene):
    sim = StationSim(scene, controller=False)
    man, state = sim.manifest(), sim.state()
    assert man["labware"] == {"labware_0": {"name": "96-well plate", "kind": "well_plate", "source_url": PLATE["source"]["url"]},
                              "labware_1": {"name": "My rack", "kind": "tube_rack", "source_url": "https://example.com/mine"}}
    assert {"labware_0", "labware_1"} <= set(man["draggable"]) and not set(man["labware"]) & set(sim.items)
    m = sim.model
    for n in man["labware"]:
        bid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, n)
        visible = sum(1 for g in range(m.ngeom) if m.geom_bodyid[g] == bid and m.geom_group[g] == 1)
        assert len(man["bodies"][n]) == visible and all(g["rgba"][3] > 0 for g in man["bodies"][n])
        assert abs(state["bodies"][n]["pos"][2] - TABLE_Z) < 0.003 and abs(state["bodies"][n]["quat"][0]) > 0.999  # at rest, level
    beaker = StationSim(add_labware(scene, {"kind": "beaker", "size_m": [0.07, 0.07, 0.095]}), controller=False)
    bid = mujoco.mj_name2id(beaker.model, mujoco.mjtObj.mjOBJ_BODY, "labware_2")
    alphas = [round(float(beaker.model.geom_rgba[g][3]), 3) for g in range(beaker.model.ngeom)
              if beaker.model.geom_bodyid[g] == bid and beaker.model.geom_group[g] == 1]
    assert [g["rgba"][3] for g in beaker.manifest()["bodies"]["labware_2"]] == alphas and min(alphas) < 1  # glass is translucent
    assert state["status"]["items_total"] == len(sim.items) == 2
    assert StationSim(brief_to_scene(BRIEF), controller=False).manifest()["labware"] == {}


def test_drag_moves_a_piece_and_keeps_it_upright(scene):
    sim = StationSim(scene, controller=False)
    f = sim.free["labware_1"]
    sim.data.qpos[f["qadr"] + 3:f["qadr"] + 7] = [0.7071, 0.7071, 0, 0]  # knocked over
    sim.apply_input({"events": [{"type": "drag", "body": "labware_1", "target_pos": [0.45, 0.30, TABLE_Z - 0.2]}]})
    for _ in range(40):
        sim.step()
    b = sim.state()["bodies"]["labware_1"]
    assert np.allclose(b["pos"], [0.45, 0.30, TABLE_Z], atol=0.004) and abs(b["quat"][0]) > 0.999
    sim.apply_input({"events": [{"type": "drag", "body": "labware_1", "target_pos": [5.0, -5.0, TABLE_Z + 0.1]}]})
    assert np.allclose(sim.data.qpos[f["qadr"]:f["qadr"] + 3], [LAYOUT_HI[0], LAYOUT_LO[1], TABLE_Z + 0.1])
    x0 = float(sim.data.xpos[sim.free["labware_0"]["body"]][1])
    sim.apply_input({"events": [{"type": "push", "body": "labware_0", "force": [0, 2, 0], "duration_s": 0.3}]})
    for _ in range(30):
        sim.step()
    assert float(sim.data.xpos[sim.free["labware_0"]["body"]][1]) > x0 + 0.005


def test_spawn_keeps_dragged_labware(scene):
    sim = StationSim(scene)
    sim.apply_input({"events": [{"type": "drag", "body": "labware_0", "target_pos": [0.5, -0.3, TABLE_Z]}]})
    sim.step()
    assert sim.spawn("cable_reel")
    assert np.allclose(sim.state()["bodies"]["labware_0"]["pos"], [0.5, -0.3, TABLE_Z], atol=0.004)
    assert "labware_0" in sim.free and len(sim.items) == 3


def test_apply_layout_keeps_a_dragged_pose_on_the_table(scene):
    s, c = np.sin(0.4), np.cos(0.4)
    moved = apply_layout(scene, {"labware_0": {"pos": [0.5, -0.25, TABLE_Z + 0.2], "quat": [c * 0.98, 0.15, 0.1, s * 0.98]},
                                 "labware_1": {"pos": [9.0, -9.0, 0.0], "quat": [1, 0, 0, 0]}})
    plate, rack = _labware(moved)
    assert plate["pose"]["pos"] == [0.5, -0.25, TABLE_Z] and plate["pose"]["quat"][1:3] == [0.0, 0.0]
    assert 0.5 < 2 * np.arctan2(plate["pose"]["quat"][3], plate["pose"]["quat"][0]) < 1.1
    assert rack["pose"]["pos"] == [LAYOUT_HI[0], LAYOUT_LO[1], TABLE_Z]
    assert _labware(scene)[0]["pose"]["pos"] != plate["pose"]["pos"]  # the input scene is not changed
    with pytest.raises(ValueError):
        apply_layout(scene, {"labware_0": {"pos": [0, 0, 0], "quat": [0, 0, 0, 0]}})
    mujoco.MjModel.from_xml_string(scene_to_mjcf(moved))


def test_free_spots_do_not_overlap_until_the_bench_is_full(base):
    s, n = base, 0
    with pytest.raises(ValueError, match="at most 8"):
        for spec in [PLATE, RACK] * 5:
            s = add_labware(s, spec)
            n += 1
    assert n == MAX_LABWARE >= 3
    pieces = _labware(s)
    fixed = [_rect(o) for o in s["objects"] if o["asset_id"].startswith(("tote", "shipping_carton"))] + [(0, 0, 0.15, 0.15)]
    for i, o in enumerate(pieces):
        r = _rect(o)
        assert LAYOUT_LO[0] <= r[0] - r[2] and r[0] + r[2] <= LAYOUT_HI[0] and LAYOUT_LO[1] <= r[1] - r[3] and r[1] + r[3] <= LAYOUT_HI[1]
        assert not any(_overlap(r, q) for q in fixed + [_rect(p) for p in pieces[i + 1:]])
    big = {"kind": "box", "size_m": [0.5, 0.5, 0.05]}
    s2, m = base, 0
    with pytest.raises(ValueError, match="no free space"):
        for _ in range(MAX_LABWARE):
            s2 = add_labware(s2, big)
            m += 1
    assert 1 <= m < MAX_LABWARE and len(_labware(base)) == 0
    mujoco.MjModel.from_xml_string(scene_to_mjcf(s))


def test_explicit_pos_is_kept_on_the_table(base):
    o = _labware(add_labware(base, PLATE, pos=[0.4, 0.1]))[0]
    assert o["pose"]["pos"] == [0.4, 0.1, TABLE_Z]
    o = _labware(add_labware(base, PLATE, pos=[9, -9]))[0]
    assert np.allclose(o["pose"]["pos"][:2], [LAYOUT_HI[0] - PLATE["size_m"][0] / 2, LAYOUT_LO[1] + PLATE["size_m"][1] / 2], atol=1e-4)


def test_bad_specs_are_refused(base):
    for bad in ({"kind": "spaceship", "size_m": [0.1, 0.1, 0.1]}, {"kind": "box", "size_m": [0.1, -1, 0.1]}, {"kind": "box"},
                {**PLATE, "grid": {"rows": 2000, "cols": 2000, "pitch_m": 1e-5}}):
        with pytest.raises(ValueError):
            add_labware(base, bad)
    with pytest.raises(ValueError):
        add_labware(base, PLATE, pos=[float("nan"), 0])


def test_remove_and_reuse_of_ids(scene):
    s = remove_labware(scene, "labware_0")
    assert [o["instance_id"] for o in _labware(s)] == ["labware_1"] and len(_labware(scene)) == 2
    assert [o["instance_id"] for o in _labware(add_labware(s, PLATE))] == ["labware_1", "labware_0"]
    for missing in ("labware_7", "carton_0", "part_0"):
        with pytest.raises(KeyError):
            remove_labware(scene, missing)


def test_robot_packs_every_item_with_labware_on_the_table(scene):
    result = run_episode(scene, seed=0)
    assert result["success"] and result["packed"] == result["total"] == 2 and result["limit_hits"] == 0, result


def test_labware_stays_put_while_the_robot_packs(scene):
    sim = StationSim(scene)
    start = {n: sim.data.xpos[f["body"]].copy() for n, f in sim.labware.items()}
    while sim.data.time < 30 and len(sim.packed()) < len(sim.items):
        sim.step()
        assert sim.target not in sim.labware and sim.held not in sim.labware
    assert len(sim.packed()) == len(sim.items)
    assert all(np.linalg.norm(sim.data.xpos[f["body"]] - start[n]) < 0.005 for n, f in sim.labware.items())


@pytest.mark.skipif(not MENAGERIE, reason="no Menagerie arm fetched")
def test_menagerie_arm_builds_and_packs_with_labware(base):
    s = copy.deepcopy(base)
    s["robot"]["model"] = MENAGERIE[0]
    s = add_labware(add_labware(s, PLATE), RACK)
    m = scene_model(s)
    assert all(mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, n) > 0 for n in ("labware_0", "labware_1"))
    man = StationSim(s, controller=False).manifest()
    assert set(man["labware"]) == {"labware_0", "labware_1"} and man["robot"] == MENAGERIE[0]
    result = run_episode(s, seed=0)
    assert result["success"] and result["limit_hits"] == 0, result
