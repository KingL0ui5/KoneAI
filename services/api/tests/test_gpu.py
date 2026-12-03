"""GPU worker and practice runs: the Verda client against a fake API, and a real (tiny) run on the local worker."""

import asyncio
import json
import socket
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from kone_api import config, store
from kone_api.gpu import training, workers
from kone_api.integrations import verda
from kone_api.main import app

TYPES = [
    {"instance_type": "CPU.32V.128G", "price_per_hour": "0.60", "spot_price": "0.20", "cpu": {"number_of_cores": 32},
     "gpu": {"number_of_gpus": 0}, "currency": "eur"},
    {"instance_type": "1V100.6V", "price_per_hour": "0.40", "spot_price": "0.15", "cpu": {"number_of_cores": 6},
     "gpu": {"number_of_gpus": 1}, "currency": "eur"},
    {"instance_type": "1A100.22V", "price_per_hour": "1.30", "spot_price": "0.50", "cpu": {"number_of_cores": 22},
     "gpu": {"number_of_gpus": 1}, "currency": "eur"},
    {"instance_type": "1H100.80S.30V", "price_per_hour": "2.20", "spot_price": "0.90", "cpu": {"description": "30 CPU"},
     "gpu": {"description": "1x H100 SXM5 80GB"}, "currency": "eur"},
]


def test_choose_instance_type_preference_list_then_best_gpu_under_the_cap():
    available = {"FIN-01": {"1V100.6V", "1A100.22V", "CPU.32V.128G"}, "FIN-03": {"1H100.80S.30V"}}
    t, loc = verda.choose_instance_type(TYPES, available, wanted="1H100.80S.30V")
    assert (t["instance_type"], loc) == ("1H100.80S.30V", "FIN-03")
    t, _ = verda.choose_instance_type(TYPES, available, wanted="1V100.6V, 1H100.80S.30V")
    assert t["instance_type"] == "1V100.6V"  # first available in the preference list
    t, _ = verda.choose_instance_type(TYPES, {"FIN-01": {"1A100.22V"}}, wanted="1H100.80S.30V,1A100.22V")
    assert t["instance_type"] == "1A100.22V"
    # the H100 is gone: the best GPU type no dearer than its 2.20/h with enough cores (the V100 has 6, the CPU box no GPU)
    t, loc = verda.choose_instance_type(TYPES, {"FIN-01": {"1V100.6V", "1A100.22V", "CPU.32V.128G"}}, wanted="1H100.80S.30V")
    assert (t["instance_type"], loc) == ("1A100.22V", "FIN-01")
    with pytest.raises(verda.VerdaError, match="available on Verda right now"):
        verda.choose_instance_type(TYPES, {"FIN-01": {"CPU.32V.128G"}}, wanted="1A100.22V")


def test_choose_image_falls_back_to_plain_ubuntu_cuda():
    images = [{"image_type": n} for n in ("26.04.cuda13.4.docker", "26.04.cuda13.4", "24.04.cuda13.2", "24.04.cuda13.4",
                                          "24.04.cuda13.4.cc", "24.04.base", "26.04.cuda13.4.docker.jupyterlab")]
    assert verda.choose_image(images, "24.04.cuda13.2") == "24.04.cuda13.2"
    assert verda.choose_image(images, "ubuntu-24.04-cuda-12.8-open-docker") == "24.04.cuda13.4"
    with pytest.raises(verda.VerdaError):
        verda.choose_image([{"image_type": "24.04.base"}])


