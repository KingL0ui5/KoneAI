"""Train a PPO policy on a Kone MuJoCo environment.

    uv run kone-train --config configs/hopper.yaml
    uv run kone-train --config configs/humanoid.yaml --n-envs 16 --set ppo.learning_rate=1e-4
    uv run kone-train --env KoneLocomotion-v0 --set env_kwargs.xml_file=assets/my_robot.xml

Outputs go to runs/<env_id>/<timestamp>_s<seed>/:
    config.yaml        resolved config (used by kone-eval to rebuild the env)
    final_model.zip    policy at the end of training
    best/              best policy by eval return (+ vecnormalize.pkl)
    checkpoints/       periodic snapshots
    vecnormalize.pkl   observation/reward normalization statistics
    tb/                TensorBoard logs (uv run tensorboard --logdir runs)
    progress.json      timesteps done, steps/s and the latest eval return, rewritten every few seconds
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path

import yaml
from stable_baselines3 import PPO
from stable_baselines3.common.callbacks import BaseCallback, CheckpointCallback, EvalCallback
from stable_baselines3.common.env_util import make_vec_env
from stable_baselines3.common.vec_env import DummyVecEnv, SubprocVecEnv, VecEnv, VecNormalize

import kone_sim  # noqa: F401  (registers environments)
from kone_sim.config import load_config, ppo_kwargs

SIM_ROOT = Path(__file__).resolve().parents[1]


class SaveVecNormalizeCallback(BaseCallback):
    """Saves VecNormalize stats next to the best model whenever EvalCallback finds a new best."""

    def __init__(self, save_path: Path):
        super().__init__()
        self.save_path = save_path

    def _on_step(self) -> bool:
        env = self.model.get_vec_normalize_env()
        if env is not None:
            env.save(str(self.save_path / "vecnormalize.pkl"))
        return True


class ProgressFileCallback(BaseCallback):
    """Writes progress.json every few seconds so a supervisor (the GPU worker agent) can report progress."""

    def __init__(self, path: Path, total: int, eval_cb: EvalCallback | None = None, every_s: float = 2.0):
        super().__init__()
        self.path, self.total, self.eval_cb, self.every_s = path, total, eval_cb, every_s
        self._t0 = self._last = 0.0

    def _write(self, done: bool = False) -> None:
        elapsed = max(time.time() - self._t0, 1e-6)

        def finite(x):  # EvalCallback starts at -inf, which is not valid JSON
            return float(x) if x is not None and math.isfinite(x) else None

        data = {"timesteps": int(self.num_timesteps), "total_timesteps": self.total, "elapsed_s": round(elapsed, 1),
                "steps_per_s": round(self.num_timesteps / elapsed, 1), "finished": done,
                "eval_mean_reward": finite(self.eval_cb.last_mean_reward) if self.eval_cb else None,
                "best_mean_reward": finite(self.eval_cb.best_mean_reward) if self.eval_cb else None,
                "updated_at": time.time()}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(self.path)

    def _on_training_start(self) -> None:
        self._t0 = time.time()
        self._write()

    def _on_step(self) -> bool:
        if time.time() - self._last >= self.every_s:
            self._last = time.time()
            self._write()
        return True

    def _on_training_end(self) -> None:
        self._write(done=True)


def make_env(cfg: dict, n_envs: int, seed: int, training: bool, vec_env: str | None = None) -> VecEnv:
    vec_cls = SubprocVecEnv if (vec_env or cfg["vec_env"]) == "subproc" and n_envs > 1 else DummyVecEnv
    env = make_vec_env(cfg["env_id"], n_envs=n_envs, seed=seed, env_kwargs=cfg["env_kwargs"], vec_env_cls=vec_cls)
    norm = cfg["normalize"]
    if norm.get("obs") or norm.get("reward"):
        env = VecNormalize(
            env,
            training=training,
            norm_obs=bool(norm.get("obs")),
            norm_reward=bool(norm.get("reward")) and training,
            clip_obs=float(norm.get("clip_obs", 10.0)),
            gamma=float(cfg["ppo"]["gamma"]),
        )
    return env


def train(cfg: dict, run_dir: Path) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    with open(run_dir / "config.yaml", "w") as f:
        yaml.safe_dump(cfg, f, sort_keys=False)

    n_envs = int(cfg["n_envs"])
    seed = int(cfg["seed"])
    env = make_env(cfg, n_envs=n_envs, seed=seed, training=True)
    eval_env = make_env(cfg, n_envs=1, seed=seed + 10_000, training=False, vec_env="dummy")

    model = PPO(
        "MlpPolicy",
        env,
        seed=seed,
        device=cfg["device"],
        tensorboard_log=str(run_dir / "tb"),
        verbose=1,
        **ppo_kwargs(cfg),
    )

    callbacks: list[BaseCallback] = []
    eval_cb = None
    eval_cfg = cfg.get("eval") or {}
    if eval_cfg.get("freq"):
        best_dir = run_dir / "best"
        best_dir.mkdir(exist_ok=True)
        eval_cb = EvalCallback(
            eval_env,
            n_eval_episodes=int(eval_cfg.get("episodes", 5)),
            eval_freq=max(int(eval_cfg["freq"]) // n_envs, 1),
            best_model_save_path=str(best_dir),
            log_path=str(run_dir / "eval"),
            deterministic=True,
            callback_on_new_best=SaveVecNormalizeCallback(best_dir),
        )
        callbacks.append(eval_cb)
    callbacks.append(ProgressFileCallback(run_dir / "progress.json", int(cfg["total_timesteps"]), eval_cb))
    if cfg.get("checkpoint_freq"):
        callbacks.append(
            CheckpointCallback(
                save_freq=max(int(cfg["checkpoint_freq"]) // n_envs, 1),
                save_path=str(run_dir / "checkpoints"),
                name_prefix="ppo",
                save_vecnormalize=True,
            )
        )

    try:
        model.learn(total_timesteps=int(cfg["total_timesteps"]), callback=callbacks,
                    progress_bar=bool(cfg.get("progress_bar", True)))
    except KeyboardInterrupt:
        print("\nInterrupted, saving current policy...")
    finally:
        model.save(run_dir / "final_model")
        if isinstance(env, VecNormalize):
            env.save(str(run_dir / "vecnormalize.pkl"))
        env.close()
        eval_env.close()
    print(f"Run saved to {run_dir}")
    return run_dir


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", type=Path, help="YAML config (see configs/)")
    p.add_argument("--env", dest="env_id", help="Override env_id")
    p.add_argument("--total-timesteps", type=int)
    p.add_argument("--n-envs", type=int)
    p.add_argument("--seed", type=int)
    p.add_argument("--device", help="cpu | cuda | auto")
    p.add_argument("--run-dir", type=Path, help="Output directory (default: runs/<env>/<timestamp>_s<seed>)")
    p.add_argument("--set", dest="overrides", action="append", default=[], metavar="KEY=VALUE",
                   help="Override any config key, e.g. --set ppo.n_steps=2048 (repeatable)")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    cfg = load_config(args.config, args.overrides)
    for key in ("env_id", "total_timesteps", "n_envs", "seed", "device"):
        value = getattr(args, key)
        if value is not None:
            cfg[key] = value
    run_dir = args.run_dir or SIM_ROOT / "runs" / cfg["env_id"] / f"{time.strftime('%Y%m%d-%H%M%S')}_s{cfg['seed']}"
    train(cfg, run_dir)


if __name__ == "__main__":
    main()
