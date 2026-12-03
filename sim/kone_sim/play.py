"""Run a trained policy headless and render it: an MJPEG stream for the browser, or a quick evaluation.

GPU runs (``trainer: rsl_rl``) act through their TorchScript ``policy.pt`` on the CPU env (``evaluate.load_run``).

The GPU worker renders frames (MuJoCo offscreen, EGL) and the browser only shows JPEGs in an ``<img>`` tag, so a
weak laptop can watch any robot, meshes included. Used by ``kone_sim.agent``.
"""

from __future__ import annotations

import io
import time
from collections.abc import Iterator
from pathlib import Path

import numpy as np
from PIL import Image
from stable_baselines3.common.vec_env import VecNormalize

from kone_sim.evaluate import load_run, model_files

BOUNDARY = "frame"


def pick_model(run_dir: Path, which: str = "auto") -> str | None:
    """``auto``: the final policy once training has finished, else the best one evaluated so far.
    SB3 runs: final_model.zip / best/best_model.zip; GPU runs: policy.pt / best/policy.pt (TorchScript)."""
    have = {name: (run_dir / f).is_file() for name, f in model_files(run_dir).items()}
    if which in have:
        return which if have[which] else None
    return "final" if have["final"] else ("best" if have["best"] else None)


def _base_env(env):
    """The MujocoTemplateEnv inside VecNormalize -> DummyVecEnv -> Monitor/TimeLimit (or evaluate.OneEnv)."""
    return (env.unwrapped.envs[0] if isinstance(env, VecNormalize) else env.envs[0]).unwrapped


def jpeg(frame: np.ndarray, quality: int = 80) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(frame).save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def _protocol_cfg(run_dir: Path) -> dict | None:
    """The run's config if it is a pipetting-protocol run (KoneProtocol-v0, GPU env only), else None."""
    import yaml

    f = run_dir / "config.yaml"
    try:
        cfg = yaml.safe_load(f.read_text()) or {}
    except (OSError, ValueError):
        return None
    return cfg if cfg.get("env_id") == "KoneProtocol-v0" else None


def _protocol_mjpeg(run_dir: Path, model_name: str, fps: float, max_seconds: float, width: int, height: int) -> Iterator[bytes]:
    """Protocol runs have no CPU env: render the GPU env (one world) driven by the TorchScript policy, at 25 fps."""
    from kone_sim.evaluate import model_files
    from kone_sim.play_protocol import protocol_frames

    cfg = _protocol_cfg(run_dir) or {}
    policy = run_dir / model_files(run_dir)[model_name]
    kw = {k: v for k, v in (cfg.get("env_kwargs") or {}).items() if k not in ("scene_file", "render_mode")}
    frames = protocol_frames(str(policy), episodes=10**6, seed=0, width=width, height=height, env_kwargs=kw,
                             max_steps=int(cfg.get("max_steps", 400)))
    dt = 1.0 / 25.0  # protocol_frames renders every 2nd 50 Hz step
    t_end = time.monotonic() + max_seconds
    nxt = time.monotonic()
    try:
        for frame in frames:
            if time.monotonic() > t_end:
                break
            data = jpeg(frame)
            yield (f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(data)}\r\n\r\n").encode() + data + b"\r\n"
            nxt += dt
            time.sleep(max(0.0, nxt - time.monotonic()))
            if nxt < time.monotonic() - 1.0:
                nxt = time.monotonic()
    finally:
        frames.close()


