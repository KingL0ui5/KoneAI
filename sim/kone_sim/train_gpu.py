"""Massively parallel PPO on the GPU: rsl_rl's PPO on thousands of MuJoCo Warp pick-and-place worlds per GPU.

    uv run python -m kone_sim.train_gpu --config configs/pick_place_gpu.yaml --run-dir runs/pp_gpu
    uv run python -m kone_sim.train_gpu --config configs/pick_place_gpu.yaml --run-dir runs/pp_gpu --num-envs 4096 \\
        --total-timesteps 50000000 --set rsl_rl.algorithm.entropy_coef=0.01
    uv run python -m kone_sim.train_gpu --config configs/pick_place_gpu.yaml --run-dir runs/pp_gpu --resume runs/pp_gpu

Multi-GPU (data parallel, one process per GPU, rsl_rl's torch.distributed support): set ``gpus: N | all`` in the
config (or ``--gpus``). Launched as above, the script re-executes itself under torchrun; launching torchrun yourself
is the same thing:

    python -m torch.distributed.run --standalone --nproc_per_node=8 -m kone_sim.train_gpu --config ... --run-dir ...

Every rank builds its own env of ``num_envs`` worlds on ``cuda:<local rank>`` with seed ``seed + 1000 * rank``;
gradients, the observation normaliser and the adaptive learning rate are synchronised by rsl_rl. Rank 0 alone writes
the run directory; timesteps there are summed over all ranks.

Run directory (read by the worker agent, the backend, play/eval and the live station):
    config.yaml        resolved config (num_envs = worlds per GPU actually used, gpus = ranks used)
    progress.json      timesteps, total_timesteps, elapsed_s, steps_per_s, finished, eval_mean_reward,
                       best_mean_reward, success_rate, ... rewritten every few seconds
    tb/                TensorBoard: the website's tags (rollout/ep_rew_mean, rollout/ep_len_mean, eval/success_rate,
                       eval/mean_reward, train/value_loss, train/approx_kl, time/fps; x = env timesteps) and rsl_rl's own
                       (x = iteration)
    model_<iter>.pt    rsl_rl checkpoints (--resume)
    policy.pt          TorchScript: raw float32 [B, 34] observation -> deterministic action in [-1, 1] [B, 4]
                       (observation normalisation baked in); policy.json metadata; policy.onnx (same graph)
    best/policy.pt     the same for the iteration with the best success rate (+ best/policy.json)

SIGINT / SIGTERM (the worker's "stop"): finish the current iteration, save a checkpoint, export, exit 0.
A second signal aborts at once (the finally block still saves).
"""

from __future__ import annotations

import argparse
import copy
import gc
import json
import math
import os
import re
import signal
import sys
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable

import torch
import torch.nn as nn
import yaml
from rsl_rl.env import VecEnv
from rsl_rl.runners import OnPolicyRunner
from rsl_rl.utils import find_nonfinite, raise_if_nonfinite
from tensordict import TensorDict

from kone_sim.config import _coerce_numbers, _deep_merge, apply_override

SIM_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV_CLASS = "kone_sim.warp_env:PickPlaceWarpEnv"
OBS_VERSION = "pick_place_obs/v1"  # == kone_sim.envs.pick_place.OBS_VERSION (checked in export_policy)
PPO_BYTES_PER_ENV = 64 * 1024  # rollout storage + minibatch activations per world at 24 steps (measured ~45-60 KiB)
GPU_RESERVE_BYTES = 768 * 1024**2  # CUDA context growth, cuBLAS workspaces, fragmentation

DEFAULTS: dict[str, Any] = {
    "trainer": "rsl_rl",
    "env_id": "KonePickPlace-v0",
    "env_class": DEFAULT_ENV_CLASS,
    "env_kwargs": {},
    "max_steps": 300,
    "seed": 0,
    "device": "cuda:0",
    "gpus": 1,
    "num_envs": "auto",
    "num_envs_cap": 16384,
    "mem_fraction": 0.75,
    "total_timesteps": 100_000_000,
    "progress_every_s": 3.0,
    "success_window": 5,
    "best_min_episodes": 200,
    "random_episode_start": True,
    "rsl_rl": {
        "num_steps_per_env": 24,
        "save_interval": 50,
        "check_for_nan": True,
        "obs_groups": {"actor": ["policy"], "critic": ["policy"]},
        "algorithm": {"class_name": "PPO", "learning_rate": 1e-3, "schedule": "adaptive", "desired_kl": 0.01,
                      "num_learning_epochs": 5, "num_mini_batches": 4, "clip_param": 0.2, "gamma": 0.99,
                      "lam": 0.95, "value_loss_coef": 1.0, "use_clipped_value_loss": True, "entropy_coef": 0.005,
                      "max_grad_norm": 1.0},
        "actor": {"class_name": "MLPModel", "hidden_dims": [256, 128, 64], "activation": "elu",
                  "obs_normalization": True,
                  "distribution_cfg": {"class_name": "GaussianDistribution", "init_std": 1.0, "std_type": "scalar"}},
        "critic": {"class_name": "MLPModel", "hidden_dims": [256, 128, 64], "activation": "elu",
                   "obs_normalization": True},
    },
}


