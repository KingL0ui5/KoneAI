"""kone-train-gpu: rsl_rl PPO trainer outputs, exported policy parity, graceful stop, real Warp env when present."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
import torch
import yaml

from kone_sim.train_gpu import RslVecEnv, load_gpu_config, train

SIM = Path(__file__).resolve().parents[1]
CONFIG = SIM / "configs" / "pick_place_gpu.yaml"
TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
from fake_warp_env import FakePickPlaceEnv  # noqa: E402

TAGS = ["rollout/ep_rew_mean", "rollout/ep_len_mean", "eval/success_rate", "eval/mean_reward", "train/value_loss",
        "train/approx_kl", "time/fps"]


def _have_warp_env() -> bool:
    try:
        import kone_sim.warp_env  # noqa: F401
    except Exception:
        return False
    return torch.cuda.is_available()


def _cfg(num_envs: int, device: str, iterations: int, **extra) -> dict:
    cfg = load_gpu_config(CONFIG)
    cfg.update(num_envs=num_envs, device=device, gpus=1, total_timesteps=iterations * num_envs * 24,
               best_min_episodes=1, **extra)
    cfg["rsl_rl"]["save_interval"] = 1
    return cfg


def _check_run(run: Path, cfg: dict, make_env, device: str) -> None:
    from rsl_rl.runners import OnPolicyRunner
    from kone_sim.scalars import read_scalars

    for name in ("config.yaml", "progress.json", "policy.pt", "policy.json", "best/policy.pt", "best/policy.json"):
        assert (run / name).is_file(), name
    assert sorted(run.glob("model_*.pt"))
    saved = yaml.safe_load((run / "config.yaml").read_text())
    assert saved["trainer"] == "rsl_rl" and saved["env_id"] == "KonePickPlace-v0"
    assert saved["num_envs"] == cfg["num_envs"] and saved["gpus"] == 1
    prog = json.loads((run / "progress.json").read_text())
    assert prog["finished"] is True and prog["timesteps"] == cfg["total_timesteps"]
    for key in ("total_timesteps", "elapsed_s", "steps_per_s", "eval_mean_reward", "best_mean_reward", "updated_at",
                "success_rate"):
        assert key in prog
    meta = json.loads((run / "policy.json").read_text())
    assert meta["obs_version"] == "pick_place_obs/v1" and meta["obs_dim"] == 34 and meta["act_dim"] == 4
    assert meta["trainer"] == "rsl_rl" and meta["env_id"] == "KonePickPlace-v0" and "iteration" in meta
    scalars = read_scalars(run / "tb")
    for tag in ("train/value_loss", "train/approx_kl", "time/fps"):
        assert scalars.get(tag), tag
    assert max(s for s, _ in scalars["time/fps"]) == cfg["total_timesteps"]  # x = env timesteps

    # The exported TorchScript policy == the runner's deterministic policy (clipped) on raw observations.
    ckpt = sorted(run.glob("model_*.pt"), key=lambda p: int(p.stem.split("_")[1]))[-1]
    runner = OnPolicyRunner(RslVecEnv(make_env(cfg["num_envs"], device, 1)), dict(cfg["rsl_rl"]), None, device)
    runner.load(str(ckpt), map_location=device)
    policy = runner.get_inference_policy(device)
    raw = torch.randn(512, 34) * 0.4
    raw[:7] *= 10  # outside the normaliser's typical range too
    from tensordict import TensorDict

    with torch.no_grad():
        expected = policy(TensorDict({"policy": raw.to(device)}, batch_size=[512])).clamp(-1, 1).cpu()
    jit = torch.jit.load(str(run / "policy.pt"), map_location="cpu")
    got = jit(raw)
    assert got.shape == (512, 4) and got.dtype == torch.float32
    assert float(got.abs().max()) <= 1.0
    torch.testing.assert_close(got, expected, atol=1e-4, rtol=1e-4)
    best = torch.jit.load(str(run / "best" / "policy.pt"), map_location="cpu")
    assert best(raw).shape == (512, 4)


def test_fake_env_train_outputs_and_export(tmp_path):
    def make(n, device, seed):
        return FakePickPlaceEnv(num_envs=n, device=device, seed=seed, max_steps=20)

    cfg = _cfg(64, "cpu", 4)
    run = train(cfg, tmp_path / "run", env_factory=make)
    _check_run(run, cfg, make, "cpu")
    scalars = __import__("kone_sim.scalars", fromlist=["read_scalars"]).read_scalars(run / "tb")
    for tag in TAGS:
        assert scalars.get(tag), tag

    # Resume continues the iteration count and the timesteps.
    cfg2 = dict(cfg, total_timesteps=cfg["total_timesteps"] + 2 * 64 * 24)
    train(cfg2, run, resume=run, env_factory=make)
    prog = json.loads((run / "progress.json").read_text())
    assert prog["timesteps"] == cfg2["total_timesteps"] and prog["finished"]
    assert (run / "model_5.pt").is_file()


def test_vec_env_adapter_timeouts_and_stats():
    env = RslVecEnv(FakePickPlaceEnv(num_envs=8, max_steps=3))
    for i in range(3):
        _, _, dones, extras = env.step(torch.zeros(8, 4))
    assert dones.all() and extras["time_outs"].all()
    episodes, successes, _, length_sum, = env.pop_stats().tolist()
    assert episodes == 8 and successes == 0 and length_sum == 24


def test_sigint_saves_and_exports(tmp_path):
    run = tmp_path / "run"
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(TESTS), os.environ.get("PYTHONPATH", "")])}
    cmd = [sys.executable, "-m", "kone_sim.train_gpu", "--config", str(CONFIG), "--run-dir", str(run),
           "--device", "cpu", "--gpus", "1", "--num-envs", "32", "--total-timesteps", "100000000",
           "--set", "env_class=fake_warp_env:FakePickPlaceEnv", "--set", "rsl_rl.save_interval=100000"]
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, cwd=SIM)
    try:
        deadline = time.time() + 120
        while time.time() < deadline:
            p = run / "progress.json"
            if p.is_file() and json.loads(p.read_text() or "{}").get("timesteps", 0) > 0:
                break
            assert proc.poll() is None, proc.stderr.read().decode()[-2000:]
            time.sleep(0.2)
        proc.send_signal(signal.SIGINT)
        assert proc.wait(60) == 0, proc.stderr.read().decode()[-2000:]
    finally:
        if proc.poll() is None:
            proc.kill()
    assert (run / "policy.pt").is_file() and (run / "best" / "policy.pt").is_file()
    assert sorted(run.glob("model_*.pt"))
    assert json.loads((run / "progress.json").read_text())["finished"] is True


@pytest.mark.skipif(not _have_warp_env(), reason="needs CUDA and kone_sim.warp_env")
def test_real_warp_env_tiny_training(tmp_path):
    from kone_sim.train_gpu import default_env_factory

    cfg = _cfg(256, "cuda:0", 3)
    make = default_env_factory(cfg)
    run = train(cfg, tmp_path / "run", env_factory=make)
    _check_run(run, cfg, make, "cuda:0")