def test_verda_client_auth_ssh_key_create_and_delete():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body, request.headers.get("authorization")))
        if request.url.path == "/v1/oauth2/token":
            assert body == {"grant_type": "client_credentials", "client_id": "cid", "client_secret": "sec"}
            return httpx.Response(200, json={"access_token": "tok", "refresh_token": "r", "expires_in": 3600})
        if request.url.path == "/v1/sshkeys" and request.method == "GET":
            return httpx.Response(200, json=[{"id": "key-1", "name": "laptop", "key": "ssh-ed25519 AAAAexisting me@laptop"}])
        if request.url.path == "/v1/sshkeys" and request.method == "POST":
            return httpx.Response(201, text="key-2")
        if request.url.path == "/v1/instances" and request.method == "POST":
            return httpx.Response(202, text="inst-1")
        if request.url.path == "/v1/instances" and request.method == "PUT":
            return httpx.Response(202)
        return httpx.Response(404, json={"code": "not_found", "message": "nope"})

    api = verda.Verda("cid", "sec", base_url="https://api.test/v1", transport=httpx.MockTransport(handler))

    async def go():
        assert await api.ensure_ssh_key("ssh-ed25519 AAAAexisting other-comment\n") == "key-1"  # matched, not re-uploaded
        assert await api.ensure_ssh_key("ssh-ed25519 AAAAnew verda") == "key-2"
        iid = await api.create_instance(instance_type="1A100.22V", image="ubuntu-24.04-cuda-12.8-open-docker",
                                        hostname="kone-worker-x", ssh_key_ids=["key-1"], location="FIN-01", os_volume_gb=100)
        assert iid == "inst-1"
        await api.delete_instance("inst-1", ["vol-1"])
        with pytest.raises(verda.VerdaError, match="404"):
            await api.instance("missing")

    asyncio.run(go())
    assert [c[0:2] for c in calls].count(("POST", "/v1/oauth2/token")) == 1  # token reused
    assert all(c[3] == "Bearer tok" for c in calls if c[1] != "/v1/oauth2/token")
    create = next(c[2] for c in calls if c[0:2] == ("POST", "/v1/instances"))
    assert create["instance_type"] == "1A100.22V" and create["location_code"] == "FIN-01" and create["is_spot"] is False
    assert create["os_volume"] == {"name": "kone-worker-x-os", "size": 100}
    delete = next(c[2] for c in calls if c[0] == "PUT")
    assert delete == {"id": ["inst-1"], "action": "delete", "volume_ids": ["vol-1"], "delete_permanently": True}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def local_worker(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "STORE_FILE", tmp_path / "store.json")
    monkeypatch.setattr(config, "GPU_PROVIDER", "local")
    monkeypatch.setattr(config, "GPU_AGENT_PORT", _free_port())
    monkeypatch.setattr(workers, "LOCAL_WORK", tmp_path / "gpu_local")
    monkeypatch.setattr(training, "RUNS_DIR", tmp_path / "runs")
    saved = dict(workers.workers)
    workers.workers.clear()
    yield tmp_path
    asyncio.run(workers.release("test over"))
    workers.workers.clear()
    workers.workers.update(saved)


def test_practice_run_on_the_local_worker(local_worker):
    with TestClient(app) as client:
        async def start():
            return training.start(preset="arm", config_overrides={
                "total_timesteps": 2048, "n_envs": 2, "vec_env": "dummy", "eval": {"freq": 1024, "episodes": 1},
                "checkpoint_freq": 0, "ppo": {"n_steps": 256, "batch_size": 128, "n_epochs": 1}})

        run_id = client.portal.call(start)["run_id"]
        try:
            deadline = time.time() + 180
            while True:
                run = client.get(f"/api/training/{run_id}").json()
                if run["status"] in ("done", "failed") and (run["local_dir"] or run["status"] == "failed"):
                    break
                assert time.time() < deadline, run
                time.sleep(1)
            assert run["status"] == "done", run
            assert run["progress"]["finished"] and run["progress"]["timesteps"] >= 2048
            assert (local_worker / "runs" / run_id / "out" / "final_model.zip").is_file()

            assert client.get("/api/training/status").json()["worker"]["status"] == "ready"
            assert run_id in [r["run_id"] for r in client.get("/api/training").json()]

            tags = client.get(f"/api/training/{run_id}/tb/data/plugin/scalars/tags")  # TensorBoard, through two proxies
            assert tags.status_code == 200 and "rollout/ep_rew_mean" in json.dumps(tags.json())
            page = client.get(f"/api/training/{run_id}/tb/")
            assert page.status_code == 200 and "tb-relative-root" in page.text

            # Ten frames: rendering must stay on one thread (a GL context hopping threads kills the agent).
            with client.stream("GET", f"/api/training/{run_id}/play.mjpg") as r:
                assert r.headers["content-type"].startswith("multipart/x-mixed-replace")
                data = b""
                for chunk in r.iter_bytes():
                    data += chunk
                    if data.count(b"\xff\xd9") >= 10:  # ten complete JPEGs
                        break
            assert data.startswith(b"--frame") and data.count(b"--frame") >= 10
            assert client.get("/api/training/status").json()["worker"]["status"] == "ready"
            assert asyncio.run(workers._healthy(f"http://127.0.0.1:{config.GPU_AGENT_PORT}", workers.record()["token"]))

            score = client.get(f"/api/training/{run_id}/evaluate", params={"episodes": 1}).json()
            assert score["episodes"] == 1 and score["env_id"] == "KoneArmReach-v0"

            decided = client.post(f"/api/training/{run_id}/decision", json={"accept": True, "note": "looks fine"}).json()
            assert decided["decision"]["accept"] is True

            # Training curves as JSON, polled with `since`
            curves = client.get(f"/api/training/{run_id}/scalars").json()
            assert curves["run_id"] == run_id and isinstance(curves["updated_at"], float)
            reward = curves["series"]["rollout/ep_rew_mean"]
            assert reward and all(isinstance(s, int) and isinstance(v, float) for s, v in reward)
            assert [s for s, _ in reward] == sorted(s for s, _ in reward)
            last = reward[-1][0]
            newer = client.get(f"/api/training/{run_id}/scalars", params={"since": last}).json()["series"]
            assert newer.get("rollout/ep_rew_mean", []) == []
            older = client.get(f"/api/training/{run_id}/scalars", params={"since": reward[0][0]}).json()["series"]
            assert len(older["rollout/ep_rew_mean"]) == len(reward) - 1

            # Worker off: the copy at home answers
            async def release():
                await workers.release("test")

            client.portal.call(release)
            home = client.get(f"/api/training/{run_id}/scalars").json()["series"]
            assert home["rollout/ep_rew_mean"] == reward
        finally:
            training.trainings.pop(run_id, None)


