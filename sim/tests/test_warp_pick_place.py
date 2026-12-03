"""Sim-to-sim parity of the GPU pick-and-place env (MuJoCo Warp) with the CPU env the live station runs: same start
states (the reset bank), same actions -> same observations and rewards. Needs CUDA."""

import numpy as np
import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("mujoco_warp")
if not torch.cuda.is_available():
    pytest.skip("needs a CUDA GPU", allow_module_level=True)

from kone_sim.envs.pick_place import OBS_DIM, PickPlaceEnv, brief_to_scene, DEMO_BRIEF  # noqa: E402
from kone_sim.warp_env.pick_place import PickPlaceWarpEnv, load_bank_state  # noqa: E402

N = 6


@pytest.fixture(scope="module")
def envs():
    scene = brief_to_scene(DEMO_BRIEF)
    gpu = PickPlaceWarpEnv(scene, num_envs=N, bank_size=16, seed=0)
    bank = {k: (v.cpu().numpy() if hasattr(v, "cpu") else np.asarray(v)) for k, v in gpu.bank.items()}
    cpus = [PickPlaceEnv(scene=scene) for _ in range(N)]
    yield gpu, bank, cpus
    gpu.close()


def test_reset_observations_match_the_cpu_env(envs):
    gpu, bank, cpus = envs
    obs = gpu.reset(bank_ids=list(range(N))).cpu().numpy()
    assert obs.shape == (N, OBS_DIM) and np.isfinite(obs).all()
    for i, env in enumerate(cpus):
        np.testing.assert_allclose(obs[i], load_bank_state(env, bank, i), atol=2e-3)


def test_same_actions_give_the_same_observations_and_rewards(envs):
    """Free-space motion (no grasp, items untouched): the arm follows the same setpoints on both simulators."""
    gpu, bank, cpus = envs
    gpu.reset(bank_ids=list(range(N)))
    for i, env in enumerate(cpus):
        load_bank_state(env, bank, i)
    rng = np.random.default_rng(0)
    up = np.array([0.0, 0.0, 1.0, -1.0])
    for t in range(15):
        act = np.clip(up + rng.normal(0, 0.3, (N, 4)) * [1, 1, 0, 0], -1, 1)  # rise and wander, gripper open
        obs, rew, term, trunc, _ = gpu.step(torch.as_tensor(act, device=gpu.device, dtype=torch.float32))
        obs, rew = obs.cpu().numpy(), rew.cpu().numpy()
        for i, env in enumerate(cpus):
            o, r, *_ = env.step(act[i].astype(np.float32))
            np.testing.assert_allclose(obs[i], o, atol=1e-2, err_msg=f"step {t} env {i}")
            assert abs(rew[i] - r) < 1e-2, (t, i, rew[i], r)


def test_random_actions_stay_finite_and_episodes_end(envs):
    gpu, _, _ = envs
    gpu.reset()
    ended = 0
    for _ in range(320):  # > max_steps: every env finishes at least once
        a = torch.rand(N, 4, device=gpu.device) * 2 - 1
        obs, rew, term, trunc, _ = gpu.step(a)
        assert torch.isfinite(obs).all() and torch.isfinite(rew).all()
        ended += int((term | trunc).sum())
    assert ended >= N
