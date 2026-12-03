"""Evaluate a trained run: print episode returns, optionally watch it or record a video.

    uv run kone-eval runs/KoneHopper-v0/<run>                  # stats only
    uv run kone-eval runs/KoneHopper-v0/<run> --render human   # interactive MuJoCo viewer
    uv run kone-eval runs/KoneHopper-v0/<run> --video out.mp4  # offscreen render to mp4
    uv run kone-eval runs/KoneHopper-v0/<run> --model best     # use best-by-eval checkpoint

GPU runs (``trainer: rsl_rl``, TorchScript ``policy.pt``) are rebuilt on the CPU env and act through the exported
policy, so this is also the check that a policy trained on the GPU env works in the CPU simulation.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import numpy as np
import yaml
from stable_baselines3 import PPO
from stable_baselines3.common.env_util import make_vec_env
from stable_baselines3.common.vec_env import DummyVecEnv, VecNormalize

import kone_sim  # noqa: F401  (registers environments)


ASSET_KWARGS = ("xml_file", "scene_file")  # env_kwargs naming a file uploaded with the run (see kone_sim.agent)


def _local_assets(run_dir: Path, env_kwargs: dict) -> dict:
    """A run copied off the GPU worker still names the worker's paths: use the copy's own ``assets/`` instead."""
    kwargs = dict(env_kwargs)
    assets = run_dir.parent / "assets"
    for key in ASSET_KWARGS:
        value = kwargs.get(key)
        if not value or not Path(value).is_absolute() or Path(value).is_file():
            continue
        parts = Path(value).parts
        tail = Path(*parts[len(parts) - parts[::-1].index("assets"):]) if "assets" in parts else Path(Path(value).name)
        if (assets / tail).is_file():
            kwargs[key] = str((assets / tail).resolve())
    return kwargs


SB3_MODELS = {"best": "best/best_model.zip", "final": "final_model.zip"}
TORCH_MODELS = {"best": "best/policy.pt", "final": "policy.pt"}  # GPU runs (kone_sim.train_gpu, rsl_rl)


def _config(run_dir: Path) -> dict:
    f = run_dir / "config.yaml"
    return (yaml.safe_load(f.read_text()) or {}) if f.is_file() else {}


def is_torchscript_run(run_dir: Path) -> bool:
    """A GPU run: ``trainer: rsl_rl`` in config.yaml, or TorchScript policies and no SB3 model."""
    if _config(run_dir).get("trainer") == "rsl_rl":
        return True
    return any((run_dir / f).is_file() for f in TORCH_MODELS.values()) and \
        not any((run_dir / f).is_file() for f in SB3_MODELS.values())


def model_files(run_dir: Path) -> dict[str, str]:
    """``{"best": ..., "final": ...}``: the policy file names this kind of run writes."""
    return TORCH_MODELS if is_torchscript_run(run_dir) else SB3_MODELS


class OneEnv:
    """One Gymnasium env behind the slice of SB3's VecEnv API that play / evaluate use (batched obs, auto-reset)."""

    def __init__(self, env):
        self.envs = [env]
        self._seed: int | None = None

    def seed(self, seed: int | None = None) -> None:
        self._seed = seed

    def reset(self) -> np.ndarray:
        obs, _ = self.envs[0].reset(seed=self._seed)
        self._seed = None  # seed once; later episodes continue the env's own generator
        return np.asarray(obs, dtype=np.float32)[None]

    def step(self, actions):
        env = self.envs[0]
        obs, reward, terminated, truncated, info = env.step(np.asarray(actions, dtype=np.float32)[0])
        done = bool(terminated or truncated)
        if done:
            info = {**info, "terminal_observation": obs}
            obs, _ = env.reset()
        return np.asarray(obs, dtype=np.float32)[None], np.array([reward], np.float32), np.array([done]), [info]

    def close(self) -> None:
        self.envs[0].close()


class TorchModel:
    """A TorchScript policy (raw observation in, clipped action out) with SB3's ``predict``."""

    def __init__(self, path: Path):
        from kone_sim.policy import load_torchscript

        self.module = load_torchscript(path)

    def predict(self, obs, deterministic: bool = True):
        import torch

        with torch.inference_mode():
            act = self.module(torch.as_tensor(np.asarray(obs, dtype=np.float32)))
        return np.clip(act.cpu().numpy(), -1.0, 1.0), None