# ---------------------------------------------------------------------------------------------------- config
def load_gpu_config(path: str | Path | None, overrides: list[str] | None = None) -> dict[str, Any]:
    user = {}
    if path is not None:
        with open(path) as f:
            user = _coerce_numbers(yaml.safe_load(f) or {})
    cfg = _deep_merge(DEFAULTS, user)
    for assignment in overrides or []:
        apply_override(cfg, assignment)
    return cfg


def dist_info() -> tuple[int, int, int]:
    """(rank, local_rank, world_size) from torchrun's environment; (0, 0, 1) when launched plainly."""
    return int(os.getenv("RANK", "0")), int(os.getenv("LOCAL_RANK", "0")), int(os.getenv("WORLD_SIZE", "1"))


def resolve_gpus(cfg: dict) -> int:
    """Number of data-parallel ranks: ``gpus`` (1, N or "all") limited to the visible CUDA devices."""
    if not str(cfg.get("device", "cuda")).startswith("cuda") or not torch.cuda.is_available():
        return 1
    have = torch.cuda.device_count()
    want = cfg.get("gpus", 1)
    n = have if want in ("all", "auto", None) else int(want)
    if n > have:
        print(f"[train_gpu] gpus={n} requested, {have} visible: using {have}", flush=True)
    return max(1, min(n, have))


def load_scene(env_kwargs: dict) -> tuple[dict, dict]:
    """(scene, remaining env kwargs): the scene from ``scene`` / ``scene_file`` or the built-in demo brief."""
    kw = dict(env_kwargs or {})
    scene = kw.pop("scene", None)
    scene_file = kw.pop("scene_file", None)
    for key in ("render_mode", "width", "height"):  # CPU-env rendering options, meaningless here
        kw.pop(key, None)
    if scene is None and scene_file:
        path = Path(scene_file)
        if not path.is_absolute() and not path.exists():
            path = SIM_ROOT / path
        scene = json.loads(path.read_text())
    if scene is None:
        from kone_sim.envs.pick_place import DEMO_BRIEF
        from kone_sim.scene import brief_to_scene

        scene = brief_to_scene(DEMO_BRIEF, scene_id="pick_place_demo")
    return scene, kw


def default_env_factory(cfg: dict) -> Callable[..., Any]:
    """make(num_envs, device, seed) -> env with the PickPlaceWarpEnv interface (``env_class`` picks the class)."""
    from rsl_rl.utils import resolve_callable

    cls = resolve_callable(cfg.get("env_class") or DEFAULT_ENV_CLASS)
    scene, kw = load_scene(cfg.get("env_kwargs") or {})

    def make(num_envs: int, device: str, seed: int):
        return cls(scene, num_envs=int(num_envs), device=device, max_steps=int(cfg["max_steps"]), seed=int(seed), **kw)

    return make


# --------------------------------------------------------------------------------------- num_envs: auto
def _device_index(device: str) -> int:
    return torch.device(device).index or 0


def _allocated(device: str) -> int:
    """Bytes held by warp's memory pool and torch's allocator on ``device`` (what a probe env allocates)."""
    total = torch.cuda.memory_allocated(device)
    try:
        import warp as wp

        if wp.is_mempool_enabled(device):
            total += int(wp.get_mempool_used_mem_current(device))
    except Exception:
        pass
    return total


def _free(device: str) -> int:
    torch.cuda.synchronize(device)
    return int(torch.cuda.mem_get_info(_device_index(device))[0])


