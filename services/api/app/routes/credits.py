"""Payments through Creem, and the Robot Pack download they unlock."""

from __future__ import annotations

import csv
import io
import json
import uuid
import zipfile

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from app import store
from app.config import settings
from app.contracts import now_iso
from app.integrations import creem
from app.jobs import queue
from app.jobs.pricing import PRODUCTS, config_hash, quote
from app.routes.simulations import load_scene
from app.sim.robot import TORQUE_LIMIT, Arm
from app.sim.scene import scene_to_mjcf

router = APIRouter(prefix="/api")


def _orders(scene_id: str) -> list[dict]:
    return [o for o in store.all_of("orders") if o["scene_id"] == scene_id]


def _mark_paid(order: dict, **payment) -> dict:
    if order["status"] != "paid":
        order["status"] = "paid"
        order["payment"] = {**order.get("payment", {}), **payment, "paid_at": now_iso()}
        store.save("orders", order["order_id"], order)
    return order


async def _refresh(order: dict) -> dict:
    """Without a public webhook URL (local development), ask Creem directly whether the checkout completed."""
    checkout_id = order.get("payment", {}).get("creem_checkout_id")
    if order["status"] == "awaiting_payment" and checkout_id and creem.configured():
        try:
            checkout = await creem.get_checkout(checkout_id)
            if checkout.get("status") == "completed":
                _mark_paid(order, via="checkout_status")
        except (creem.CreemError, OSError):
            pass
    return order


@router.get("/scenes/{scene_id}/orders")
async def orders(scene_id: str) -> dict:
    found = [await _refresh(o) for o in _orders(scene_id)]
    return {
        "orders": found,
        "robot_pack_paid": any(o["product"] == "robot_pack" and o["status"] == "paid" for o in found),
        "creem_configured": creem.configured(),
        "products": PRODUCTS,
    }


class Checkout(BaseModel):
    scene_id: str
    product: str = "robot_pack"


@router.post("/checkout")
async def checkout(body: Checkout) -> dict:
    if body.product not in PRODUCTS:
        raise HTTPException(400, "Unknown product")
    scene = load_scene(body.scene_id)
    job = queue.latest(scene.scene_id, done_only=True)
    if body.product == "robot_pack" and (job is None or not job["report"]["overall_pass"]):
        raise HTTPException(422, "The Robot Pack is only sold once practice runs have passed the test suite")
    q = quote(scene, body.product, cache_hit=job is not None and job["config_hash"] == config_hash(scene))
    order = {"order_id": f"ord_{uuid.uuid4().hex[:10]}", "scene_id": scene.scene_id, "product": body.product, "status": "awaiting_payment", "quote": q, "job_id": job and job["job_id"], "payment": {}, "created_at": now_iso()}
    store.save("orders", order["order_id"], order)
    if not creem.configured():
        return {"order": order, "checkout_url": None, "creem_configured": False}
    try:
        session = await creem.create_checkout(q["creem_product_id"], order["order_id"], f"{settings().web_url}/env/{scene.scene_id}/pack?order={order['order_id']}", {"order_id": order["order_id"], "scene_id": scene.scene_id})
    except (creem.CreemError, OSError) as e:
        raise HTTPException(502, str(e)) from e
    order["payment"] = {"creem_checkout_id": session.get("id")}
    store.save("orders", order["order_id"], order)
    return {"order": order, "checkout_url": session.get("checkout_url"), "creem_configured": True}


@router.post("/webhooks/creem")
async def creem_webhook(request: Request) -> dict:
    raw = await request.body()
    if not creem.verify_webhook(raw, request.headers.get("creem-signature")):
        raise HTTPException(401, "Invalid signature")
    event = json.loads(raw)
    if event.get("eventType") == "checkout.completed":
        obj = event.get("object") or {}
        order_id = obj.get("request_id") or (obj.get("metadata") or {}).get("order_id")
        order = store.load("orders", order_id) if order_id else None
        if order:
            _mark_paid(order, via="webhook", creem_checkout_id=obj.get("id"), creem_event_id=event.get("id"))
    return {"received": True}


class Simulate(BaseModel):
    order_id: str


