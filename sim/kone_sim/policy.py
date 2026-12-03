"""A trained pick-and-place policy ("your robot's brain") for the live packing station.

``load_policy(run_dir)`` reads a run of ``KonePickPlace-v0`` (the run folder itself, or the folder that holds it in
``out/``, as ``artifacts/runs/<run_id>/`` does). Two kinds of run:

- GPU runs (``kone_sim.train_gpu``, rsl_rl): a TorchScript ``policy.pt`` (``best/policy.pt`` before ``policy.pt``)
  that takes the RAW observation and returns the clipped action (normalisation baked in), with ``policy.json``
  naming its observation version, which must be ``pick_place_obs/v1``. Loaded on the CPU.
- CPU runs (``kone-train``, SB3): the PPO model (``best/best_model.zip`` before ``final_model.zip``) and the
  VecNormalize observation statistics saved next to it. Observations are normalised here by hand (mean / var /
  clip_obs from the pickled ``obs_rms``), so no Gymnasium env is needed to act.

torch / stable_baselines3 are imported only when a policy is loaded.
"""

from __future__ import annotations

import json
import pickle
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ENV_ID = "KonePickPlace-v0"
PROTOCOL_ENV_ID, PROTOCOL_OBS_VERSION, PROTOCOL_OBS_DIM = "KoneProtocol-v0", "protocol_obs/v1", 27  # pipetting runs
OBS_VERSION = "pick_place_obs/v1"  # = kone_sim.envs.pick_place.OBS_VERSION (not imported: that pulls in gymnasium)
OBS_DIM, ACT_DIM = 34, 4
TORCH_FILES = ("best/policy.pt", "policy.pt")  # GPU runs: best by success rate first
SB3_FILES = ("best/best_model.zip", "final_model.zip")
TORCH_THREADS = 2  # a 34 -> 4 MLP: more threads only add overhead, and the sim server runs several sessions


class PolicyLoadError(RuntimeError):
    pass


@dataclass
class Policy:
    model: object  # stable_baselines3 PPO, or a TorchScript module (kind "torchscript")
    run_id: str
    path: Path  # the folder with the model (``.../out``)
    model_file: str  # "best/policy.pt", "policy.pt", "best/best_model.zip" or "final_model.zip"
    obs_mean: np.ndarray | None = None
    obs_var: np.ndarray | None = None
    clip_obs: float = 10.0
    epsilon: float = 1e-8
    env_id: str = ENV_ID
    kind: str = "sb3"  # "sb3" | "torchscript"
    meta: dict | None = None  # policy.json of a TorchScript policy

    @property
    def protocol(self) -> bool:
        """A pipetting-protocol policy (``KoneProtocol-v0``): drives ``StationSim.protocol_control``."""
        return self.env_id == PROTOCOL_ENV_ID or (self.meta or {}).get("obs_version") == PROTOCOL_OBS_VERSION

    @property
    def obs_size(self) -> int | None:
        if self.kind == "torchscript":
            return int((self.meta or {}).get("obs_dim") or OBS_DIM)
        shape = getattr(getattr(self.model, "observation_space", None), "shape", None)
        return int(np.prod(shape)) if shape else None

    def normalize(self, obs: np.ndarray) -> np.ndarray:
        obs = np.asarray(obs, dtype=np.float32).reshape(-1)
        if self.obs_mean is None:
            return obs
        return np.clip((obs - self.obs_mean) / np.sqrt(self.obs_var + self.epsilon), -self.clip_obs, self.clip_obs).astype(np.float32)

    def act(self, obs: np.ndarray) -> np.ndarray:
        """Deterministic action in [-1, 1] for one raw (unnormalised) observation."""
        obs = np.asarray(obs, dtype=np.float32).reshape(-1)
        if self.obs_size is not None and obs.size != self.obs_size:
            raise ValueError(f"observation has {obs.size} values, the policy expects {self.obs_size}")
        if self.kind == "torchscript":
            return self.act_batch(obs[None])[0]
        obs = self.normalize(obs)
        action, _ = self.model.predict(obs, deterministic=True)
        return np.clip(np.asarray(action, dtype=np.float32).reshape(-1), -1.0, 1.0)

    def act_batch(self, obs: np.ndarray) -> np.ndarray:
        """TorchScript policies: actions [B, 4] for raw observations [B, 34]."""
        import torch

        with torch.inference_mode():
            out = self.model(torch.as_tensor(np.asarray(obs, dtype=np.float32)))
        return np.clip(out.detach().cpu().numpy().astype(np.float32), -1.0, 1.0)


def has_model(folder: Path) -> bool:
    return any((folder / f).is_file() for f in (*TORCH_FILES, *SB3_FILES))


def run_folder(run_dir: str | Path) -> Path:
    """The folder with the trained model: ``run_dir`` itself or its ``out/`` subfolder."""
    p = Path(run_dir)
    for cand in (p, p / "out"):
        if has_model(cand):
            return cand
    raise PolicyLoadError(f"no trained model in {p}")


def run_env_id(folder: Path) -> str | None:
    cfg = folder / "config.yaml"
    if not cfg.is_file():
        return None
    import yaml

    return (yaml.safe_load(cfg.read_text()) or {}).get("env_id")


