"""The chat bar can find a piece of labware and stand it on the bench."""

import pytest
from fastapi.testclient import TestClient

from kone_api import labware, store
from kone_api.integrations import anthropic
from kone_api.llm.generate import finish_brief, rule_brief
from kone_api.main import app
from kone_api.routes.brief import labware_query
from kone_sim.scene import brief_to_scene

SPEC = {"schema": "labware_spec/v1", "id": "rack_test", "name": "15 mL tube rack", "kind": "tube_rack", "size_m": [0.1276, 0.0856, 0.078],
        "grid": {"rows": 4, "cols": 6, "pitch_m": 0.02, "hole_diameter_m": None, "depth_m": None}}
ASSET = {"id": "rack_test", "kind": "labware", "name": "15 mL tube rack", "note": "128 × 86 × 78 mm · example.com",
         "source_url": "https://example.com/rack", "spec": SPEC}


@pytest.fixture()
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "STORE_FILE", tmp_path / "store.json")
    brief = finish_brief(rule_brief("We pack phone cases (15×8×2 cm) into shipping cartons."), "rule_parser")
    scene = brief_to_scene(brief, scene_id="scene_chat_labware")
    store.scenes[scene["scene_id"]] = scene
    asked = []

    async def search(q, refresh=False):
        asked.append(q)
        return {"query": q, "assets": [] if "nothing" in q else [ASSET]}

    monkeypatch.setattr(labware, "search", search)
    yield TestClient(app), brief, scene, asked
    store.scenes.pop(scene["scene_id"], None)


def _post(client, brief, scene, text):
    return client.post("/api/brief/chat", json={"brief": brief, "scene_id": scene["scene_id"], "messages": [{"role": "user", "content": text}]})


def test_rule_fallback_adds_labware(setup, monkeypatch):
    client, brief, scene, asked = setup
    monkeypatch.setattr(anthropic, "configured", lambda: False)
    assert labware_query("find a 96-well PCR plate and put it on the bench") == "96-well PCR plate"
    assert labware_query("the reels weigh 300 g") is None
    r = _post(client, brief, scene, "Add a tube rack")
    assert r.status_code == 200, r.text
    out = r.json()
    assert asked == ["tube rack"]
    placed = [o for o in out["scene"]["scene"]["objects"] if o["asset_id"] == "labware"]
    assert len(placed) == 1 and placed[0]["params"]["name"] == "15 mL tube rack"
    assert out["scene"]["scene"]["revision"] == scene["revision"] + 1
    assert "15 mL tube rack" in out["reply"] and "example.com" in out["reply"] and out["changed"] is False
    assert _post(client, brief, scene, "make the cases heavier").status_code == 503


def test_claude_field_adds_labware_and_reports_misses(setup, monkeypatch):
    client, brief, scene, asked = setup
    monkeypatch.setattr(anthropic, "configured", lambda: True)

    async def tool_call(system, messages, tool, **kw):
        assert "add_labware" in tool["input_schema"]["properties"]
        keys = ("floor_area_m2", "aisles", "shelf_rows_per_aisle", "items", "assumptions")
        return {"reply": "Looking for it.", "changed": False, "brief": {k: brief[k] for k in keys}, "add_labware": ["tube rack", "nothing here"]}

    monkeypatch.setattr(anthropic, "tool_call", tool_call)
    out = _post(client, brief, scene, "find a tube rack and something odd").json()
    assert asked == ["tube rack", "nothing here"]
    assert len([o for o in store.scenes[scene["scene_id"]]["objects"] if o["asset_id"] == "labware"]) == 1
    assert out["reply"].startswith("Looking for it. Added 15 mL tube rack") and 'Nothing was found for "nothing here"' in out["reply"]
    assert "add_labware" not in out
