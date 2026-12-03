"""The live station driven by a trained policy (kone_sim.policy) instead of the scripted planner, and the fallbacks."""

import importlib.util
import types

import numpy as np
import pytest

from kone_sim.policy import Policy, PolicyLoadError, load_policy
from kone_sim.scene import brief_to_scene
from kone_sim.server import _load
from kone_sim.station import LEARNED, NO_POLICY, OPEN, SCRIPTED, StationSim, run_episode

BRIEF = {
    "schema": "warehouse_brief/v1", "floor_area_m2": 2000, "aisles": 8, "shelf_rows_per_aisle": 2,
    "items": [
        {"item_id": "phone_case", "shape": "box", "size_m": [0.15, 0.08, 0.02], "mass_kg": 0.05, "mass_estimated": True},
        {"item_id": "small_box", "shape": "box", "size_m": [0.12, 0.10, 0.06], "mass_kg": 0.15, "mass_estimated": True},
    ],
    "task": {"template_id": "pick_place_v1", "from": "tote", "to": "shipping_carton"},
}
HAVE_PICK_PLACE = importlib.util.find_spec("kone_sim.envs.pick_place") is not None


@pytest.fixture(scope="module")
def scene():
    return brief_to_scene(BRIEF, scene_id="scene_policy_test")


class FakeModel:
    """Stands in for an SB3 PPO model: random actions of the right size."""

    def __init__(self, obs_size: int, seed: int = 0):
        self.observation_space = types.SimpleNamespace(shape=(obs_size,))
        self.rng = np.random.default_rng(seed)

    def predict(self, obs, deterministic=True):
        return self.rng.uniform(-1, 1, 4).astype(np.float32), None


def fake_policy(obs_size: int = 8) -> Policy:
    return Policy(model=FakeModel(obs_size), run_id="run_fake", path=None, model_file="final_model.zip",
                  obs_mean=np.zeros(obs_size, np.float32), obs_var=np.ones(obs_size, np.float32))


def fake_pick_place() -> types.ModuleType:
    """The pick_place contract (choose_target / observe / apply_action) with trivial bodies."""
    m = types.ModuleType("fake_pick_place")
    m.choose_target = lambda sim: sim._pick_target()

    def observe(sim, target):
        return np.concatenate([sim.tcp(), sim.item_pos(target), [float(sim.held is not None), 0.0]]).astype(np.float32)

    def apply_action(sim, action, target):
        sim.sp = sim._reach_clip(sim.tcp() + 0.01 * np.asarray(action[:3], float))
        if action[3] > 0.5 and sim.held is None and np.linalg.norm(sim.tcp() - sim.item_pos(target)) < 0.03:
            sim._attach(target)
        elif action[3] < -0.5 and sim.held is not None:
            sim._detach()
        sim.data.ctrl[:] = sim.ik(sim.sp, 0.0, OPEN)

    m.observe, m.apply_action = observe, apply_action
    return m


def live_sim(scene, policy, module=None) -> StationSim:
    sim = StationSim(scene, policy=policy)
    if module is not None:
        sim._pp = module
    return sim


def test_scripted_manifest_says_no_practice_run(scene):
    sim = StationSim(scene)
    m = sim.manifest(meshes=False)
    assert m["controller"] == SCRIPTED and m["policy_run_id"] is None and m["policy_note"] == NO_POLICY
    assert sim.state()["status"]["controller"] == SCRIPTED
    edit = StationSim(scene, controller=False, policy=fake_policy()).manifest(meshes=False)
    assert edit["controller"] is None and edit["mode"] == "edit"


def test_fake_policy_drives_the_station(scene):
    sim = live_sim(scene, fake_policy(), fake_pick_place())
    m = sim.manifest(meshes=False)
    assert m["controller"] == LEARNED and m["policy_run_id"] == "run_fake" and m["policy_note"] is None
    phases = set()
    for i in range(300):
        if i == 100:  # drags, pushes and spawns still work under a policy
            sim.apply_input({"events": [{"type": "push", "body": sim.carton["name"], "force": [2, 0, 0], "duration_s": 0.2},
                                        {"type": "drag", "body": "part_0", "target_pos": [0.1, 0.2, 0.85]}]})
        if i == 150:
            assert sim.spawn("phone_case")
        sim.step()
        st = sim.state()["status"]
        phases.add(st["phase"])
        assert st["controller"] == LEARNED
    assert sim.policy is not None and np.all(np.isfinite(sim.data.qpos))
    assert phases <= {"approach", "carry", "idle", "item_out_of_reach"} and "approach" in phases
    assert len(sim.items) == 3