def probe_bytes_per_world(make: Callable, device: str, sizes: tuple[int, int] = (256, 1024),
                          seed: int = 0) -> tuple[float, float]:
    """(bytes per world, fixed bytes) from two probe envs: allocations scale linearly with the world count.

    Each probe resets and steps a few times (so CUDA graphs are captured and every buffer exists). The per-world slope
    comes from the allocators (exact, unaffected by pooling); the fixed part (kernels, graphs, model) from the first
    probe's drop in free device memory.
    """
    used, fixed_seen = [], 0
    for n in sizes:
        gc.collect()
        free0, alloc0 = _free(device), _allocated(device)
        env = make(n, device, seed)  # the run's seed: the env's cached reset bank is reused
        env.reset()
        for _ in range(3):
            env.step(torch.rand(n, env.num_actions, device=device) * 2 - 1)
        free1, alloc1 = _free(device), _allocated(device)
        used.append(max(alloc1 - alloc0, 1))
        fixed_seen = max(fixed_seen, free0 - free1)
        if hasattr(env, "close"):
            env.close()
        del env
        gc.collect()
        torch.cuda.empty_cache()
    slope = max((used[1] - used[0]) / (sizes[1] - sizes[0]), used[1] / sizes[1] * 0.5, 1.0)
    fixed = max(fixed_seen - slope * sizes[0], 0.0)
    return slope, fixed


