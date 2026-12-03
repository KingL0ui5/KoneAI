"""YAML training config loading with ``--set key.sub=value`` overrides."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import torch.nn as nn
import yaml

DEFAULTS: dict[str, Any] = {
    "env_id": "KoneHopper-v0",
    "env_kwargs": {},
    "seed": 0,
    "n_envs": 8,
    "vec_env": "subproc",  # "subproc" (parallel processes) or "dummy" (single process)
    "total_timesteps": 1_000_000,
    "device": "cpu",  # MLP policies are usually fastest on CPU; set "cuda" for large networks
    "normalize": {"obs": True, "reward": True, "clip_obs": 10.0},
    "eval": {"freq": 50_000, "episodes": 5},
    "checkpoint_freq": 250_000,
    "ppo": {
        "learning_rate": 3e-4,
        "n_steps": 1024,
        "batch_size": 256,
        "n_epochs": 10,
        "gamma": 0.99,
        "gae_lambda": 0.95,
        "clip_range": 0.2,
        "ent_coef": 0.0,
        "vf_coef": 0.5,
        "max_grad_norm": 0.5,
        "policy_kwargs": {"net_arch": {"pi": [256, 256], "vf": [256, 256]}, "activation_fn": "tanh"},
    },
}

ACTIVATIONS = {"tanh": nn.Tanh, "relu": nn.ReLU, "elu": nn.ELU, "gelu": nn.GELU, "silu": nn.SiLU}


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _coerce_numbers(value: Any) -> Any:
    """PyYAML follows YAML 1.1, which reads ``1e-4`` / ``1e6`` as strings; turn those into numbers."""
    if isinstance(value, dict):
        return {k: _coerce_numbers(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_coerce_numbers(v) for v in value]
    if isinstance(value, str):
        try:
            number = float(value)
        except ValueError:
            return value
        return int(number) if number.is_integer() and "." not in value and "e-" not in value.lower() else number
    return value


def apply_override(cfg: dict, assignment: str) -> None:
    """Apply ``a.b.c=value``; the value is parsed as YAML (so 1e-4, true, [64, 64] work)."""
    key, sep, raw = assignment.partition("=")
    if not sep:
        raise ValueError(f"Override must look like key=value, got {assignment!r}")
    *parents, leaf = key.strip().split(".")
    node = cfg
    for part in parents:
        node = node.setdefault(part, {})
    node[leaf] = _coerce_numbers(yaml.safe_load(raw))


def load_config(path: str | Path | None, overrides: list[str] | None = None) -> dict[str, Any]:
    user = {}
    if path is not None:
        with open(path) as f:
            user = _coerce_numbers(yaml.safe_load(f) or {})
    cfg = _deep_merge(DEFAULTS, user)
    for assignment in overrides or []:
        apply_override(cfg, assignment)
    return cfg


def ppo_kwargs(cfg: dict[str, Any]) -> dict[str, Any]:
    """PPO constructor kwargs with YAML-friendly values converted to Python objects."""
    kwargs = copy.deepcopy(cfg["ppo"])
    for key in ("learning_rate", "gamma", "gae_lambda", "clip_range", "ent_coef", "vf_coef", "max_grad_norm"):
        if key in kwargs:
            kwargs[key] = float(kwargs[key])
    policy_kwargs = kwargs.get("policy_kwargs") or {}
    act = policy_kwargs.get("activation_fn")
    if isinstance(act, str):
        policy_kwargs["activation_fn"] = ACTIVATIONS[act.lower()]
    kwargs["policy_kwargs"] = policy_kwargs
    return kwargs
