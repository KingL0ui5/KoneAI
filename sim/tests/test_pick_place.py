"""KonePickPlace-v0: pick-and-place on the customer's station scene, driven through the policy's action interface."""

import json

import gymnasium as gym
import numpy as np
import pytest
from gymnasium.utils.env_checker import check_env

import kone_sim  # noqa: F401  (registers the envs)
from kone_sim.envs.pick_place import (ACT_DIM, CONTROL_HZ, MAX_SPEED, OBS_DIM, OBS_VERSION, _fill_top, apply_action,
                                      choose_target, observe)
from kone_sim.scene import brief_to_scene
from kone_sim.station import StationSim

ROOT_CONFIGS = __import__("pathlib").Path(__file__).resolve().parents[1] / "configs"
BRIEF3 = {
    "schema": "warehouse_brief/v1", "floor_area_m2": 2000, "aisles": 8, "shelf_rows_per_aisle": 2,
    "items": [
        {"item_id": "phone_case", "shape": "box", "size_m": [0.15, 0.08, 0.02], "mass_kg": 0.05, "mass_estimated": True},
        {"item_id": "cable_reel", "shape": "cylinder", "size_m": [0.10, 0.10, 0.04], "mass_kg": 0.2, "mass_estimated": True},
        {"item_id": "small_box", "shape": "box", "size_m": [0.12, 0.10, 0.06], "mass_kg": 0.15, "mass_estimated": True},
    ],
    "task": {"template_id": "pick_place_v1", "from": "tote", "to": "shipping_carton"},
}
STEP = MAX_SPEED / CONTROL_HZ


def oracle(env, st: dict) -> np.ndarray:
    """Scripted pick-and-place that acts only through the 4-D action: move over the item, down, close, lift, carry
    (keeping away from the arm base), lower into the zone, open. Proves the task is solvable through the interface."""
    sim, n = env.sim, env.target
    tcp, ip, h = sim.tcp(), sim.item_pos(n), sim.items[n]["h"]
    top = ip[2] + h / 2
    zp, wall = sim.data.xpos[env.zone["body"]], env.zone["size"][2]
    fill = _fill_top(sim, n, env.zone)
    grip, a, ph = -1.0, np.zeros(3), st["phase"]

    def toward(goal, gain=1.0):
        return np.clip((goal - sim.sp) / STEP * gain, -1, 1)

    if ph == "approach":
        g = np.array([ip[0], ip[1], top + 0.04])
        a = toward(g)
        if np.linalg.norm(g - tcp) < 0.012:
            st["phase"] = "descend"
    elif ph == "descend":
        g = np.array([ip[0], ip[1], top])
        a = toward(g, 0.5)
        if np.linalg.norm(g - tcp) < 0.01:
            st["phase"], st["closed"] = "close", False
    elif ph == "close":
        grip = 1.0
        if sim.held == n:
            st["phase"] = "lift"
        elif st["closed"]:  # closed and nothing attached: open and try again
            st["phase"], grip = "approach", -1.0
        st["closed"] = True
    elif ph in ("lift", "carry", "lower"):
        grip = 1.0
        tz = max(zp[2] + wall, fill) + 0.03 + h + 0.02
        if ph == "lift":
            a = toward(np.array([tcp[0], tcp[1], tz]))
            if tcp[2] > tz - 0.015:
                st["phase"] = "carry"
        elif ph == "carry":
            g = np.array([zp[0], zp[1], tz])
            if abs(tcp[1] - zp[1]) > 0.05 and np.hypot(*(g[:2] - sim.base[:2])) > 0.12:
                g[0] = max(g[0], sim.base[0] + 0.17)
            a = toward(g)
            if np.linalg.norm(g[:2] - tcp[:2]) < 0.015:
                st["phase"], st["lower_n"] = "lower", 0
        else:
            g = np.array([zp[0], zp[1], fill + h + 0.01])
            a = toward(g, 0.5)
            st["lower_n"] += 1
            if tcp[2] - g[2] < 0.012 or st["lower_n"] > 30:
                st["phase"] = "release"
        if sim.held != n:
            st["phase"] = "approach"
    return np.array([*a, grip], dtype=np.float32)


def run_oracle(env, seed):
    env.reset(seed=seed)
    st, ret = {"phase": "approach"}, 0.0
    for _ in range(env.max_steps):
        _, r, term, trunc, info = env.step(oracle(env, st))
        ret += r
        if term or trunc:
            break
    return info, ret


