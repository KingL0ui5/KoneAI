"""Which practice run drives a live session: the latest accepted pick-and-place run of the scene, if its files are here."""

import pytest

from kone_api import sim_client, store


def _run(tmp_path, run_id, scene_id, env_id="KonePickPlace-v0", accept=True, at="2026-12-01T10:00:00Z", files=True):
    d = tmp_path / run_id
    if files:
        (d / "out").mkdir(parents=True)
        (d / "out" / "final_model.zip").write_bytes(b"")
        (d / "out" / "config.yaml").write_text(f"env_id: {env_id}\nseed: 0\n")
    return {"run_id": run_id, "scene_id": scene_id, "created_at": at, "local_dir": str(d),
            "decision": {"accept": accept, "note": "", "at": at}}


@pytest.fixture()
def trainings(monkeypatch):
    runs: dict[str, dict] = {}
    monkeypatch.setitem(store.store, "trainings", runs)
    return runs


def test_no_accepted_run_means_scripted(trainings, tmp_path):
    assert sim_client.accepted_policy("s1") is None
    trainings["a"] = _run(tmp_path, "a", "s1", accept=False)
    trainings["b"] = _run(tmp_path, "b", "s2")  # another scene
    trainings["c"] = _run(tmp_path, "c", "s1", env_id="KoneArmReach-v0")  # the reach template cannot pack
    trainings["d"] = _run(tmp_path, "d", "s1", files=False)  # not copied home
    assert sim_client.accepted_policy("s1") is None


def test_latest_accepted_run_wins(trainings, tmp_path):
    trainings["old"] = _run(tmp_path, "old", "s1", at="2026-12-01T10:00:00Z")
    trainings["new"] = _run(tmp_path, "new", "s1", at="2026-12-02T10:00:00Z")
    trainings["newer_rejected"] = _run(tmp_path, "newer_rejected", "s1", accept=False, at="2026-12-03T10:00:00Z")
    pol = sim_client.accepted_policy("s1")
    assert pol == {"run_id": "new", "path": str((tmp_path / "new" / "out").resolve())}
    trainings["new"]["env_id"] = "KoneArmReach-v0"  # the record's env id (from the worker) counts first
    assert sim_client.accepted_policy("s1")["run_id"] == "old"


@pytest.mark.anyio
async def test_session_request_carries_the_policy(monkeypatch):
    sent = {}

    class FakeClient:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def post(self, url, json, headers):
            sent.update(json)

            class R:
                def raise_for_status(self):
                    pass

                def json(self):
                    return {"controller": "learned_policy_v1", "policy_run_id": "run_x", "policy_note": None}
            return R()

    monkeypatch.setattr(sim_client.httpx, "AsyncClient", FakeClient)
    scene = {"scene_id": "s1", "revision": 1}
    s = await sim_client.create_session("sess_1", scene, "live", {"run_id": "run_x", "path": "/runs/run_x/out"})
    assert sent["policy"] == {"run_id": "run_x", "path": "/runs/run_x/out"}
    assert s["policy"] == "learned_policy_v1" and s["policy_run_id"] == "run_x"
    sent.clear()
    await sim_client.create_session("sess_2", scene, "edit", {"run_id": "run_x", "path": "/x"})
    assert "policy" not in sent  # an edit session never runs a policy