def _cpu_env_kwargs(env_id: str, env_kwargs: dict) -> dict:
    """Drop GPU-env-only kwargs the CPU env does not take (the GPU env takes the CPU env's tuning kwargs and more)."""
    import inspect

    import gymnasium as gym

    entry = gym.spec(env_id).entry_point
    cls = gym.envs.registration.load_env_creator(entry) if isinstance(entry, str) else entry
    params = inspect.signature(cls).parameters
    if any(p.kind is p.VAR_KEYWORD for p in params.values()):
        return env_kwargs
    return {k: v for k, v in env_kwargs.items() if k in params}


def load_torchscript_run(run_dir: Path, which: str, render_mode: str | None, cfg: dict | None = None):
    """A GPU run on the CPU env: the same ``KonePickPlace-v0`` the live station mirrors (the sim-to-sim check)."""
    import gymnasium as gym

    cfg = cfg if cfg is not None else _config(run_dir)
    model_path = run_dir / TORCH_MODELS["best" if which == "best" else "final"]
    if not model_path.exists():
        raise FileNotFoundError(model_path)
    env_id = cfg.get("env_id") or "KonePickPlace-v0"
    cfg = {**cfg, "env_id": env_id}
    kwargs = _local_assets(run_dir, cfg.get("env_kwargs") or {})
    if cfg.get("max_steps") and "max_steps" not in kwargs:  # train_gpu keeps the episode length at the top level
        kwargs["max_steps"] = int(cfg["max_steps"])
    kwargs = _cpu_env_kwargs(env_id, kwargs)
    env = OneEnv(gym.make(env_id, **kwargs, render_mode=render_mode))
    return cfg, env, TorchModel(model_path)


def load_run(run_dir: Path, which: str, render_mode: str | None):
    """Rebuild a run's env from its config.yaml (scene_file / xml_file included) and load its policy."""
    cfg = yaml.safe_load((run_dir / "config.yaml").read_text())
    if is_torchscript_run(run_dir):
        return load_torchscript_run(run_dir, which, render_mode, cfg)
    if which == "best":
        model_path, norm_path = run_dir / "best" / "best_model.zip", run_dir / "best" / "vecnormalize.pkl"
    else:
        model_path, norm_path = run_dir / "final_model.zip", run_dir / "vecnormalize.pkl"
    if not model_path.exists():
        raise FileNotFoundError(model_path)

    env_kwargs = {**_local_assets(run_dir, cfg.get("env_kwargs") or {}), "render_mode": render_mode}
    env = make_vec_env(cfg["env_id"], n_envs=1, env_kwargs=env_kwargs, vec_env_cls=DummyVecEnv)
    if norm_path.exists():
        env = VecNormalize.load(str(norm_path), env)
        env.training = False
        env.norm_reward = False
    model = PPO.load(model_path, device="cpu")
    return cfg, env, model


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run_dir", type=Path)
    p.add_argument("--model", choices=["final", "best"], default="final")
    p.add_argument("--episodes", type=int, default=5)
    p.add_argument("--render", choices=["human"], help="Open the interactive viewer")
    p.add_argument("--video", type=Path, help="Record an mp4 of all episodes to this path")
    p.add_argument("--stochastic", action="store_true", help="Sample actions instead of using the mean")
    p.add_argument("--seed", type=int, default=0)
    args = p.parse_args(argv)

    render_mode = "human" if args.render else ("rgb_array" if args.video else None)
    cfg, env, model = load_run(args.run_dir, args.model, render_mode)
    base_env = (env.unwrapped.envs[0] if isinstance(env, VecNormalize) else env.envs[0]).unwrapped
    fps = base_env.metadata.get("render_fps", 30)

    env.seed(args.seed)
    obs = env.reset()
    frames: list[np.ndarray] = []
    returns, lengths = [], []
    ep_return, ep_len = 0.0, 0
    while len(returns) < args.episodes:
        action, _ = model.predict(obs, deterministic=not args.stochastic)
        obs, reward, done, infos = env.step(action)
        ep_return += float(reward[0])
        ep_len += 1
        if args.video:
            frames.append(base_env.render())
        elif args.render:
            time.sleep(1.0 / fps)
        if done[0]:
            returns.append(ep_return)
            lengths.append(ep_len)
            extra = f" success={infos[0]['is_success']}" if "is_success" in infos[0] else ""
            print(f"episode {len(returns)}: return={ep_return:.1f} length={ep_len}{extra}")
            ep_return, ep_len = 0.0, 0

    print(f"{cfg['env_id']}: mean return {np.mean(returns):.1f} ± {np.std(returns):.1f}, mean length {np.mean(lengths):.0f}")
    if args.video and frames:
        import imageio.v2 as imageio

        args.video.parent.mkdir(parents=True, exist_ok=True)
        imageio.mimsave(args.video, frames, fps=fps)
        print(f"Video written to {args.video}")
    env.close()


if __name__ == "__main__":
    main()