def auto_num_envs(cfg: dict, make: Callable, device: str, seed: int = 0) -> tuple[int, dict]:
    """Worlds for this GPU: fill ``mem_fraction`` of the free memory, multiple of 1024, at most ``num_envs_cap``."""
    if not device.startswith("cuda"):
        return 64, {"reason": "cpu device"}
    torch.cuda.init()
    free_start = _free(device)
    slope, fixed = probe_bytes_per_world(make, device, seed=seed)
    steps = int(cfg["rsl_rl"]["num_steps_per_env"])
    per_env = slope * 1.25 + PPO_BYTES_PER_ENV * steps / 24
    budget = free_start * float(cfg.get("mem_fraction", 0.75)) - fixed - GPU_RESERVE_BYTES
    n = int(budget // per_env)
    cap = int(cfg.get("num_envs_cap") or 32768)
    n = min(n, cap)
    if n >= 2048:
        n = n // 1024 * 1024
    elif n >= 64:
        n = 2 ** int(math.log2(n))
    else:
        raise RuntimeError(f"not enough GPU memory for 64 worlds ({free_start / 2**30:.1f} GiB free, "
                           f"{slope / 2**10:.0f} KiB per world)")
    info = {"free_gib": round(free_start / 2**30, 2), "kib_per_world": round(slope / 1024, 1),
            "fixed_mib": round(fixed / 2**20, 1), "num_envs": n, "cap": cap}
    return n, info


# ------------------------------------------------------------------------------------------- VecEnv adapter
class RslVecEnv(VecEnv):
    """PickPlaceWarpEnv (gymnasium-style 5-tuple step, auto-reset) as an rsl_rl 6 VecEnv.

    ``time_outs`` = truncated and not terminated, so PPO bootstraps the value at time limits. Episode return, length
    and success are counted here on the GPU and read once per iteration (``pop_stats``); the env's ``info["log"]``
    is passed on to rsl_rl's logger.
    """

    def __init__(self, env, cfg: dict | None = None):
        self.env = env
        self.num_envs = int(env.num_envs)
        self.num_actions = int(env.num_actions)
        self.num_obs = int(getattr(env, "num_obs", 34))
        self.max_episode_length = int(env.max_episode_length)
        self.device = env.device
        self.cfg = cfg or {}
        n, dev = self.num_envs, self.device
        self.episode_length_buf = torch.zeros(n, dtype=torch.long, device=dev)
        self._ret = torch.zeros(n, dtype=torch.float32, device=dev)
        self._stats = torch.zeros(4, dtype=torch.float64, device=dev)  # episodes, successes, return sum, length sum
        self._obs = env.reset().float().clone()

    def get_observations(self) -> TensorDict:
        return TensorDict({"policy": self._obs}, batch_size=[self.num_envs])

    def step(self, actions: torch.Tensor):
        obs, rew, terminated, truncated, info = self.env.step(actions.clamp(-1.0, 1.0))
        rew = rew.float()
        terminated, truncated = terminated.bool(), truncated.bool()
        done = terminated | truncated
        d = done.float()
        self._ret += rew
        self.episode_length_buf += 1
        succ = info.get("is_success")
        succ = (succ.bool() & done).float() if succ is not None else torch.zeros_like(d)
        self._stats += torch.stack([d.sum(), succ.sum(), (self._ret * d).sum(),
                                    (self.episode_length_buf.float() * d).sum()]).double()
        self._ret.mul_(1.0 - d)
        self.episode_length_buf.mul_((~done).long())
        # The env may update its obs buffer in place on the next step; PPO keeps this reference until then.
        self._obs = obs.float().clone()
        extras: dict[str, Any] = {"time_outs": truncated & ~terminated}
        log = info.get("log")
        if log:
            extras["log"] = {(k if "/" in k else f"Episode/{k}"): v for k, v in log.items()}
        return self.get_observations(), rew, done, extras

    def randomize_episode_starts(self, generator: torch.Generator | None = None) -> bool:
        """Start every world at a random point of its time limit (Isaac Lab's init_at_random_ep_len), so episode ends
        and resets are spread over all iterations instead of arriving together. Needs the env's episode_length_buf."""
        buf = getattr(self.env, "episode_length_buf", None)
        if not isinstance(buf, torch.Tensor):
            return False
        start = torch.randint(0, self.max_episode_length, (self.num_envs,), device=buf.device, generator=generator)
        buf.copy_(start.to(buf.dtype))
        self.episode_length_buf.copy_(start.to(self.episode_length_buf.device))
        return True

    def pop_stats(self) -> torch.Tensor:
        out = self._stats.clone()
        self._stats.zero_()
        return out

    def close(self) -> None:
        if hasattr(self.env, "close"):
            self.env.close()


# ------------------------------------------------------------------------------------------------- export
class DeployPolicy(nn.Module):
    """Raw observation -> deterministic action clipped to [-1, 1] (normaliser and MLP from rsl_rl's JIT copy)."""

    def __init__(self, core: nn.Module):
        super().__init__()
        self.core = core

    def forward(self, obs: torch.Tensor) -> torch.Tensor:
        return torch.clamp(self.core(obs.to(torch.float32)), -1.0, 1.0)


def _atomic(path: Path, write: Callable[[Path], None]) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    write(tmp)
    tmp.replace(path)


def export_policy(actor: nn.Module, out_dir: Path, meta: dict, onnx: bool = True) -> None:
    """policy.pt (TorchScript, CPU), policy.json and, if the exporter works, policy.onnx in ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    was_training = actor.training
    actor.eval()
    try:
        model = DeployPolicy(actor.as_jit()).to("cpu").eval()
        model.requires_grad_(False)
    finally:
        actor.train(was_training)
    scripted = torch.jit.script(model)
    _atomic(out_dir / "policy.pt", lambda p: scripted.save(str(p)))
    obs_dim = int(meta.get("obs_dim", 34))
    if onnx:
        try:
            import warnings

            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                _atomic(out_dir / "policy.onnx", lambda p: torch.onnx.export(
                    model, (torch.zeros(1, obs_dim),), str(p), input_names=["obs"], output_names=["actions"],
                    dynamic_axes={"obs": {0: "batch"}, "actions": {0: "batch"}}, opset_version=18, dynamo=False))
        except Exception as e:  # nice-to-have only
            print(f"[train_gpu] ONNX export skipped: {type(e).__name__}: {e}", flush=True)
    _atomic(out_dir / "policy.json", lambda p: p.write_text(json.dumps(meta, indent=1)))


# -------------------------------------------------------------------------------------------------- train
class _StopFlag:
    """First SIGINT/SIGTERM: stop after the current iteration. Second: KeyboardInterrupt."""

    def __init__(self):
        self.set = False
        self._old = {}

    def install(self) -> None:
        for sig in (signal.SIGINT, signal.SIGTERM):
            self._old[sig] = signal.signal(sig, self._handle)

    def _handle(self, signum, _frame) -> None:
        if self.set:
            raise KeyboardInterrupt
        self.set = True
        print(f"\n[train_gpu] {signal.Signals(signum).name}: stopping after this iteration, then saving", flush=True)

    def restore(self) -> None:
        for sig, old in self._old.items():
            signal.signal(sig, old)


def _latest_checkpoint(path: Path) -> Path:
    if path.is_file():
        return path
    ckpts = sorted(path.glob("model_*.pt"), key=lambda p: int(re.findall(r"\d+", p.stem)[-1]))
    if not ckpts:
        raise FileNotFoundError(f"no model_<iter>.pt in {path}")
    return ckpts[-1]


def _approx_kl(alg, max_samples: int = 16384) -> float:
    """KL(old || new) on a sample of the last rollout (the storage keeps its data after update())."""
    st = alg.storage
    params = getattr(st, "distribution_params", None)
    if params is None:
        return float("nan")
    obs = st.observations.flatten(0, 1)
    old = tuple(p.flatten(0, 1) for p in params)
    n = obs.batch_size[0]
    idx = torch.randint(0, n, (min(n, max_samples),), device=old[0].device)
    with torch.no_grad():
        alg.actor(obs[idx], stochastic_output=True)
        new = alg.actor.output_distribution_params
        kl = alg.actor.get_kl_divergence(tuple(p[idx] for p in old), new)
    return float(kl.mean())


def _write_progress(path: Path, data: dict) -> None:
    _atomic(path, lambda p: p.write_text(json.dumps(data)))


def train(cfg: dict, run_dir: Path, resume: Path | None = None, env_factory: Callable | None = None,
          max_iterations: int | None = None) -> Path:
    """Train with rsl_rl PPO; returns the run directory. ``env_factory(num_envs, device, seed)`` overrides the env."""
    cfg = copy.deepcopy(cfg)
    rank, local_rank, world = dist_info()
    is_main = rank == 0
    device = str(cfg.get("device", "cuda:0"))
    if world > 1:
        device = f"cuda:{local_rank}"
    if device.startswith("cuda"):
        torch.cuda.set_device(torch.device(device))
    seed = int(cfg.get("seed", 0)) + 1000 * rank
    torch.manual_seed(seed)
    run_dir = Path(run_dir)
    if is_main:
        run_dir.mkdir(parents=True, exist_ok=True)

    make = env_factory or default_env_factory(cfg)
    probe_info = None
    if cfg.get("num_envs") in ("auto", None):
        num_envs, probe_info = auto_num_envs(cfg, make, device, seed)
        print(f"[train_gpu] rank {rank} num_envs auto: {probe_info}", flush=True)
    else:
        num_envs = int(cfg["num_envs"])
    env = make(num_envs, device, seed)
    venv = RslVecEnv(env, cfg)

    cfg["num_envs"] = num_envs
    cfg["gpus"] = world
    cfg["device"] = device if world == 1 else "cuda"
    if probe_info:
        cfg["num_envs_probe"] = probe_info
    train_cfg = copy.deepcopy(cfg["rsl_rl"])
    steps = int(train_cfg["num_steps_per_env"])
    runner = OnPolicyRunner(venv, train_cfg, log_dir=str(run_dir / "tb") if is_main else None, device=device)
    runner.logger.git_status_repos = []  # rsl_rl would store the whole repo's git diff in tb/git/
    alg = runner.alg
    distributed = runner.is_distributed

    # Worlds summed over ranks: one iteration's samples.
    envs_total = torch.tensor([num_envs], dtype=torch.long, device=device)
    if distributed:
        torch.distributed.all_reduce(envs_total)
    per_iter = int(envs_total.item()) * steps

    timesteps, best_success, start_it = 0, -1.0, 0
    if resume is not None:
        ckpt = _latest_checkpoint(Path(resume))
        infos = runner.load(str(ckpt), map_location=device) or {}
        timesteps = int(infos.get("timesteps", (runner.current_learning_iteration + 1) * per_iter))
        best_success = float(infos.get("best_success", -1.0))
        start_it = runner.current_learning_iteration + 1
        print(f"[train_gpu] resumed from {ckpt} (iteration {runner.current_learning_iteration}, "
              f"{timesteps} steps)", flush=True)
    total = int(cfg["total_timesteps"])
    if is_main:
        with open(run_dir / "config.yaml", "w") as f:
            yaml.safe_dump(cfg, f, sort_keys=False)

    meta_base = {"obs_version": getattr(env, "obs_version", OBS_VERSION), "obs_dim": venv.num_obs, "act_dim": venv.num_actions,
                 "trainer": "rsl_rl", "env_id": cfg.get("env_id"), "num_envs": num_envs, "gpus": world}
    progress_path = run_dir / "progress.json"
    window: deque = deque(maxlen=max(1, int(cfg.get("success_window", 5))))
    last = {"rew": None, "len": None, "success": None}
    best_rew: float | None = None
    t0 = time.time()
    session_start_steps = timesteps
    last_progress = 0.0
    it = start_it

    def progress(done: bool = False) -> None:
        elapsed = max(time.time() - t0, 1e-6)
        _write_progress(progress_path, {
            "timesteps": timesteps, "total_timesteps": total, "elapsed_s": round(elapsed, 1),
            "steps_per_s": round((timesteps - session_start_steps) / elapsed, 1), "finished": done,
            "eval_mean_reward": last["rew"], "best_mean_reward": best_rew, "updated_at": time.time(),
            "success_rate": last["success"], "best_success_rate": best_success if best_success >= 0 else None,
            "ep_len_mean": last["len"], "iteration": it, "num_envs": num_envs, "gpus": world})

    def checkpoint() -> None:
        runner.current_learning_iteration = max(it - 1, 0)
        runner.save(str(run_dir / f"model_{max(it - 1, 0)}.pt"),
                    infos={"timesteps": timesteps, "best_success": best_success, "num_envs": num_envs, "gpus": world})

    if cfg.get("random_episode_start", True) and resume is None:
        venv.randomize_episode_starts()

    stop = _StopFlag()
    stop.install()
    if is_main:
        progress()
    iterations_done = 0
    try:
        obs = venv.get_observations().to(device)
        alg.train_mode()
        if distributed:
            alg.broadcast_parameters()
        runner.logger.init_logging_writer()
        writer = runner.logger.writer
        while timesteps < total and (max_iterations is None or iterations_done < max_iterations):
            start = time.time()
            with torch.inference_mode():
                nonfinite: dict[str, torch.Tensor] = {}
                for _ in range(steps):
                    actions = alg.act(obs)
                    obs, rewards, dones, extras = venv.step(actions.to(venv.device))
                    if train_cfg.get("check_for_nan", True):
                        for source, flag in find_nonfinite(obs, rewards, dones, extras).items():
                            nonfinite[source] = nonfinite[source] | flag if source in nonfinite else flag
                    obs, rewards, dones = obs.to(device), rewards.to(device), dones.to(device)
                    step_dict = alg.process_env_step(obs, rewards, dones, extras)
                    runner.logger.process_env_step(dones, extras, step_dict)
                raise_if_nonfinite(nonfinite)
                collect_time = time.time() - start
                start = time.time()
                alg.compute_returns(obs)
            loss_dict, stats_dict = alg.update()
            learn_time = time.time() - start
            approx_kl = _approx_kl(alg)
            runner.current_learning_iteration = it
            timesteps += per_iter
            iterations_done += 1

            # Episode stats and the stop flag, agreed over all ranks (they must leave the loop together).
            packed = torch.cat([venv.pop_stats(), torch.tensor([float(stop.set)], dtype=torch.float64,
                                                              device=venv.device)]).to(device)
            if distributed:
                torch.distributed.all_reduce(packed)
            episodes, successes, ret_sum, len_sum, stop_votes = packed.tolist()
            window.append((episodes, successes, ret_sum, len_sum))

            runner.logger.log(it=it, start_it=start_it, total_it=start_it + max(1, math.ceil(total / per_iter)),
                              collect_time=collect_time, learn_time=learn_time, loss_dict=loss_dict,
                              stats_dict=stats_dict)
            it += 1
            if is_main:
                w_eps, w_succ, w_ret, w_len = (sum(x[i] for x in window) for i in range(4))
                fps = per_iter / max(collect_time + learn_time, 1e-9)
                if w_eps > 0:
                    last["rew"], last["len"], last["success"] = w_ret / w_eps, w_len / w_eps, w_succ / w_eps
                    best_rew = last["rew"] if best_rew is None else max(best_rew, last["rew"])
                    if writer is not None:
                        writer.add_scalar("rollout/ep_rew_mean", last["rew"], timesteps)
                        writer.add_scalar("rollout/ep_len_mean", last["len"], timesteps)
                        writer.add_scalar("eval/mean_reward", last["rew"], timesteps)
                        writer.add_scalar("eval/success_rate", last["success"], timesteps)
                if writer is not None:
                    writer.add_scalar("train/value_loss", loss_dict["value"], timesteps)
                    writer.add_scalar("train/policy_gradient_loss", loss_dict["surrogate"], timesteps)
                    writer.add_scalar("train/entropy_loss", loss_dict["entropy"], timesteps)
                    writer.add_scalar("train/approx_kl", approx_kl, timesteps)
                    writer.add_scalar("train/learning_rate", alg.learning_rate, timesteps)
                    writer.add_scalar("train/std", stats_dict.get("Model/mean_policy_std", float("nan")), timesteps)
                    writer.add_scalar("time/fps", fps, timesteps)
                # Best policy by success rate (pooled over the window; ties broken by later = more trained).
                if w_eps >= int(cfg.get("best_min_episodes", 200)) and last["success"] is not None \
                        and last["success"] >= best_success and (last["success"] > best_success or last["success"] > 0):
                    best_success = last["success"]
                    export_policy(alg.get_policy(), run_dir / "best",
                                  {**meta_base, "iteration": it - 1, "timesteps": timesteps,
                                   "success_rate": best_success, "mean_reward": last["rew"]}, onnx=False)
                if (it - 1) % int(train_cfg["save_interval"]) == 0:
                    checkpoint()
                if time.time() - last_progress >= float(cfg.get("progress_every_s", 3.0)):
                    last_progress = time.time()
                    progress()
            if stop_votes > 0:
                break
    finally:
        stop.restore()
        if is_main:
            if iterations_done > 0 or not (run_dir / "policy.pt").exists():
                checkpoint()
                export_policy(alg.get_policy(), run_dir,
                              {**meta_base, "iteration": max(it - 1, 0), "timesteps": timesteps,
                               "success_rate": last["success"], "best_success_rate":
                                   best_success if best_success >= 0 else None})
                if not (run_dir / "best" / "policy.pt").exists():  # no episode finished yet: best = final
                    export_policy(alg.get_policy(), run_dir / "best",
                                  {**meta_base, "iteration": max(it - 1, 0), "timesteps": timesteps,
                                   "success_rate": last["success"]}, onnx=False)
            progress(done=True)
            if runner.logger.writer is not None:
                runner.logger.writer.flush()
                runner.logger.writer.close()
        venv.close()
        if distributed and torch.distributed.is_initialized():
            torch.distributed.destroy_process_group()
    if is_main:
        print(f"Run saved to {run_dir}", flush=True)
    return run_dir


# --------------------------------------------------------------------------------------------------- CLI
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", type=Path, default=SIM_ROOT / "configs" / "pick_place_gpu.yaml")
    p.add_argument("--run-dir", type=Path, help="Output directory (default: runs/<env>/<timestamp>_gpu_s<seed>)")
    p.add_argument("--num-envs", help="worlds per GPU: an int or 'auto'")
    p.add_argument("--gpus", help="data-parallel GPUs: 1, N or 'all'")
    p.add_argument("--total-timesteps", type=int)
    p.add_argument("--seed", type=int)
    p.add_argument("--device", help="cuda:0 | cpu (single process)")
    p.add_argument("--resume", type=Path, help="checkpoint file or run dir (latest model_<iter>.pt)")
    p.add_argument("--set", dest="overrides", action="append", default=[], metavar="KEY=VALUE",
                   help="Override any config key, e.g. --set rsl_rl.algorithm.entropy_coef=0.01 (repeatable)")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = parse_args(argv)
    cfg = load_gpu_config(args.config, args.overrides)
    if args.num_envs is not None:
        cfg["num_envs"] = args.num_envs if args.num_envs == "auto" else int(args.num_envs)
    if args.gpus is not None:
        cfg["gpus"] = args.gpus if args.gpus == "all" else int(args.gpus)
    for key in ("total_timesteps", "seed", "device"):
        value = getattr(args, key)
        if value is not None:
            cfg[key] = value
    run_dir = args.run_dir or SIM_ROOT / "runs" / cfg["env_id"] / f"{time.strftime('%Y%m%d-%H%M%S')}_gpu_s{cfg['seed']}"
    if "--run-dir" not in argv:
        argv += ["--run-dir", str(run_dir)]  # every rank must write to the same place

    if "WORLD_SIZE" not in os.environ:
        n = resolve_gpus(cfg)
        if n > 1:  # one process per GPU under torchrun (inherits signals via the process group)
            cmd = [sys.executable, "-m", "torch.distributed.run", "--standalone", f"--nproc_per_node={n}",
                   "-m", "kone_sim.train_gpu", *argv]
            print(f"[train_gpu] {n} GPUs: {' '.join(cmd)}", flush=True)
            sys.stdout.flush()
            os.execv(sys.executable, cmd)
    train(cfg, run_dir, resume=args.resume)


if __name__ == "__main__":
    main()
