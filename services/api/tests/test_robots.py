"""Choosing the robot arm: the list the sim supports and the swap on a stored scene."""

import pytest
from fastapi.testclient import TestClient

import kone_sim.scene
from kone_api import store
from kone_api.llm.generate import finish_brief, rule_brief
from kone_api.main import app

DEFAULT, PANDA = "robotstudio_so101", "franka_emika_panda"


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "STORE_FILE", tmp_path / "store.json")
    return TestClient(app)


@pytest.fixture()
def scene(client):
    brief = finish_brief(rule_brief("We pack phone cases (15×8×2 cm) into shipping cartons."), "rule_parser")
    scene = kone_sim.scene.brief_to_scene(brief, scene_id="scene_robots")
    store.scenes[scene["scene_id"]] = scene
    yield scene
    store.scenes.pop(scene["scene_id"], None)


def _support(monkeypatch, *ids):
    monkeypatch.setattr(kone_sim.scene, "supported_robots", lambda: list(ids), raising=False)


def test_robot_list_has_the_default(client, monkeypatch):
    got = client.get("/api/robots").json()
    assert got["default"] == DEFAULT and DEFAULT in got["robots"]
    _support(monkeypatch, DEFAULT, PANDA)
    assert client.get("/api/robots").json() == {"robots": [DEFAULT, PANDA], "default": DEFAULT}


def test_swapping_the_robot_is_a_new_revision(client, scene, monkeypatch):
    _support(monkeypatch, DEFAULT, PANDA)
    sid, url = scene["scene_id"], f"/api/scene/{scene['scene_id']}/robot"
    got = client.post(url, json={"robot_id": PANDA})
    assert got.status_code == 200
    got = got.json()
    assert got["scene"]["robot"]["model"] == PANDA and got["scene"]["revision"] == scene["revision"] + 1
    assert got["robot_card"]["model"] == PANDA and got["robot_card"]["reach_m"] > 0
    assert "model" not in scene["robot"]  # the old revision was copied, not edited
    assert store.scenes[sid]["robot"]["model"] == PANDA
    assert client.get(f"/api/scene/{sid}").json()["scene"] == got["scene"]

    same = client.post(url, json={"robot_id": PANDA}).json()
    assert same["scene"]["revision"] == got["scene"]["revision"]

    back = client.post(url, json={"robot_id": DEFAULT}).json()
    assert "model" not in back["scene"]["robot"] and back["scene"]["revision"] == got["scene"]["revision"] + 1
    assert back["robot_card"]["model"] == DEFAULT and "model" not in store.scenes[sid]["robot"]


def test_default_robot_on_a_fresh_scene_changes_nothing(client, scene, monkeypatch):
    _support(monkeypatch, DEFAULT, PANDA)
    got = client.post(f"/api/scene/{scene['scene_id']}/robot", json={"robot_id": DEFAULT}).json()
    assert got["scene"]["revision"] == scene["revision"] and "model" not in got["scene"]["robot"]


def test_unsupported_robot_and_unknown_scene(client, scene, monkeypatch):
    _support(monkeypatch, DEFAULT)
    url = f"/api/scene/{scene['scene_id']}/robot"
    for body in ({"robot_id": PANDA}, {"robot_id": None}, {}):
        bad = client.post(url, json=body)
        assert bad.status_code == 422 and bad.json()["detail"] == "This robot is not available in the simulation yet."
    assert store.scenes[scene["scene_id"]]["revision"] == scene["revision"]
    assert client.post("/api/scene/nope/robot", json={"robot_id": DEFAULT}).status_code == 404