def mjpeg_frames(run_dir: Path, which: str = "auto", fps: float = 25.0, max_seconds: float = 600.0,
                 width: int = 640, height: int = 480) -> Iterator[bytes]:
    """Yield multipart/x-mixed-replace parts of the policy acting in real time, episode after episode."""
    model_name = pick_model(run_dir, which)
    if model_name is None:
        raise FileNotFoundError(f"no trained policy in {run_dir} yet")
    if _protocol_cfg(run_dir) is not None:
        yield from _protocol_mjpeg(run_dir, model_name, fps, max_seconds, width, height)
        return
    _, env, model = load_run(run_dir, model_name, "rgb_array")
    base = _base_env(env)
    if hasattr(base, "width") and hasattr(base, "height"):  # envs that build their renderer lazily take the size
        base.width, base.height = width, height
    env_fps = (base.metadata or {}).get("render_fps", 50)  # control steps per simulated second
    every = max(1, round(env_fps / fps))  # render every n-th control step
    dt = float(getattr(base, "dt", 1.0 / env_fps)) * every  # KonePickPlace-v0 has no dt: one step is 1/render_fps
    obs = env.reset()
    t_end = time.monotonic() + max_seconds
    nxt, step = time.monotonic(), 0
    try:
        while time.monotonic() < t_end:
            action, _ = model.predict(obs, deterministic=True)
            obs, _, _, _ = env.step(action)  # the vec env resets itself at the end of an episode
            step += 1
            if step % every:
                continue
            data = jpeg(base.render())
            yield (f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(data)}\r\n\r\n").encode() + data + b"\r\n"
            nxt += dt
            time.sleep(max(0.0, nxt - time.monotonic()))
            if nxt < time.monotonic() - 1.0:  # fell behind (slow client): stop trying to catch up
                nxt = time.monotonic()
    finally:
        env.close()


class FrameStream:
    """Runs ``mjpeg_frames`` on one dedicated thread and hands the parts over through a small queue.

    An OpenGL context (EGL on a GPU server, GLX on a desktop) belongs to the thread that created it. A plain
    generator driven by a thread pool hops between threads and crashes the whole process (X BadAccess), so every
    stream gets its own render thread, which also closes the renderer when the viewer goes away.
    """

    def __init__(self, run_dir: Path, which: str = "auto", **kwargs):
        import queue
        import threading

        self._queue: queue.Queue = queue.Queue(maxsize=2)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._produce, args=(run_dir, which, kwargs), daemon=True)
        self._thread.start()

    def _put(self, item) -> bool:
        import queue

        while not self._stop.is_set():
            try:
                self._queue.put(item, timeout=0.5)
                return True
            except queue.Full:
                continue
        return False

    def _produce(self, run_dir: Path, which: str, kwargs: dict) -> None:
        frames = mjpeg_frames(run_dir, which, **kwargs)
        try:
            for part in frames:
                if not self._put(part):
                    break
        except Exception as e:  # surfaced to the reader, which ends the response
            self._put(e)
        finally:
            frames.close()  # closes the env and its GL context on this same thread
            self._put(None)

    def get(self, timeout: float = 30.0):
        """The next part, ``None`` at the end; re-raises a render error."""
        item = self._queue.get(timeout=timeout)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self) -> None:
        self._stop.set()


def evaluate(run_dir: Path, which: str = "auto", episodes: int = 5, seed: int = 0) -> dict:
    """Deterministic rollouts: mean return, episode length and successes (if the env reports ``info["is_success"]``,
    as pick-and-place does: the item ended up in the carton)."""
    model_name = pick_model(run_dir, which)
    if model_name is None:
        raise FileNotFoundError(f"no trained policy in {run_dir} yet")
    cfg, env, model = load_run(run_dir, model_name, None)
    env.seed(seed)
    obs = env.reset()
    returns, lengths, successes = [], [], []
    ep_ret, ep_len = 0.0, 0
    try:
        while len(returns) < episodes:
            action, _ = model.predict(obs, deterministic=True)
            obs, reward, done, infos = env.step(action)
            ep_ret += float(reward[0])
            ep_len += 1
            if done[0]:
                returns.append(ep_ret)
                lengths.append(ep_len)
                if "is_success" in infos[0]:
                    successes.append(bool(infos[0]["is_success"]))
                ep_ret, ep_len = 0.0, 0
    finally:
        env.close()
    return {"env_id": cfg["env_id"], "model": model_name, "episodes": episodes,
            "successes": sum(successes) if successes else None,
            "mean_return": round(float(np.mean(returns)), 3), "std_return": round(float(np.std(returns)), 3),
            "mean_length": round(float(np.mean(lengths)), 1),
            "success_rate": round(sum(successes) / len(successes), 3) if successes else None}
