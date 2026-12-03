"""Evaluate a trained run: print episode returns, optionally watch it or record a video.

    uv run kone-eval runs/KoneHopper-v0/<run>                  # stats only
    uv run kone-eval runs/KoneHopper-v0/<run> --render human   # interactive MuJoCo viewer
    uv run kone-eval runs/KoneHopper-v0/<run> --video out.mp4  # offscreen render to mp4
    uv run kone-eval runs/KoneHopper-v0/<run> --model best     # use best-by-eval checkpoint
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


def load_run(run_dir: Path, which: str, render_mode: str | None):
    cfg = yaml.safe_load((run_dir / "config.yaml").read_text())
    if which == "best":
        model_path, norm_path = run_dir / "best" / "best_model.zip", run_dir / "best" / "vecnormalize.pkl"
    else:
        model_path, norm_path = run_dir / "final_model.zip", run_dir / "vecnormalize.pkl"
    if not model_path.exists():
        raise FileNotFoundError(model_path)

    env_kwargs = {**cfg.get("env_kwargs", {}), "render_mode": render_mode}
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
    base_env = env.unwrapped.envs[0] if isinstance(env, VecNormalize) else env.envs[0]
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
