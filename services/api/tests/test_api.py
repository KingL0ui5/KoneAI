import json

from fastapi.testclient import TestClient

from app import config, store
from app.integrations import creem
from app.main import app

client = TestClient(app)
PROMPT = "A 900 m2 warehouse. We shelve shipping cartons (40×30×25 cm) and 3 kg cable reels from pallets."


def make_scene(scene_id="s1"):
    res = client.post("/api/scenes", json={"scene_id": scene_id, "prompt": PROMPT})
    assert res.status_code == 200
    return res.json()


def test_scene_from_prompt_has_cell_and_render():
    d = make_scene()
    kinds = {b["kind"] for b in d["render"]["bodies"]}
    assert kinds == {"robot", "shelf", "pallet", "item"}
    assert all(b["geoms"] for b in d["render"]["bodies"])
    assert d["scene"]["brief"]["floor_area_m2"] == 900


def test_ops_move_add_remove_and_reject_stale_revisions():
    d = make_scene()
    rev = d["scene"]["revision"]
    on_pallet = next(o for o in d["scene"]["objects"] if o["kind"] == "item")
    ops = [
        {"op": "move_object", "target": "pallet_0", "pose": {"pos": [1.3, -0.4, 0]}},
        {"op": "add_object", "asset_id": "builtin_bollard", "pose": {"pos": [-1.5, -1, 0]}},
        {"op": "add_object", "asset_id": "cable_reel", "pose": {"pos": [0, 1.5, 0]}},
    ]
    d2 = client.post("/api/scenes/s1/ops", json={"base_revision": rev, "ops": ops}).json()
    objs = {o["instance_id"]: o for o in d2["scene"]["objects"]}
    moved = objs[on_pallet["instance_id"]]["pose"]["pos"]
    assert moved[0] == round(on_pallet["pose"]["pos"][0] - 0.2, 4) and moved[1] == round(on_pallet["pose"]["pos"][1] - 0.4, 4)  # rode along with the pallet
    dropped = next(o for o in d2["scene"]["objects"] if o["asset_id"] == "cable_reel" and o["pose"]["pos"][1] == 1.5)
    assert dropped["pose"]["pos"][2] == 1.0  # landed on the shelf top, not inside it
    assert client.post("/api/scenes/s1/ops", json={"base_revision": rev, "ops": []}).status_code == 409
    assert client.post("/api/scenes/s1/ops", json={"base_revision": rev + 1, "ops": [{"op": "remove_object", "target": "shelf_0"}]}).status_code == 422
    assert client.post("/api/scenes/s1/ops", json={"base_revision": rev + 1, "ops": [{"op": "set_param", "param": "upper_arm_length", "value": 1.0}]}).status_code == 422


def test_live_session_needs_practice_first():
    make_scene()
    assert client.post("/api/sessions", json={"scene_id": "s1"}).status_code == 409


def test_webhook_rejects_bad_signatures_and_marks_orders_paid(monkeypatch):
    make_scene()
    order = {"order_id": "ord_1", "scene_id": "s1", "product": "robot_pack", "status": "awaiting_payment", "payment": {}}
    store.save("orders", "ord_1", order)
    body = json.dumps({"id": "evt_1", "eventType": "checkout.completed", "object": {"id": "ch_1", "request_id": "ord_1"}}).encode()

    # Placeholder secret: nothing is accepted, even a correctly computed signature.
    assert client.post("/api/webhooks/creem", content=body, headers={"creem-signature": creem.sign(body, "whsec_placeholder")}).status_code == 401

    monkeypatch.setenv("CREEM_WEBHOOK_SECRET", "whsec_real_secret")
    config.settings.cache_clear()
    assert client.post("/api/webhooks/creem", content=body, headers={"creem-signature": "0" * 64}).status_code == 401
    assert client.post("/api/webhooks/creem", content=body).status_code == 401
    assert store.load("orders", "ord_1")["status"] == "awaiting_payment"
    assert client.post("/api/webhooks/creem", content=body, headers={"creem-signature": creem.sign(body, "whsec_real_secret")}).status_code == 200
    assert store.load("orders", "ord_1")["status"] == "paid"
    assert client.get("/api/scenes/s1/orders").json()["robot_pack_paid"]


def test_pack_is_locked_until_paid_and_simulated_payment_is_dev_only(monkeypatch):
    make_scene()
    assert client.get("/api/scenes/s1/pack.zip").status_code == 402
    assert client.post("/api/checkout", json={"scene_id": "s1"}).status_code == 422  # no passed practice run yet
    store.save("orders", "ord_2", {"order_id": "ord_2", "scene_id": "s1", "product": "robot_pack", "status": "awaiting_payment", "payment": {}})
    monkeypatch.setenv("CREEM_API_KEY", "creem_test_realkey")
    config.settings.cache_clear()
    assert client.post("/api/dev/simulate-payment", json={"order_id": "ord_2"}).status_code == 403