@router.post("/dev/simulate-payment")
def simulate_payment(body: Simulate) -> dict:
    """Stands in for the Creem webhook while the Creem keys are placeholders. Refused once a real key is set."""
    if creem.configured():
        raise HTTPException(403, "Creem is configured; pay through the test checkout instead")
    order = store.load("orders", body.order_id)
    if order is None:
        raise HTTPException(404, "Order not found")
    return _mark_paid(order, via="simulated", simulated=True)


README = """# Robot Pack: {scene_id}

Generated {now}. Everything here was produced in simulation.

## What is in this pack

- `robot.xml`: the compiled MuJoCo model of your cell (arm, shelf, inbound pallet, your items).
- `planner_params.json`: the motion planner settings tuned by practice runs on your cell.
- `validation_report.json`: the test results, including runs where items were shoved and knocked off the cup.
- `brief.json`: your items with the size and weight used in the physics and the page each figure came from.
- `bom.json`, `bom.csv`: the parts list with supplier pages (included if you opened the parts list first).
- `build_notes.md`: link lengths and joint limits for this configuration.

## What is not in this pack

- No neural network policy (`policy.onnx`). The robot's behaviour is a scripted motion planner whose settings
  were tuned in simulation. It has not been trained with reinforcement learning.
- No calibration wizard and no real-robot validation. Nothing here has run on hardware.
- This is a simulation test report, not a safety certificate.

## Result

Configuration `{config}`. Suite `{suite}`: {verdict}.
"""


@router.get("/scenes/{scene_id}/pack.zip")
async def pack(scene_id: str) -> Response:
    scene = load_scene(scene_id)
    if not any(o["product"] == "robot_pack" and o["status"] == "paid" for o in [await _refresh(o) for o in _orders(scene_id)]):
        raise HTTPException(402, "The Robot Pack unlocks after payment")
    job = queue.latest(scene_id, done_only=True)
    if job is None:
        raise HTTPException(409, "No completed practice run for this scene")
    xml, _ = scene_to_mjcf(scene)
    arm = Arm.from_params(scene.robot.params)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("robot.xml", xml)
        z.writestr("planner_params.json", json.dumps({"type": "motion_planner", "control_hz": 50, "config_hash": job["config_hash"], "joint_order": ["j1", "j2", "j3", "j4", "j5"], "params": job["policy"]["params"]}, indent=1))
        z.writestr("validation_report.json", json.dumps(job["report"], indent=1))
        z.writestr("brief.json", scene.brief.model_dump_json(by_alias=True, indent=1))
        z.writestr("scene.json", scene.model_dump_json(by_alias=True, indent=1))
        bom = store.load("bom", f"{scene_id}_u{round(arm.upper * 100)}_f{round(arm.fore * 100)}")
        if bom:
            z.writestr("bom.json", json.dumps(bom, indent=1))
            out = io.StringIO()
            w = csv.writer(out)
            w.writerow(["line", "part", "qty", "candidate", "supplier", "listed_price", "currency", "source_url", "retrieved_at"])
            for line in bom["lines"]:
                price = line["listed_price"] or {}
                w.writerow([line["line"], line["part"], line["qty"], line["candidate"], line["supplier"], price.get("amount"), price.get("currency"), line["source_url"], line["retrieved_at"]])
            z.writestr("bom.csv", out.getvalue())
        z.writestr(
            "build_notes.md",
            f"# Build notes\n\n- Upper arm link: {arm.upper:.2f} m\n- Forearm link: {arm.fore:.2f} m\n- Reach: {arm.reach:.2f} m\n"
            f"- Payload used in simulation: {arm.payload_kg} kg (from an assumed {TORQUE_LIMIT['j2']:.0f} N m shoulder torque limit; not a measured value)\n"
            "- Five joints: base yaw, shoulder, elbow, wrist pitch, cup yaw. Vacuum cup tool.\n\nThese are the simulated arm's parameters, not assembly instructions for tested hardware.\n",
        )
        z.writestr("README.md", README.format(scene_id=scene_id, now=now_iso(), config=job["config_hash"], suite=job["report"]["suite"], verdict="passed" if job["report"]["overall_pass"] else "did not pass"))
    return Response(buf.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="robot-pack-{scene_id}.zip"'})
