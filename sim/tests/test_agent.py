"""GPU worker agent: config resolution and access checks (the full run is covered by services/api/tests/test_gpu.py)."""

from fastapi.testclient import TestClient

from kone_sim import agent


def test_resolve_config_preset_overrides_and_assets(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "robot.xml").write_text("<mujoco/>")
    cfg = agent.resolve_config({"preset": "arm", "config": {"n_envs": "auto", "ppo": {"n_steps": 64},
                                                            "env_kwargs": {"xml_file": "robot.xml"}}}, tmp_path)
    assert cfg["env_id"] == "KoneArmReach-v0"
    assert cfg["n_envs"] == "auto"  # sized when the run starts, from the cores free at that moment
    assert cfg["ppo"]["n_steps"] == 64 and cfg["ppo"]["gamma"] == 0.98  # nested override keeps the preset's other keys
    assert cfg["env_kwargs"]["xml_file"] == str((tmp_path / "assets" / "robot.xml").resolve())
    assert cfg["progress_bar"] is False


def test_agent_requires_token_and_safe_run_ids(monkeypatch, tmp_path):
    monkeypatch.setattr(agent, "RUNS", tmp_path / "runs")
    client = TestClient(agent.app)
    assert client.get("/health").status_code == 200
    assert client.get("/machine").status_code == 401
    assert client.get("/machine", headers={"X-Agent-Token": "wrong"}).status_code == 401
    ok = {"X-Agent-Token": agent.TOKEN}
    assert client.get("/machine", headers=ok).status_code == 200
    assert client.get("/runs/..%2Fetc", headers=ok).status_code in (400, 404)
    assert client.post("/runs", json={"run_id": "../x"}, headers=ok).status_code == 400
    assert client.post("/runs", json={"run_id": "r1", "preset": "../../etc"}, headers=ok).status_code == 400
    assert client.get("/runs/nope", headers=ok).status_code == 404


def test_size_for_machine_scales_ppo_to_many_envs():
    preset = agent.load_config(agent.CONFIGS / "arm.yaml")  # 8 envs x 512 steps, minibatch 256 -> 16 minibatches
    big = agent.size_for_machine(preset, 236, cuda=True)
    assert big["n_envs"] == 236 and big["vec_env"] == "subproc" and big["device"] == "cuda"
    assert big["ppo"]["n_steps"] == 18  # ceil(4,096 / 236): rollout 4,248 ~ the preset's, same number of updates
    assert big["ppo"]["batch_size"] == 236 * 18 // 16  # the preset's 16 minibatches
    assert big["eval"] == {"freq": 25_000, "episodes": 5}  # the preset already evaluates less often than 5 rollouts
    assert big["checkpoint_freq"] == max(100_000, 20 * 236 * 18)
    huge = agent.size_for_machine(preset, 2000, cuda=True)
    assert huge["ppo"]["n_steps"] == 16 and huge["eval"]["freq"] == 5 * 2000 * 16
    small = agent.size_for_machine(preset, 8, cuda=False)
    assert small["ppo"]["n_steps"] == 512 and small["ppo"]["batch_size"] == 256 and small["device"] == "cpu"


def test_read_scalars_merges_filters_and_downsamples(tmp_path):
    import math

    from torch.utils.tensorboard import SummaryWriter

    from kone_sim import scalars

    tb = tmp_path / "tb"
    assert scalars.read_scalars(tb) == {}  # no logs yet
    with SummaryWriter(str(tb / "PPO_1")) as w:
        for step in range(0, 1200):
            w.add_scalar("rollout/ep_rew_mean", float(step), step)
        w.add_scalar("eval/mean_reward", math.nan, 5)
        w.add_scalar("eval/mean_reward", -3.0, 10)
    scalars._cache.clear()
    series = scalars.read_scalars(tb)
    reward = series["rollout/ep_rew_mean"]
    assert len(reward) == scalars.MAX_POINTS and reward[0] == [0, 0.0] and reward[-1] == [1199, 1199.0]
    assert series["eval/mean_reward"] == [[10, -3.0]]  # NaN dropped
    assert scalars.read_scalars(tb, since=1195)["rollout/ep_rew_mean"] == [[s, float(s)] for s in range(1196, 1200)]


def test_agent_scalars_endpoint_before_any_logs(monkeypatch, tmp_path):
    monkeypatch.setattr(agent, "RUNS", tmp_path / "runs")
    d = tmp_path / "runs" / "r1"
    d.mkdir(parents=True)
    (d / "state.json").write_text('{"status": "queued"}')
    client = TestClient(agent.app)
    r = client.get("/runs/r1/scalars", headers={"X-Agent-Token": agent.TOKEN})
    assert r.status_code == 200 and r.json()["series"] == {} and r.json()["run_id"] == "r1"
    assert client.get("/runs/r1/scalars").status_code == 401


def test_resolve_config_points_scene_file_into_the_runs_assets(tmp_path):
    import pytest
    from fastapi import HTTPException

    req = {"preset": "arm", "config": {"env_kwargs": {"scene_file": "scene.json"}}}
    with pytest.raises(HTTPException) as e:  # not uploaded yet: refused, not silently trained without a scene
        agent.resolve_config(req, tmp_path)
    assert e.value.status_code == 400
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "scene.json").write_text("{}")
    cfg = agent.resolve_config(req, tmp_path)
    assert cfg["env_kwargs"]["scene_file"] == str((tmp_path / "assets" / "scene.json").resolve())
    with pytest.raises(HTTPException):  # no escaping the assets directory
        agent.resolve_config({"preset": "arm", "config": {"env_kwargs": {"scene_file": "../state.json"}}}, tmp_path)


def test_copied_run_replays_from_its_own_assets(tmp_path):
    from kone_sim.evaluate import _local_assets

    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "scene.json").write_text("{}")
    worker_path = "/home/ubuntu/kone_work/runs/run_x/assets/scene.json"
    kwargs = _local_assets(tmp_path / "out", {"scene_file": worker_path, "frame_skip": 4})
    assert kwargs == {"scene_file": str((tmp_path / "assets" / "scene.json").resolve()), "frame_skip": 4}
    here = str((tmp_path / "assets" / "scene.json").resolve())
    assert _local_assets(tmp_path / "out", {"scene_file": here}) == {"scene_file": here}


def test_play_evaluate_counts_successes(monkeypatch, tmp_path):
    """Score on N attempts: successes come from info["is_success"] at the end of each episode (pick_place)."""
    import numpy as np

    from kone_sim import play

    class Model:
        def predict(self, obs, deterministic=True):
            return np.zeros((1, 1)), None

    class Env:
        def __init__(self):
            self.n = 0

        def seed(self, s):
            pass

        def reset(self):
            return np.zeros((1, 1))

        def step(self, action):
            self.n += 1
            done = self.n % 3 == 0
            info = {"is_success": self.n in (3, 9)} if done else {}
            return np.zeros((1, 1)), np.array([1.0]), np.array([done]), [info]

        def close(self):
            pass

    (tmp_path / "final_model.zip").write_text("")
    monkeypatch.setattr(play, "load_run", lambda d, which, mode: ({"env_id": "KonePickPlace-v0"}, Env(), Model()))
    out = play.evaluate(tmp_path, "auto", episodes=5)
    assert out["env_id"] == "KonePickPlace-v0" and out["successes"] == 2 and out["success_rate"] == 0.4
    assert out["mean_length"] == 3.0
