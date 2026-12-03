"""Backend logic that needs no network: the fallback parser, pricing, payment proofs and the paid-only download."""

import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from kone_api import config, store
from kone_api.integrations import creem
from kone_api.llm.generate import finish_brief, rule_brief
from kone_api.main import app
from kone_sim.robots import menu
from kone_sim.scene import brief_to_scene, mjcf_sha256

PROMPT = ("I run a 2,000 m² warehouse. We pack phone cases (15×8×2 cm), cable reels (10 cm across) and small boxes "
          "(12×10×6 cm) into shipping cartons. Sometimes also large boxes (40×30×30 cm).")


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "STORE_FILE", tmp_path / "store.json")
    monkeypatch.setenv("CREEM_API_KEY", "")  # never touch Creem from tests
    return TestClient(app)


@pytest.fixture()
def scene(client):
    brief = finish_brief(rule_brief(PROMPT), "rule_parser")
    scene = brief_to_scene(brief, scene_id="scene_pytest")
    store.scenes[scene["scene_id"]] = scene
    yield scene
    store.scenes.pop(scene["scene_id"], None)
    store.reports.pop(mjcf_sha256(scene), None)


def _pass(scene):
    store.reports[mjcf_sha256(scene)] = {"overall_pass": True, "episodes_per_test": 1, "tests": [], "controller": "test"}


def test_rule_parser_reads_the_demo_prompt():
    brief = finish_brief(rule_brief(PROMPT), "rule_parser")
    assert brief["floor_area_m2"] == 2000
    assert [(i["item_id"], i["accepted"]) for i in brief["items"]] == \
        [("phone_case", True), ("cable_reel", True), ("small_box", True), ("large_box", False)]
    assert brief["items"][1]["shape"] == "cylinder" and brief["items"][0]["size_m"] == [0.15, 0.08, 0.02]


def test_boxes_are_laid_flat():
    brief = finish_brief({"items": [{"item_id": "x", "shape": "box", "size_m": [0.03, 0.04, 0.05], "mass_kg": 0.05,
                                     "mass_estimated": True}]}, "t")
    assert brief["items"][0]["size_m"] == [0.05, 0.04, 0.03]


def test_nothing_is_sold_before_the_tests_pass(client, scene):
    quote = client.post("/api/quote", json={"scene_id": scene["scene_id"]}).json()
    assert quote["price_cents"] == 4900 and quote["currency"] == "EUR" and not quote["validation_pass"]
    assert client.post("/api/checkout", json={"quote_id": quote["quote_id"]}).status_code == 409


def test_scene_keeps_or_switches_its_robot(client):
    brief = finish_brief(rule_brief(PROMPT), "rule_parser")
    made = client.post("/api/scene", json={"brief": brief, "scene_id": "scene_robot_test"}).json()
    card = made["robot_card"]
    assert card["asset_id"] == "arm_so101_class" and card["params"] and {r["asset_id"] for r in card["robots"]} >= {"arm_so101_class", "tidybot"}
    assert client.post("/api/scene", json={"brief": brief, "scene_id": "scene_robot_test", "robot": "r2d2"}).status_code == 422
    if not next(r for r in card["robots"] if r["asset_id"] == "tidybot")["available"]:
        return  # no MuJoCo Menagerie checkout on this machine
    switched = client.post("/api/scene", json={"brief": brief, "scene_id": "scene_robot_test", "robot": "tidybot"}).json()
    assert switched["scene"]["robot"]["asset_id"] == "tidybot" and "params" not in switched["robot_card"]
    kept = client.post("/api/scene", json={"brief": brief, "scene_id": "scene_robot_test"}).json()  # e.g. a chat edit
    assert kept["scene"]["robot"]["asset_id"] == "tidybot" and kept["scene"]["revision"] == 3
    store.scenes.pop("scene_robot_test", None)