def test_training_request_limits(local_worker):
    with TestClient(app) as client:
        assert client.post("/api/training", json={"preset": "nope"}).status_code == 400
        assert client.post("/api/training", json={"preset": "arm", "total_timesteps": 10}).status_code == 400
        assert client.get("/api/training/run_missing").status_code == 404
        assert client.get("/api/training/run_missing/tb/").status_code == 404


def test_worker_route_repairs_a_slow_ready_worker_once(monkeypatch):
    from fastapi import HTTPException

    from kone_api.routes import training as routes

    calls = {"connect": 0, "ensure": 0}
    state = {"rec": {"status": "ready"}}

    async def connect(touch_idle=True):
        calls["connect"] += 1
        if calls["connect"] == 1 or state.get("always_fail"):
            raise workers.WorkerUnavailable("slow")
        return "http://x", {}

    async def ensure():
        calls["ensure"] += 1

    monkeypatch.setattr(workers, "connect", connect)
    monkeypatch.setattr(workers, "ensure", ensure)
    monkeypatch.setattr(workers, "record", lambda: state["rec"])
    assert asyncio.run(routes._worker()) == ("http://x", {})
    assert calls == {"connect": 2, "ensure": 1}

    state["always_fail"] = True
    with pytest.raises(HTTPException) as e:
        asyncio.run(routes._worker())
    assert e.value.status_code == 503 and "busy" in e.value.detail

    state["rec"] = {"status": "deleted"}
    calls.update(connect=0, ensure=0)
    with pytest.raises(HTTPException) as e:
        asyncio.run(routes._worker())
    assert "off" in e.value.detail and calls["ensure"] == 0


def test_practice_run_sends_the_customers_scene_with_its_layout(monkeypatch, tmp_path):
    """Default practice run: pick_place preset, the stored scene (saved layout included) uploaded as scene.json."""
    import io
    import tarfile

    from kone_api.llm.generate import finish_brief, rule_brief
    from kone_sim.scene import brief_to_scene

    monkeypatch.setattr(store, "STORE_FILE", tmp_path / "store.json")
    monkeypatch.setattr(training, "ASSETS_DIR", tmp_path / "run_assets")
    monkeypatch.setattr(training, "PRESETS", sorted({*training.PRESETS, "pick_place"}))  # until the preset lands
    calls = []

    async def ensure():
        return {"status": "ready"}

    async def call(method, path, **kw):
        calls.append((method, path, kw))
        if path == "/runs":
            return httpx.Response(200, json={"run_id": kw["json"]["run_id"], "status": "queued"})
        return httpx.Response(200, json={"files": ["scene.json"]})

    monkeypatch.setattr(workers, "ensure", ensure)
    monkeypatch.setattr(workers, "call", call)
    brief = finish_brief(rule_brief("We pack phone cases (15x8x2 cm) and small boxes (12x10x6 cm) into cartons."), "rule_parser")
    scene = brief_to_scene(brief, scene_id="scene_trainpy")
    store.scenes[scene["scene_id"]] = scene
    run_id = None
    try:
        with TestClient(app) as client:
            moved = client.post(f"/api/scene/{scene['scene_id']}/layout",
                                json={"poses": {"carton_0": {"pos": [0.25, -0.2, 0.75], "quat": [1, 0, 0, 0]}}}).json()["scene"]
            r = client.post("/api/training", json={"scene_id": scene["scene_id"], "total_timesteps": 5000})
            assert r.status_code == 200, r.text
            run = r.json()
            run_id = run["run_id"]
            assert run["preset"] == "pick_place_gpu" and run["scene_revision"] == moved["revision"] and "assets_dir" not in run
            deadline = time.time() + 10
            while training.trainings[run_id]["status"] == "starting":
                assert time.time() < deadline
                time.sleep(0.05)
            assert training.trainings[run_id]["status"] == "queued"

            assert client.post("/api/training", json={"scene_id": "scene_nope"}).status_code == 404
            assert client.post("/api/training", json={}).status_code == 400
            with pytest.raises(training.TrainingError, match="scene"):
                training.start(preset="pick_place")

        (m1, p1, kw1), (m2, p2, kw2) = calls
        assert (m1, p1) == ("POST", f"/runs/{run_id}/assets") and kw1["headers"]["Content-Type"] == "application/gzip"
        with tarfile.open(fileobj=io.BytesIO(kw1["content"]), mode="r:gz") as tar:
            assert tar.getnames() == ["scene.json"]
            sent = json.loads(tar.extractfile("scene.json").read())
        assert sent == moved  # the saved layout, not the scene as first built
        assert next(o for o in sent["objects"] if o["instance_id"] == "carton_0")["pose"]["pos"] == [0.25, -0.2, 0.75]
        assert (m2, p2) == ("POST", "/runs")
        assert kw2["json"]["preset"] == "pick_place_gpu"
        assert kw2["json"]["config"]["env_kwargs"] == {"scene_file": "scene.json"}
        assert kw2["json"]["config"]["total_timesteps"] == 5000 and "n_envs" not in kw2["json"]["config"]  # GPU runs size num_envs themselves
    finally:
        store.scenes.pop(scene["scene_id"], None)
        if run_id:
            training.trainings.pop(run_id, None)


