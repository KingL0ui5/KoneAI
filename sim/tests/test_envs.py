import gymnasium as gym
import numpy as np
import pytest
from gymnasium.utils.env_checker import check_env

import kone_sim
from kone_sim.config import load_config
from kone_sim.envs import TEMPLATES_DIR

TASK_ENVS = ["KoneHopper-v0", "KoneQuadruped-v0", "KoneHumanoid-v0", "KoneArmReach-v0"]


@pytest.mark.parametrize("env_id", TASK_ENVS)
def test_gymnasium_api(env_id):
    env = gym.make(env_id)
    check_env(env.unwrapped, skip_render_check=True)
    env.close()


@pytest.mark.parametrize("env_id", TASK_ENVS)
def test_random_rollout_is_finite(env_id):
    env = gym.make(env_id)
    obs, _ = env.reset(seed=0)
    for _ in range(200):
        obs, reward, terminated, truncated, _ = env.step(env.action_space.sample())
        assert env.observation_space.shape == obs.shape
        assert np.isfinite(obs).all() and np.isfinite(reward)
        if terminated or truncated:
            obs, _ = env.reset()
    env.close()


@pytest.mark.parametrize("env_id", TASK_ENVS)
def test_seeding_is_deterministic(env_id):
    def rollout():
        env = gym.make(env_id)
        obs, _ = env.reset(seed=123)
        env.action_space.seed(123)
        trace = [obs]
        for _ in range(20):
            trace.append(env.step(env.action_space.sample())[0])
        env.close()
        return np.stack(trace)

    np.testing.assert_allclose(rollout(), rollout())


def test_rgb_render():
    env = gym.make("KoneHopper-v0", render_mode="rgb_array", width=160, height=120)
    env.reset(seed=0)
    frame = env.render()
    assert frame.shape == (120, 160, 3) and frame.dtype == np.uint8 and frame.std() > 0
    env.close()


def test_hopper_obs_hides_root_x():
    env = gym.make("KoneHopper-v0").unwrapped
    assert env.observation_space.shape == (env.model.nq - 1 + env.model.nv,)


def test_generic_locomotion_env_loads_any_template():
    for xml in sorted(TEMPLATES_DIR.glob("*.xml")):
        if xml.stem == "arm":
            continue
        env = gym.make("KoneLocomotion-v0", xml_file=str(xml))
        env.reset(seed=0)
        env.step(env.action_space.sample())
        env.close()


def test_reach_target_is_randomized():
    env = gym.make("KoneArmReach-v0").unwrapped
    env.reset(seed=0)
    t0 = env.target.copy()
    env.reset(seed=1)
    assert not np.allclose(t0, env.target)
    assert env.target[2] >= env.target_min_z


def test_config_overrides():
    cfg = load_config(None, ["ppo.learning_rate=1e-4", "env_kwargs.frame_skip=2", "n_envs=4", "total_timesteps=2e6"])
    assert cfg["ppo"]["learning_rate"] == 1e-4
    assert cfg["env_kwargs"]["frame_skip"] == 2
    assert cfg["n_envs"] == 4
    assert cfg["total_timesteps"] == 2_000_000 and isinstance(cfg["total_timesteps"], int)
    assert cfg["ppo"]["n_epochs"] == 10  # defaults survive


def test_all_env_ids_registered():
    for env_id in kone_sim.ENV_IDS:
        assert env_id in gym.registry


def test_train_and_evaluate_smoke(tmp_path):
    from kone_sim import evaluate, train

    run_dir = tmp_path / "run"
    train.main([
        "--env", "KoneArmReach-v0",
        "--total-timesteps", "512",
        "--n-envs", "2",
        "--run-dir", str(run_dir),
        "--set", "vec_env=dummy",
        "--set", "ppo.n_steps=128",
        "--set", "ppo.batch_size=64",
        "--set", "ppo.n_epochs=1",
        "--set", "eval.freq=256",
        "--set", "eval.episodes=1",
        "--set", "checkpoint_freq=256",
    ])
    for name in ("config.yaml", "final_model.zip", "vecnormalize.pkl", "best/best_model.zip", "best/vecnormalize.pkl"):
        assert (run_dir / name).exists(), name
    evaluate.main([str(run_dir), "--episodes", "1"])
    evaluate.main([str(run_dir), "--episodes", "1", "--model", "best", "--video", str(tmp_path / "out.mp4")])
    assert (tmp_path / "out.mp4").stat().st_size > 0
