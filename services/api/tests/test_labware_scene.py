"""Labware on the bench: the add and remove routes."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kone_api import store
from kone_api.llm.generate import finish_brief, rule_brief
from kone_api.main import app
from kone_sim.scene import LAYOUT_HI, TABLE_Z, brief_to_scene

PLATE = json.loads((Path(__file__).resolve().parents[3] / "contracts" / "labware_spec.example.json").read_text())
RACK = {"schema": "labware_spec/v1", "name": "15 mL tube rack", "kind": "tube_rack", "size_m": [0.1276, 0.0856, 0.078],
        "grid": {"rows": 4, "cols": 6, "pitch_m": 0.02, "hole_diameter_m": None, "depth_m": None}}


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "STORE_FILE", tmp_path / "store.json")
    monkeypatch.setenv("CREEM_API_KEY", "")
    return TestClient(app)


@pytest.fixture()
def scene(client):
    brief = finish_brief(rule_brief("We pack phone cases (15×8×2 cm) into shipping cartons."), "rule_parser")
    scene = brief_to_scene(brief, scene_id="scene_labware_api")
    store.scenes[scene["scene_id"]] = scene
    yield scene
    store.scenes.pop(scene["scene_id"], None)


def _labware(scene):
    return [o for o in scene["objects"] if o["asset_id"] == "labware"]


def test_add_bumps_the_revision_and_stores_the_piece(client, scene):
    r = client.post(f"/api/scene/{scene['scene_id']}/labware", json={"spec": PLATE})
    assert r.status_code == 200 and set(r.json()) == {"scene", "brief", "robot_card"}
    new = r.json()["scene"]
    assert new["revision"] == scene["revision"] + 1
    (piece,) = _labware(new)
    assert piece["instance_id"] == "labware_0" and piece["pose"]["pos"][2] == TABLE_Z and piece["pose"]["quat"] == [1, 0, 0, 0]
    assert piece["params"] == {"spec": PLATE, "name": "96-well plate", "source_url": PLATE["source"]["url"]}
    assert client.get(f"/api/scene/{scene['scene_id']}").json()["scene"] == new
    r = client.post(f"/api/scene/{scene['scene_id']}/labware", json={"spec": RACK, "name": "Rack B", "source_url": "https://example.com/r"})
    new2 = r.json()["scene"]
    assert new2["revision"] == scene["revision"] + 2 and [o["instance_id"] for o in _labware(new2)] == ["labware_0", "labware_1"]
    assert _labware(new2)[1]["params"]["name"] == "Rack B" and _labware(new2)[1]["params"]["source_url"] == "https://example.com/r"
    assert _labware(new2)[1]["pose"]["pos"][:2] != piece["pose"]["pos"][:2]


def test_explicit_pos_is_respected_and_clipped(client, scene):
    url = f"/api/scene/{scene['scene_id']}/labware"
    assert _labware(client.post(url, json={"spec": PLATE, "pos": [0.45, -0.1]}).json()["scene"])[0]["pose"]["pos"] == [0.45, -0.1, TABLE_Z]
    far = _labware(client.post(url, json={"spec": RACK, "pos": [3, 0.2]}).json()["scene"])[1]["pose"]["pos"]
    assert far == [round(LAYOUT_HI[0] - RACK["size_m"][0] / 2, 4), 0.2, TABLE_Z]
    assert client.post(url, json={"spec": PLATE, "pos": [0.1]}).status_code == 422
    assert client.post(url, json={"spec": PLATE, "pos": ["a", "b"]}).status_code == 422


def test_bad_requests(client, scene):
    url = f"/api/scene/{scene['scene_id']}/labware"
    for body in ({}, {"spec": "plate"}, {"spec": None}):
        r = client.post(url, json=body)
        assert r.status_code == 422 and r.json()["detail"] == "labware spec required"
    r = client.post(url, json={"spec": {"kind": "spaceship", "size_m": [0.1, 0.1, 0.1]}})
    assert r.status_code == 422 and "unknown kind" in r.json()["detail"]
    assert client.post(url, json={"spec": {"kind": "box", "size_m": [0.1, 0.1]}}).status_code == 422
    assert client.post(url, json={"spec": {**PLATE, "grid": "8x12"}}).status_code == 422
    assert client.post(url, json={"spec": {**PLATE, "grid": {**PLATE["grid"], "hole_diameter_m": "wide"}}}).status_code == 422
    r = client.post(url, json={"spec": {"kind": "box", "size_m": [0.9, 0.8, 0.1]}})
    assert r.status_code == 422 and r.json()["detail"] == "There is no free space on the bench for this piece."
    assert store.scenes[scene["scene_id"]]["revision"] == scene["revision"] and not _labware(store.scenes[scene["scene_id"]])
    r = client.post("/api/scene/nope/labware", json={"spec": PLATE})
    assert r.status_code == 404 and r.json()["detail"] == "unknown scene"


def test_full_bench(client, scene):
    url = f"/api/scene/{scene['scene_id']}/labware"
    for _ in range(8):
        assert client.post(url, json={"spec": PLATE}).status_code == 200
    r = client.post(url, json={"spec": PLATE})
    assert r.status_code == 422 and r.json()["detail"] == "The bench holds at most 8 pieces of labware."


def test_remove(client, scene):
    sid = scene["scene_id"]
    client.post(f"/api/scene/{sid}/labware", json={"spec": PLATE})
    client.post(f"/api/scene/{sid}/labware", json={"spec": RACK})
    r = client.post(f"/api/scene/{sid}/labware/labware_0/remove")
    assert r.status_code == 200 and set(r.json()) == {"scene", "brief", "robot_card"}
    assert r.json()["scene"]["revision"] == scene["revision"] + 3
    assert [o["instance_id"] for o in _labware(r.json()["scene"])] == ["labware_1"]
    for missing in ("labware_0", "carton_0"):
        r = client.post(f"/api/scene/{sid}/labware/{missing}/remove")
        assert r.status_code == 404 and r.json()["detail"] == "no such labware"
    r = client.post("/api/scene/nope/labware/labware_1/remove")
    assert r.status_code == 404 and r.json()["detail"] == "unknown scene"
    assert store.scenes[sid]["revision"] == scene["revision"] + 3