def test_arm_preset_still_needs_no_scene(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "STORE_FILE", tmp_path / "store.json")
    monkeypatch.setattr(training, "_spawn_submit", lambda run_id: None)
    rec = training.start(preset="arm", config_overrides={"total_timesteps": 2048})
    try:
        assert rec["assets_dir"] is None and "env_kwargs" not in rec["config"]
    finally:
        training.trainings.pop(rec["run_id"], None)


PICK_PLACE_READY = (config.ROOT / "sim" / "kone_sim" / "envs" / "pick_place.py").is_file() and \
    (config.ROOT / "sim" / "configs" / "pick_place.yaml").is_file()


@pytest.mark.skipif(not PICK_PLACE_READY, reason="KonePickPlace-v0 / the pick_place preset are not in the repo yet")
def test_pick_place_practice_run_in_the_customers_scene(local_worker):
    """A real (tiny) pick-and-place run in a customer scene on the local worker: train, watch, score."""
    from kone_api.llm.generate import finish_brief, rule_brief
    from kone_sim.scene import brief_to_scene

    brief = finish_brief(rule_brief("We pack phone cases (15x8x2 cm) and small boxes (12x10x6 cm) into cartons."), "rule_parser")
    scene = brief_to_scene(brief, scene_id="scene_pickpy")
    with TestClient(app) as client:
        async def start():
            return training.start(preset="pick_place", scene_id=scene["scene_id"], scene=scene, config_overrides={
                "total_timesteps": 2048, "n_envs": 2, "vec_env": "dummy", "eval": {"freq": 1024, "episodes": 1},
                "checkpoint_freq": 0, "ppo": {"n_steps": 256, "batch_size": 128, "n_epochs": 1}})

        run_id = client.portal.call(start)["run_id"]
        try:
            deadline = time.time() + 300
            while True:
                run = client.get(f"/api/training/{run_id}").json()
                if run["status"] in ("done", "failed") and (run["local_dir"] or run["status"] == "failed"):
                    break
                assert time.time() < deadline, run
                time.sleep(1)
            assert run["status"] == "done", run
            assert run["env_id"] == "KonePickPlace-v0"
            home = local_worker / "runs" / run_id
            assert json.loads((home / "assets" / "scene.json").read_text()) == scene  # the copy carries its scene

            with client.stream("GET", f"/api/training/{run_id}/play.mjpg") as r:
                data = b""
                for chunk in r.iter_bytes():
                    data += chunk
                    if data.count(b"\xff\xd9") >= 3:
                        break
            assert data.startswith(b"--frame") and data.count(b"--frame") >= 3

            score = client.get(f"/api/training/{run_id}/evaluate", params={"episodes": 1}).json()
            assert score["env_id"] == "KonePickPlace-v0" and score["episodes"] == 1
            assert score["successes"] in (0, 1) and score["success_rate"] in (0.0, 1.0)  # the env reports is_success
        finally:
            training.trainings.pop(run_id, None)