def test_robot_pack_is_only_sold_for_the_so101(client, scene):
    other = {**scene, "scene_id": "scene_other", "robot": {**scene["robot"], "asset_id": "tidybot", "params": {}}}
    store.scenes["scene_other"] = other
    try:
        if next(r for r in menu() if r["asset_id"] == "tidybot")["available"]:
            _pass(other)
            quote = client.post("/api/quote", json={"scene_id": "scene_other"}).json()
            assert not quote["validation_pass"] and "SO-101" in quote["not_for_sale_reason"]
            assert client.post("/api/checkout", json={"quote_id": quote["quote_id"]}).status_code == 409
            store.reports.pop(mjcf_sha256(other), None)
        bom = client.get("/api/bom?scene_id=scene_other").json()
        assert bom["lines"] == [] and "no parts list" in bom["notes"][0]
    finally:
        store.scenes.pop("scene_other", None)


def test_download_only_after_payment(client, scene, monkeypatch):
    _pass(scene)
    quote = client.post("/api/quote", json={"scene_id": scene["scene_id"]}).json()
    order = client.post("/api/checkout", json={"quote_id": quote["quote_id"]}).json()
    assert order["mode"] == "dev_simulated"
    assert client.get(f"/api/jobs/{order['job_id']}").json()["status"] == "awaiting_payment"
    assert client.get(f"/api/jobs/{order['job_id']}/robot_pack.zip").status_code == 404


def test_retrain_needs_a_credit(client, scene):
    _pass(scene)
    assert client.post("/api/retrain", json={"account": "acct_none", "scene_id": scene["scene_id"]}).status_code == 402


def test_creem_redirect_signature(monkeypatch):
    monkeypatch.setenv("CREEM_API_KEY", "creem_test_dummy")
    query = "checkout_id=ch_1&order_id=ord_2&customer_id=cust_3&product_id=prod_4"
    sig = hashlib.sha256((query.replace("&", "|") + "|salt=creem_test_dummy").encode()).hexdigest()
    assert creem.verify_redirect(f"{query}&signature={sig}")
    assert not creem.verify_redirect(f"{query.replace('ch_1', 'ch_9')}&signature={sig}")
    assert creem.mode() == "test"


def test_creem_webhook_signature(client, monkeypatch):
    monkeypatch.setenv("CREEM_WEBHOOK_SECRET", "whsec_test")
    raw = json.dumps({"eventType": "checkout.completed", "object": {"id": "ch_unknown"}}).encode()
    good = hmac.new(b"whsec_test", raw, hashlib.sha256).hexdigest()
    assert client.post("/api/webhooks/creem", content=raw, headers={"creem-signature": good}).status_code == 200
    assert client.post("/api/webhooks/creem", content=raw, headers={"creem-signature": "00"}).status_code == 401


def test_sim_token_matches_the_sim_server():
    from kone_api.sim_client import sim_token
    from kone_sim import server

    token, _ = sim_token("sess_x")
    assert config.SIM_SECRET == server.SECRET and server.verify("sess_x", token) and not server.verify("sess_y", token)


def test_layout_is_saved_as_a_new_revision_and_needs_its_own_tests(client, scene):
    _pass(scene)
    out = client.post(f"/api/scene/{scene['scene_id']}/layout",
                      json={"poses": {"carton_0": {"pos": [0.25, -0.2, 0.75], "quat": [1, 0, 0, 0]}}})
    moved = out.json()["scene"]
    try:
        assert out.status_code == 200 and moved["revision"] == scene["revision"] + 1
        assert next(o for o in moved["objects"] if o["instance_id"] == "carton_0")["pose"]["pos"] == [0.25, -0.2, 0.75]
        assert not client.post("/api/quote", json={"scene_id": scene["scene_id"]}).json()["validation_pass"]
        assert client.post(f"/api/scene/{scene['scene_id']}/layout", json={"poses": {"carton_0": {"pos": "x"}}}).status_code == 422
    finally:
        store.reports.pop(mjcf_sha256(moved), None)


def test_feedback_is_kept_with_the_scene(client, scene):
    assert client.post(f"/api/scene/{scene['scene_id']}/feedback", json={"text": " "}).status_code == 422
    assert client.post(f"/api/scene/{scene['scene_id']}/feedback", json={"text": "too slow"}).json() == {"saved": 1}
    assert store.store["feedback"].pop(scene["scene_id"])[0]["text"] == "too slow"
