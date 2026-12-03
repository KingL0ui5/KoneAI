"""GPU practice runs (trainer rsl_rl): their TorchScript policy.pt drives the live station and is evaluated and
streamed on the CPU pick-and-place env. The run dirs are fakes with a tiny scripted module (no training here)."""

import json

import numpy as np
import pytest
import torch

from kone_sim.policy import OBS_VERSION, PolicyLoadError, load_policy
from kone_sim.scene import brief_to_scene
from kone_sim.server import _load
from kone_sim.station import LEARNED, StationSim

BRIEF = {
    "schema": "warehouse_brief/v1", "floor_area_m2": 2000, "aisles": 8, "shelf_rows_per_aisle": 2,
    "items": [
        {"item_id": "phone_case", "shape": "box", "size_m": [0.15, 0.08, 0.02], "mass_kg": 0.05, "mass_estimated": True},
        {"item_id": "small_box", "shape": "box", "size_m": [0.12, 0.10, 0.06], "mass_kg": 0.15, "mass_estimated": True},
    ],
    "task": {"template_id": "pick_place_v1", "from": "tote", "to": "shipping_carton"},
}


class Tiny(torch.nn.Module):
    """What train_gpu exports: raw obs [B, 34] -> clipped action [B, 4], normalisation baked in."""

    def __init__(self, bias: float = 0.0):
        super().__init__()
        torch.manual_seed(0)
        self.net = torch.nn.Sequential(torch.nn.Linear(34, 16), torch.nn.ELU(), torch.nn.Linear(16, 4))
        self.register_buffer("mean", torch.zeros(34))
        self.register_buffer("std", torch.ones(34))
        self.bias = bias

    def forward(self, obs: torch.Tensor) -> torch.Tensor:
        return torch.clamp(self.net((obs - self.mean) / self.std) + self.bias, -1.0, 1.0)


def make_gpu_run(out, *, best=True, final=True, obs_version=OBS_VERSION, scene_file=None, max_steps=None):
    out.mkdir(parents=True, exist_ok=True)
    meta = {"obs_version": obs_version, "obs_dim": 34, "act_dim": 4, "trainer": "rsl_rl", "env_id": "KonePickPlace-v0",
            "iteration": 3, "success_rate": 0.5}
    if final:
        torch.jit.script(Tiny()).save(str(out / "policy.pt"))
        (out / "policy.json").write_text(json.dumps(meta))
    if best:
        (out / "best").mkdir(exist_ok=True)
        torch.jit.script(Tiny(bias=0.1)).save(str(out / "best" / "policy.pt"))
        (out / "best" / "policy.json").write_text(json.dumps(meta))
    env_kwargs = {**({"scene_file": str(scene_file)} if scene_file else {}),
                  **({"max_steps": max_steps} if max_steps else {}), "bank_size": 64}  # bank_size: GPU env only
    (out / "config.yaml").write_text(json.dumps({"trainer": "rsl_rl", "env_id": "KonePickPlace-v0",
                                                 "env_kwargs": env_kwargs, "num_envs": 4096}))
    return out


@pytest.fixture(scope="module")
def scene():
    return brief_to_scene(BRIEF, scene_id="scene_ts_test")


def test_load_prefers_best_and_drives_the_live_station(scene, tmp_path):
    out = make_gpu_run(tmp_path / "run_gpu" / "out")
    policy = load_policy(tmp_path / "run_gpu")
    assert policy.kind == "torchscript" and policy.model_file == "best/policy.pt" and policy.run_id == "run_gpu"
    assert policy.obs_size == 34 and policy.meta["trainer"] == "rsl_rl"
    a = policy.act(np.zeros(34, np.float32))
    assert a.shape == (4,) and a.dtype == np.float32 and np.all(np.abs(a) <= 1)
    with pytest.raises(ValueError):
        policy.act(np.zeros(30))

    sim = StationSim(scene, policy=policy)
    for _ in range(100):
        sim.step()
    assert sim.policy is not None, sim.policy_note  # no fallback: the real observe/apply_action worked
    assert sim.manifest(meshes=False)["controller"] == LEARNED

    loaded, note = _load({"run_id": "run_gpu", "path": str(out)})  # what the sim server does for a live session
    assert note is None and loaded.kind == "torchscript" and loaded.run_id == "run_gpu"

    (out / "best" / "policy.pt").unlink()  # only the final export
    assert load_policy(out).model_file == "policy.pt"


def test_wrong_observation_version_or_broken_file_is_refused(tmp_path):
    make_gpu_run(tmp_path / "a", obs_version="pick_place_obs/v0")
    with pytest.raises(PolicyLoadError, match="pick_place_obs/v0"):
        load_policy(tmp_path / "a")
    out = make_gpu_run(tmp_path / "b", best=False)
    (out / "policy.pt").write_bytes(b"not torchscript")
    with pytest.raises(PolicyLoadError, match="policy.pt"):
        load_policy(out)
    _, note = _load({"run_id": "b", "path": str(out)})
    assert "could not be loaded" in note

    class Wide(torch.nn.Module):
        def forward(self, obs: torch.Tensor) -> torch.Tensor:
            return obs[:, :6]

    out = make_gpu_run(tmp_path / "c", best=False)
    torch.jit.script(Wide()).save(str(out / "policy.pt"))
    with pytest.raises(PolicyLoadError, match="expected"):
        load_policy(out)


def test_gpu_run_evaluates_and_streams_on_the_cpu_env(scene, tmp_path):
    from kone_sim import play
    from kone_sim.evaluate import OneEnv, TorchModel, is_torchscript_run, load_run

    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "scene.json").write_text(json.dumps(scene))
    # the copy home still names the worker's path: evaluate finds the run's own assets/scene.json
    out = make_gpu_run(tmp_path / "out", scene_file="/home/ubuntu/kone_work/runs/r/assets/scene.json", max_steps=20)
    assert is_torchscript_run(out)
    assert play.pick_model(out) == "final" and play.pick_model(out, "best") == "best"
    cfg, env, model = load_run(out, "best", None)
    assert isinstance(env, OneEnv) and isinstance(model, TorchModel)
    assert env.envs[0].unwrapped.scene["scene_id"] == scene["scene_id"]
    env.close()

    res = play.evaluate(out, "auto", episodes=2)
    assert res["env_id"] == "KonePickPlace-v0" and res["model"] == "final" and res["episodes"] == 2
    assert res["successes"] is not None and 0 <= res["successes"] <= 2  # "X of 5 placed" needs this count
    assert res["mean_length"] <= 20

    frames = play.mjpeg_frames(out, "auto", fps=50, max_seconds=5, width=64, height=48)
    try:
        part = next(frames)
    except Exception as e:  # noqa: BLE001  (no offscreen GL on this machine)
        pytest.skip(f"no offscreen rendering here: {e}")
    finally:
        frames.close()
    assert part.startswith(b"--frame\r\nContent-Type: image/jpeg") and b"\xff\xd8" in part
