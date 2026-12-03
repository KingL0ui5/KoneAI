"""Building a scene from a prompt: the apparatus on the bench and the suggested arm are decided on the server."""

import asyncio

import pytest
from fastapi.testclient import TestClient

import kone_sim.scene
from kone_api import labware, store
from kone_api.integrations import anthropic
from kone_api.llm.generate import finish_brief, rule_brief
from kone_api.main import app

DEFAULT, LITE6, PANDA, UR5E = "robotstudio_so101", "ufactory_lite6", "franka_emika_panda", "universal_robots_ur5e"
PROMPT = ("We run qPCR: pipette master mix into 96-well PCR plates (12.8x8.5x1.6 cm), with samples in 1.5 mL tube racks "
          "(9x6x4 cm) and reagents in bottles on a small bench in a 30 m2 lab.")
SID = "scene_bench_plan"


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "STORE_FILE", tmp_path / "store.json")
    monkeypatch.setattr(anthropic, "configured", lambda: False)  # the rules path: no network
    monkeypatch.setattr(kone_sim.scene, "supported_robots", lambda: [DEFAULT, LITE6, PANDA, UR5E], raising=False)
    yield TestClient(app)
    store.scenes.pop(SID, None)
    store.briefs.pop(SID, None)


def _labware(scene):
    return [o for o in scene["objects"] if o["asset_id"] == "labware"]


def _kinds(scene):
    return [o["params"]["spec"]["kind"] for o in _labware(scene)]


def _build(client, prompt=PROMPT, **extra):
    brief = finish_brief(rule_brief(PROMPT), "rule_parser")
    r = client.post("/api/scene", json={"brief": brief, "scene_id": SID, **({"prompt": prompt} if prompt else {}), **extra})
    assert r.status_code == 200
    return r.json()["scene"], brief


def test_prompt_fills_the_bench_with_what_the_method_implies(client):
    scene, brief = _build(client)
    accepted = [i for i in brief["items"] if i["accepted"]]
    kinds = _kinds(scene)
    assert len(kinds) > len(accepted)
    assert "tip_box" in kinds and "bottle" in kinds and "well_plate" in kinds and "tube_rack" in kinds
    assert all(kinds.count(k) <= 2 for k in set(kinds))
    names = [o["params"]["name"] for o in _labware(scene)]
    assert names[:len(accepted)] == [i["item_id"].replace("_", " ") for i in accepted]  # the brief's own items come first
    assert len({tuple(o["pose"]["pos"][:2]) for o in _labware(scene)}) == len(kinds)


def test_new_scene_starts_on_the_suggested_arm(client):
    scene, _ = _build(client)
    suggested = scene["robot"]["suggested"]
    assert suggested["id"] in (LITE6, PANDA, UR5E) and suggested["reason"].strip()
    assert scene["robot"]["model"] == suggested["id"]
    assert client.get(f"/api/scene/{SID}").json()["scene"]["robot"]["suggested"] == suggested


def test_without_a_prompt_the_brief_items_still_stand_on_the_bench(client):
    scene, brief = _build(client, prompt=None)
    assert len(_labware(scene)) >= len([i for i in brief["items"] if i["accepted"]])
    assert scene["robot"]["suggested"]["id"] in (LITE6, PANDA, UR5E)


def test_rebuild_keeps_labware_the_arm_and_the_suggestion(client):
    first, brief = _build(client)
    other = next(a for a in (LITE6, PANDA, UR5E) if a != first["robot"]["model"])
    swapped = client.post(f"/api/scene/{SID}/robot", json={"robot_id": other}).json()["scene"]
    again = client.post("/api/scene", json={"brief": brief, "scene_id": SID, "prompt": "Now only beakers."}).json()["scene"]
    assert again["revision"] == swapped["revision"] + 1
    assert _labware(again) == _labware(first)
    assert again["robot"]["model"] == other  # the customer's arm, not the suggested one
    assert again["robot"]["suggested"] == first["robot"]["suggested"]


def test_suggestion_survives_robot_swap_layout_and_labware_changes(client):
    scene, _ = _build(client)
    suggested, base = scene["robot"]["suggested"], f"/api/scene/{SID}"
    other = next(a for a in (LITE6, PANDA, UR5E) if a != suggested["id"])
    got = client.post(f"{base}/robot", json={"robot_id": other}).json()["scene"]
    assert got["robot"]["model"] == other and got["robot"]["suggested"] == suggested
    piece = _labware(got)[0]
    got = client.post(f"{base}/layout", json={"poses": {piece["instance_id"]: {"pos": [0.3, 0.2, 0.0], "quat": [1, 0, 0, 0]}}}).json()["scene"]
    assert got["robot"]["suggested"] == suggested
    got = client.post(f"{base}/labware/{piece['instance_id']}/remove").json()["scene"]
    assert got["robot"]["suggested"] == suggested and len(_labware(got)) == len(_labware(scene)) - 1
    got = client.post(f"{base}/labware", json={"spec": labware.default_spec("beaker")}).json()["scene"]
    assert got["robot"]["suggested"] == suggested and got["robot"]["model"] == other


def test_unsupported_suggestion_does_not_become_the_arm(client, monkeypatch):
    async def plan(text, robots=None, default_robot=None):
        return {"pieces": [{"name": "odd thing", "key": "no_such_kind"}, {"name": "tips", "key": "tip_box"}],
                "robot": {"id": "not_an_arm", "reason": "made up"}, "by": "claude"}

    monkeypatch.setattr(labware, "plan_bench", plan)
    scene, _ = _build(client)
    assert scene["robot"]["model"] == LITE6 and "tip_box" in _kinds(scene)  # the unknown piece is skipped


def test_plan_bench_falls_back_to_the_rules_when_claude_fails(monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("Claude 529")

    monkeypatch.setattr(anthropic, "configured", lambda: True)
    monkeypatch.setattr(anthropic, "tool_call", boom)
    plan = asyncio.run(labware.plan_bench(PROMPT, [LITE6, PANDA], LITE6))
    assert plan["by"] == "rules" and {p["key"] for p in plan["pieces"]} >= {"tip_box", "reagent_bottle", "plate_96"}
    assert plan["robot"]["id"] == PANDA and plan["robot"]["reason"]


def test_plan_bench_takes_claudes_pieces_and_arm(monkeypatch):
    async def answer(system, messages, tool, **k):
        assert k["timeout"] <= 15 and "plate_96" in system and LITE6 in system
        return {"pieces": [{"name": "PCR plate", "key": "plate_96"}, {"name": "bad", "key": "nope"}, {"name": "tips", "key": "tip_box"}],
                "robot": LITE6, "robot_reason": "light plates close together"}

    monkeypatch.setattr(anthropic, "configured", lambda: True)
    monkeypatch.setattr(anthropic, "tool_call", answer)
    plan = asyncio.run(labware.plan_bench(PROMPT, [LITE6, PANDA], LITE6))
    assert plan == {"pieces": [{"name": "PCR plate", "key": "plate_96"}, {"name": "tips", "key": "tip_box"}],
                    "robot": {"id": LITE6, "reason": "light plates close together"}, "by": "claude"}
