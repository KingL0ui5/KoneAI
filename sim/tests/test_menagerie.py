"""Menagerie arms in the station. Skipped for arms whose model files have not been fetched (scripts/fetch_menagerie.py)."""

import math

import mujoco
import numpy as np
import pytest

from kone_sim.scene import ARMS, DEFAULT_ROBOT, TABLE_Z, arm_base, brief_to_scene, mjcf_sha256, supported_robots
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
def test_arm_reaches_over_the_bench_with_the_tool_straight_down(arm):
    """A grid over the table top, 5 cm and 20 cm above it, inside the arm's ``reach``: the IK alone (warm-started from
    home, as many calls as 300 control steps) must end within 1 cm, tool within 5 degrees of straight down, no joint
    outside its range, at 90% of the points."""
    s = scene(arm)
    sim = StationSim(s, controller=False)
    m, (bx, by, _), (lo, hi) = sim.model, arm_base(s), ARMS[arm]["reach"]
    points = [np.array([x, y, TABLE_Z + z]) for z in (0.05, 0.20) for x in np.linspace(-0.30, 0.80, 12) for y in (-0.25, -0.125, 0.0, 0.125, 0.25)
              if lo + 0.02 <= math.hypot(x - bx, y - by) <= hi - 0.02]
    assert len(points) >= 12
    home_qpos, home_cmd, limited = sim.data.qpos.copy(), sim.qcmd.copy(), m.jnt_limited[sim.aj].astype(bool)
    errors = []
    for p in points:
        sim.data.qpos[:], sim.qcmd = home_qpos, home_cmd.copy()
        for _ in range(300):
            sim.ik(p, 0.0, 0.0)
        sim.data.qpos[sim.aq] = sim.qcmd
        mujoco.mj_kinematics(m, sim.data)
        q, axis = sim.data.qpos[sim.aq], sim._tool(sim.data)[1][:, 2] * sim.tool_sign
        inside = np.all(~limited | ((q >= m.jnt_range[sim.aj, 0]) & (q <= m.jnt_range[sim.aj, 1])))
        err = float(np.linalg.norm(sim.tcp() - p))
        errors.append(err if inside and math.degrees(math.acos(min(1.0, -axis[2]))) < 5.0 else math.inf)
    reached = [e for e in errors if e < 0.01]
    assert len(reached) >= 0.9 * len(points), (arm, len(reached), len(points), errors)


@pytest.mark.parametrize("arm", FETCHED)
def test_arm_packs_every_item(arm):
    result = run_episode(scene(arm), seed=0)
    assert result["success"] and result["limit_hits"] == 0, result


@pytest.mark.parametrize("arm", FETCHED)
def test_each_arm_gets_its_own_test_report(arm):
    assert mjcf_sha256(scene(arm)) != mjcf_sha256(brief_to_scene(BRIEF, "menagerie_test"))