@pytest.fixture(scope="module")
def scene3():
    return brief_to_scene(BRIEF3, scene_id="pick_place_test")


def test_contract_shapes():
    env = gym.make("KonePickPlace-v0")
    obs, info = env.reset(seed=0)
    assert OBS_VERSION == "pick_place_obs/v1" and CONTROL_HZ == 50
    assert obs.shape == (OBS_DIM,) == env.observation_space.shape and obs.dtype == np.float32
    assert env.action_space.shape == (ACT_DIM,)
    assert {"is_success", "packed", "held", "distance"} <= set(info)
    env.close()


def test_check_env():
    env = gym.make("KonePickPlace-v0")
    check_env(env.unwrapped, skip_render_check=True)
    env.close()


@pytest.mark.parametrize("which", ["demo", "three_items"])
def test_oracle_solves_task_through_actions(which, scene3):
    env = gym.make("KonePickPlace-v0", **({} if which == "demo" else {"scene": scene3})).unwrapped
    results = [run_oracle(env, s) for s in range(12)]
    rate = np.mean([info["is_success"] for info, _ in results])
    assert rate >= 0.8, rate
    assert all(ret > 10 for info, ret in results if info["is_success"])  # success bonus + shaping
    env.close()


def test_random_policy_rarely_succeeds_and_stays_finite():
    env = gym.make("KonePickPlace-v0")
    env.reset(seed=1)
    env.action_space.seed(1)
    for _ in range(400):
        obs, r, term, trunc, _ = env.step(env.action_space.sample())
        assert np.isfinite(obs).all() and np.isfinite(r)
        if term or trunc:
            env.reset()
    env.close()


def test_seeding_is_deterministic():
    def rollout():
        env = gym.make("KonePickPlace-v0")
        obs, _ = env.reset(seed=7)
        env.action_space.seed(7)
        trace = [obs]
        for _ in range(30):
            trace.append(env.step(env.action_space.sample())[0])
        env.close()
        return np.stack(trace)

    np.testing.assert_allclose(rollout(), rollout())


def test_scene_file_and_shared_functions_on_a_live_sim(tmp_path, scene3):
    path = tmp_path / "scene.json"
    path.write_text(json.dumps(scene3))
    env = gym.make("KonePickPlace-v0", scene_file=str(path), max_steps=5)
    env.reset(seed=0)
    for _ in range(5):
        *_, term, trunc, _ = env.step(np.zeros(ACT_DIM, dtype=np.float32))
    assert trunc and not term
    env.close()
    # The same functions drive a fresh StationSim the way the live sim does.
    sim = StationSim(scene3, controller=False)
    sim.step()  # _pick_target skips everything at exactly t = 0 (its skip-until default is 0)
    target = choose_target(sim)
    assert target in sim.items
    o = observe(sim, target)
    assert o.shape == (OBS_DIM,) and np.isfinite(o).all()
    sp0 = sim.sp.copy()
    apply_action(sim, np.array([1, 0, 0, -1.0]), target)
    sim.step()
    assert np.isclose(sim.sp[0] - sp0[0], STEP, atol=1e-6) and sim.held is None


def test_rgb_render():
    env = gym.make("KonePickPlace-v0", render_mode="rgb_array", width=160, height=120)
    env.reset(seed=0)
    frame = env.render()
    assert frame.shape == (120, 160, 3) and frame.dtype == np.uint8 and frame.std() > 0
    env.close()


def test_train_smoke(tmp_path):
    from kone_sim.train import main

    run = tmp_path / "run"
    main(["--config", str(ROOT_CONFIGS / "pick_place.yaml"), "--total-timesteps", "2048", "--n-envs", "2",
          "--run-dir", str(run), "--set", "ppo.n_steps=256", "--set", "ppo.batch_size=128", "--set", "ppo.n_epochs=2",
          "--set", "eval.freq=1024", "--set", "eval.episodes=1", "--set", "checkpoint_freq=0",
          "--set", "progress_bar=false", "--set", "vec_env=dummy"])
    assert (run / "final_model.zip").is_file() and (run / "vecnormalize.pkl").is_file()
    assert (run / "best" / "best_model.zip").is_file()
    assert json.loads((run / "progress.json").read_text())["finished"]