def _obs_stats(path: Path) -> tuple[np.ndarray, np.ndarray, float, float] | None:
    with open(path, "rb") as f:
        vn = pickle.load(f)  # a VecNormalize without its venv (as VecNormalize.save writes it); needs SB3 importable
    if not getattr(vn, "norm_obs", True) or getattr(vn, "obs_rms", None) is None:
        return None
    rms = vn.obs_rms
    if isinstance(rms, dict):
        raise PolicyLoadError("dict observations are not supported")
    return (np.asarray(rms.mean, dtype=np.float32), np.asarray(rms.var, dtype=np.float32),
            float(getattr(vn, "clip_obs", 10.0)), float(getattr(vn, "epsilon", 1e-8)))


def policy_meta(folder: Path, model_file: str) -> dict | None:
    """``policy.json`` next to the TorchScript file, else the run's own."""
    for cand in ((folder / model_file).parent / "policy.json", folder / "policy.json"):
        if cand.is_file():
            try:
                return json.loads(cand.read_text())
            except ValueError as e:
                raise PolicyLoadError(f"{cand.name} is not valid JSON: {e}") from e
    return None


def load_torchscript(path: Path, obs_dim: int = OBS_DIM) -> object:
    """``torch.jit.load`` on the CPU, with a small thread pool, checked on one zero observation."""
    try:
        import torch
    except ImportError as e:
        raise PolicyLoadError(f"cannot run a policy here: {e}") from e
    if torch.get_num_threads() > TORCH_THREADS:
        torch.set_num_threads(TORCH_THREADS)
    try:
        with warnings.catch_warnings():  # torch 2.15 deprecates TorchScript; it is still the export format here
            warnings.simplefilter("ignore", FutureWarning)
            model = torch.jit.load(str(path), map_location="cpu")
        model.eval()
        with torch.inference_mode():
            out = model(torch.zeros(1, obs_dim))
    except Exception as e:
        raise PolicyLoadError(f"could not load {path.name}: {type(e).__name__}: {e}") from e
    if tuple(getattr(out, "shape", ())) != (1, ACT_DIM):
        raise PolicyLoadError(f"{path.name} returns {tuple(getattr(out, 'shape', ()))} for one observation, "
                              f"expected (1, {ACT_DIM})")
    return model


def _load_torchscript_policy(folder: Path, model_file: str, run_id: str, env_id: str | None) -> Policy:
    meta = policy_meta(folder, model_file) or {}
    version = meta.get("obs_version")
    if version == PROTOCOL_OBS_VERSION or (env_id or meta.get("env_id")) == PROTOCOL_ENV_ID:
        dim = int(meta.get("obs_dim") or PROTOCOL_OBS_DIM)
        model = load_torchscript(folder / model_file, dim)
        return Policy(model=model, run_id=run_id, path=folder, model_file=model_file, env_id=PROTOCOL_ENV_ID,
                      kind="torchscript", meta=meta)
    if version is not None and version != OBS_VERSION:
        raise PolicyLoadError(f"policy observes {version}, the packing station gives {OBS_VERSION}")
    if meta.get("env_id") not in (None, ENV_ID):
        raise PolicyLoadError(f"run trained {meta['env_id']}, not {ENV_ID}")
    if int(meta.get("obs_dim") or OBS_DIM) != OBS_DIM or int(meta.get("act_dim") or ACT_DIM) != ACT_DIM:
        raise PolicyLoadError(f"policy is {meta.get('obs_dim')} -> {meta.get('act_dim')}, expected {OBS_DIM} -> {ACT_DIM}")
    model = load_torchscript(folder / model_file)
    return Policy(model=model, run_id=run_id, path=folder, model_file=model_file, env_id=env_id or ENV_ID,
                  kind="torchscript", meta=meta)


def load_policy(run_dir: str | Path, run_id: str | None = None, device: str = "cpu") -> Policy:
    """Load the best (else final) policy of a ``KonePickPlace-v0`` run: TorchScript (GPU runs) before SB3 PPO.
    Raises ``PolicyLoadError`` on any problem."""
    folder = run_folder(run_dir)
    env_id = run_env_id(folder)
    if env_id is not None and env_id not in (ENV_ID, PROTOCOL_ENV_ID):
        raise PolicyLoadError(f"run trained {env_id}, not {ENV_ID}")
    run_id = run_id or (folder.parent.name if folder.name == "out" else folder.name)
    for model_file in TORCH_FILES:
        if (folder / model_file).is_file():
            return _load_torchscript_policy(folder, model_file, run_id, env_id)
    try:
        import kone_sim.envs.pick_place  # noqa: F401  (the live controller needs its observe / apply_action)
        from stable_baselines3 import PPO
    except ImportError as e:
        raise PolicyLoadError(f"cannot run a policy here: {e}") from e
    for model_file, stats in zip(SB3_FILES, ("best/vecnormalize.pkl", "vecnormalize.pkl")):
        if not (folder / model_file).is_file():
            continue
        try:
            model = PPO.load(str(folder / model_file), device=device)
            norm = _obs_stats(folder / stats) if (folder / stats).is_file() else \
                _obs_stats(folder / "vecnormalize.pkl") if (folder / "vecnormalize.pkl").is_file() else None
        except PolicyLoadError:
            raise
        except Exception as e:
            raise PolicyLoadError(f"could not load {model_file}: {type(e).__name__}: {e}") from e
        pol = Policy(model=model, run_id=run_id, path=folder, model_file=model_file, env_id=env_id or ENV_ID)
        if norm:
            pol.obs_mean, pol.obs_var, pol.clip_obs, pol.epsilon = norm
            if pol.obs_size is not None and pol.obs_mean.size != pol.obs_size:
                raise PolicyLoadError("normalisation statistics do not match the model")
        return pol
    raise PolicyLoadError(f"no trained model in {folder}")
