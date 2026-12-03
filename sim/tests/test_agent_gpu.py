"""Worker agent and GPU runs (trainer rsl_rl): launch command, one set of GPUs per run, queueing, stop, CPU fallback.
No trainer is started: subprocess.Popen is a fake and the GPUs are a fake list."""

import json
import signal
import sys

import pytest
import yaml
from fastapi.testclient import TestClient

from kone_sim import agent

OK = {"X-Agent-Token": agent.TOKEN}


class FakeProc:
    n = 1000

    def __init__(self, cmd, env=None, **_):
        FakeProc.n += 1
        self.pid, self.cmd, self.env, self.code = FakeProc.n, cmd, env or {}, None

    def poll(self):
        return self.code


@pytest.fixture()
def worker(monkeypatch, tmp_path):
    """An agent with fake GPUs ([0, 1, 2] by default), a fake Popen and an empty work dir."""
    gpus = [0, 1, 2]
    started: list[FakeProc] = []
    signals: list[tuple] = []

    def popen(cmd, **kw):
        started.append(FakeProc(cmd, **kw))
        return started[-1]

    monkeypatch.setattr(agent, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(agent, "procs", {})
    monkeypatch.setattr(agent, "gpu_alloc", {})
    monkeypatch.setattr(agent, "_gpu_ids", lambda: list(gpus))
    monkeypatch.setattr(agent, "_cuda", lambda: bool(gpus))
    monkeypatch.setattr(agent, "_gpus", lambda: [f"GPU {i}" for i in gpus])  # (nvidia-smi names)
    monkeypatch.setattr(agent.subprocess, "Popen", popen)
    monkeypatch.setattr(agent.os, "kill", lambda pid, sig: signals.append(("kill", pid, sig)))
    monkeypatch.setattr(agent.os, "killpg", lambda pid, sig: signals.append(("killpg", pid, sig)))
    (tmp_path / "runs").mkdir()
    client = TestClient(agent.app)  # no `with`: the lifespan scheduler stays off, tests call schedule() themselves
    return client, gpus, started, signals


def _create(client, run_id, gpus=None, **config):
    if gpus is not None:
        config["gpus"] = gpus
    r = client.post("/runs", json={"run_id": run_id, "preset": "pick_place_gpu", "config": config}, headers=OK)
    assert r.status_code == 200, r.text
    return r.json()


def test_gpu_preset_is_taken_as_written(tmp_path):
    cfg = agent.resolve_config({"preset": "pick_place_gpu", "config": {"n_envs": "auto", "total_timesteps": 10_000}},
                               tmp_path)
    assert cfg["trainer"] == "rsl_rl" and cfg["num_envs"] == "auto" and cfg["total_timesteps"] == 10_000
    assert "n_envs" not in cfg and "ppo" not in cfg and "progress_bar" not in cfg  # no SB3 defaults mixed in


def test_one_gpu_per_run_then_queue(worker):
    client, gpus, started, signals = worker
    for run_id in ("r1", "r2", "r3"):
        assert _create(client, run_id, gpus=1)["status"] == "running"
    run4 = _create(client, "r4", gpus=1)
    assert run4["status"] == "queued"  # every GPU is taken
    assert [p.env["CUDA_VISIBLE_DEVICES"] for p in started] == ["0", "1", "2"]
    p = started[0]
    assert p.cmd[:3] == [sys.executable, "-m", "kone_sim.train_gpu"] and "torch.distributed.run" not in p.cmd
    assert p.cmd[p.cmd.index("--run-dir") + 1] == str(agent.RUNS / "r1" / "out")
    assert yaml.safe_load((agent.RUNS / "r1" / "train.yaml").read_text())["gpus"] == 1
    state = client.get("/runs/r2", headers=OK).json()
    assert state["gpus"] == [1] and state["trainer"] == "rsl_rl" and "fallback" not in state
    assert client.get("/machine", headers=OK).json()["free_gpus"] == []

    started[1].code = 0  # r2 finishes: its GPU goes to r4
    agent.schedule()
    assert client.get("/runs/r2", headers=OK).json()["status"] == "done"
    assert client.get("/runs/r4", headers=OK).json()["status"] == "running"
    assert started[-1].env["CUDA_VISIBLE_DEVICES"] == "1"

    client.post("/runs/r1/stop", headers=OK)  # one GPU: the whole process group gets one SIGINT
    assert signals == [("killpg", started[0].pid, signal.SIGINT)]
    started[0].code = 0
    agent.schedule()
    assert client.get("/runs/r1", headers=OK).json()["status"] == "stopped"


def test_multi_gpu_run_uses_torchrun_and_waits_for_enough_gpus(worker):
    client, gpus, started, signals = worker
    _create(client, "small", gpus=1)
    big = _create(client, "big", gpus=3)
    assert big["status"] == "queued"  # needs 3, 2 are free
    after = _create(client, "after", gpus=1)
    assert after["status"] == "queued"  # does not overtake the big run waiting for GPUs
    started[0].code = 0
    agent.schedule()
    p = started[1]
    assert p.cmd[:5] == [sys.executable, "-m", "torch.distributed.run", "--standalone", "--nproc_per_node=3"]
    assert p.cmd[5:7] == ["-m", "kone_sim.train_gpu"] and p.env["CUDA_VISIBLE_DEVICES"] == "0,1,2"
    assert yaml.safe_load((agent.RUNS / "big" / "train.yaml").read_text())["gpus"] == 3
    client.post("/runs/big/stop", headers=OK)  # torchrun: only the launcher, which forwards one signal to every rank
    assert signals == [("kill", p.pid, signal.SIGINT)]


def test_all_takes_the_free_gpus(worker):
    client, gpus, started, _ = worker
    _create(client, "one", gpus=1)
    _create(client, "all", gpus="all")
    assert started[1].env["CUDA_VISIBLE_DEVICES"] == "1,2" and "--nproc_per_node=2" in started[1].cmd
    assert yaml.safe_load((agent.RUNS / "all" / "train.yaml").read_text())["gpus"] == 2


def test_no_cuda_falls_back_to_the_cpu_preset(worker, tmp_path):
    client, gpus, started, _ = worker
    gpus.clear()
    d = agent.RUNS / "cpu"
    (d / "assets").mkdir(parents=True)
    (d / "assets" / "scene.json").write_text("{}")
    run = _create(client, "cpu", gpus="all", total_timesteps=2_000_000_000, env_kwargs={"scene_file": "scene.json"})
    assert run["trainer"] == "sb3" and run["preset"] == "pick_place" and "no CUDA GPU" in run["fallback"]
    assert any("training on the CPU instead" in line for line in run["log_tail"])
    cfg = yaml.safe_load((d / "train.yaml").read_text())
    assert "trainer" not in cfg and cfg["env_id"] == "KonePickPlace-v0" and "ppo" in cfg
    assert cfg["env_kwargs"]["scene_file"] == str((d / "assets" / "scene.json").resolve())
    assert cfg["total_timesteps"] == agent.load_config(agent.CONFIGS / "pick_place.yaml")["total_timesteps"]
    assert isinstance(cfg["n_envs"], int)  # "auto" was sized for this machine's cores
    assert started[0].cmd[:3] == [sys.executable, "-m", "kone_sim.train"]
    assert "CUDA_VISIBLE_DEVICES" not in started[0].env or started[0].env.get("CUDA_VISIBLE_DEVICES") != ""


def test_unsupported_scene_falls_back(worker, monkeypatch):
    client, *_ = worker
    monkeypatch.setattr(agent, "gpu_unsupported", lambda cfg: "the GPU simulation does not support this scene (x)")
    run = _create(client, "menagerie", gpus=1)
    assert run["trainer"] == "sb3" and "does not support this scene" in run["fallback"]


def test_models_and_archive_for_a_gpu_run(worker):
    import io
    import tarfile

    client, *_ = worker
    _create(client, "g", gpus=1)
    out = agent.RUNS / "g" / "out"
    (out / "best").mkdir(parents=True)
    assert client.get("/runs/g", headers=OK).json()["models"] == {"best": False, "final": False}
    for f in ("policy.pt", "policy.json", "best/policy.pt", "model_50.pt", "model_100.pt"):
        (out / f).write_bytes(b"x")
    (out / "config.yaml").write_text(json.dumps({"trainer": "rsl_rl", "num_envs": 16384}))
    run = client.get("/runs/g", headers=OK).json()
    assert run["models"] == {"best": True, "final": True} and run["n_envs"] == 16384
    names = tarfile.open(fileobj=io.BytesIO(client.get("/runs/g/archive", headers=OK).content)).getnames()
    assert "out/policy.pt" in names and "out/best/policy.pt" in names and "out/model_100.pt" not in names
    names = tarfile.open(fileobj=io.BytesIO(
        client.get("/runs/g/archive", params={"checkpoints": True}, headers=OK).content)).getnames()
    assert "out/model_100.pt" in names


def test_gpu_unsupported_reasons(monkeypatch):
    monkeypatch.setattr(agent, "_gpu_ids", lambda: [])
    assert agent.gpu_unsupported({}) == "no CUDA GPU on the worker"
    monkeypatch.setattr(agent, "_gpu_ids", lambda: [0])
    pytest.importorskip("kone_sim.warp_env")
    assert agent.gpu_unsupported({}) is None