def test_broken_policy_falls_back_to_the_scripted_planner(scene):
    sim = live_sim(scene, fake_policy(obs_size=5), fake_pick_place())  # observations have 8 values: act() raises
    rev = sim.manifest_revision
    for _ in range(50):  # the first act() comes once an item is at rest
        sim.step()
        if sim.policy is None:
            break
    m = sim.manifest(meshes=False)
    assert "expects 5" in m["policy_note"]
    assert sim.policy is None and m["controller"] == SCRIPTED and "run_fake" in m["policy_note"]
    assert sim.manifest_revision == rev + 1  # clients get the new manifest
    for _ in range(50):
        sim.step()
    assert sim.state()["status"]["phase"] != "parked"


def test_run_episode_takes_a_policy(scene):
    assert run_episode(scene, 0, max_s=1.0)["controller"] == SCRIPTED
    # a fake policy whose observations do not fit fails on its first step: the planner finishes the episode
    res = run_episode(scene, 0, max_s=1.0, policy=fake_policy(obs_size=1))
    assert res["controller"] == SCRIPTED and res["total"] == 2


def test_missing_run_falls_back(tmp_path):
    with pytest.raises(PolicyLoadError):
        load_policy(tmp_path / "nope")
    assert _load(None) == (None, None)
    policy, note = _load({"run_id": "run_gone", "path": str(tmp_path / "nope")})
    assert policy is None and "run_gone" in note


def test_wrong_task_is_refused(tmp_path):
    out = tmp_path / "run_reach" / "out"
    out.mkdir(parents=True)
    (out / "final_model.zip").write_bytes(b"")
    (out / "config.yaml").write_text("env_id: KoneArmReach-v0\n")
    with pytest.raises(PolicyLoadError, match="KoneArmReach"):
        load_policy(tmp_path / "run_reach")


@pytest.mark.skipif(not HAVE_PICK_PLACE, reason="kone_sim.envs.pick_place not there yet")
def test_tiny_trained_policy_drives_the_live_station(scene, tmp_path):
    import gymnasium as gym
    from stable_baselines3 import PPO
    from stable_baselines3.common.env_util import make_vec_env
    from stable_baselines3.common.vec_env import VecNormalize

    import kone_sim.envs  # noqa: F401  (registers the envs)

    out = tmp_path / "run_tiny" / "out"
    out.mkdir(parents=True)
    env = VecNormalize(make_vec_env("KonePickPlace-v0", n_envs=1, seed=0), norm_obs=True, norm_reward=True, clip_obs=10.0)
    model = PPO("MlpPolicy", env, n_steps=64, batch_size=64, n_epochs=1, seed=0, device="cpu")
    model.learn(256)
    model.save(out / "final_model")
    env.save(str(out / "vecnormalize.pkl"))
    (out / "config.yaml").write_text("env_id: KonePickPlace-v0\n")
    env.close()
    assert gym.spec("KonePickPlace-v0") is not None

    policy = load_policy(tmp_path / "run_tiny")
    assert policy.run_id == "run_tiny" and policy.model_file == "final_model.zip" and policy.obs_mean is not None
    sim = StationSim(scene, policy=policy)
    for _ in range(100):
        sim.step()
    assert sim.policy is not None, sim.policy_note  # no fallback: the real observe/apply_action worked
    assert sim.manifest(meshes=False)["controller"] == LEARNED
    a = policy.act(sim._pp.observe(sim, sim.target or next(iter(sim.items))))
    assert a.shape == (4,) and np.all(np.abs(a) <= 1)
    loaded, note = _load({"run_id": "run_tiny", "path": str(out)})  # what the sim server does for a live session
    assert loaded is not None and note is None and loaded.run_id == "run_tiny"


def test_server_session_reports_the_fallback(scene, tmp_path):
    from fastapi.testclient import TestClient

    from kone_sim import server

    with TestClient(server.app) as c:
        h = {"X-Internal-Token": server.SECRET}
        r = c.post("/sessions", headers=h, json={"session_id": "sess_pol", "scene": scene, "mode": "live",
                                                  "policy": {"run_id": "run_gone", "path": str(tmp_path / "gone")}}).json()
        assert r["controller"] == SCRIPTED and r["policy_run_id"] is None and "run_gone" in r["policy_note"]
        r = c.post("/sessions", headers=h, json={"session_id": "sess_none", "scene": scene, "mode": "live"}).json()
        assert r["controller"] == SCRIPTED and r["policy_note"] == NO_POLICY
        r = c.post("/sessions", headers=h, json={"session_id": "sess_edit", "scene": scene, "mode": "edit"}).json()
        assert r["controller"] is None
        server.sessions.clear()
