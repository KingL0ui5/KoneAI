"""Quotes, Creem checkouts, credits, the training paywall and the three ways a payment is confirmed."""

from __future__ import annotations

import json
from urllib.parse import quote as urlquote

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from kone_api import config
from kone_api.integrations import creem
from kone_api.jobs import orders, pricing
from kone_api.jobs.pricing import make_quote
from kone_api.routes.simulations import get_scene
from kone_api.store import jobs, quotes, save, scenes, store

router = APIRouter(prefix="/api")


def _studio(scene_id: str | None, query: str, stage: str = "pack") -> str:
    return f"{config.WEB_URL}/studio/{scene_id}/{stage}?{query}" if scene_id else f"{config.WEB_URL}/?{query}"


@router.post("/quote")
async def quote(body: dict):
    q = make_quote(get_scene(body.get("scene_id")))
    quotes[q["quote_id"]] = q
    save()
    return q


@router.post("/checkout")
async def checkout(body: dict):
    q = quotes.get(body.get("quote_id", ""))
    if not q or q["scene_id"] not in scenes:
        raise HTTPException(404, "unknown quote")
    job = orders.new_job(scenes[q["scene_id"]], q["quote_id"], body.get("account"))
    if creem.mode() == "off":
        job["payment"]["creem_checkout_id"] = "dev_simulated"
        save()
        return {"job_id": job["job_id"], "mode": "dev_simulated", "checkout_url": f"{config.API_URL}/api/dev/pay/{job['job_id']}",
                "note": "No Creem key configured: this is a simulated payment, no Creem call was made."}
    try:
        out = await orders.start_checkout("robot_pack", {"job_id": job["job_id"], "account": body.get("account"),
                                                         "scene_id": q["scene_id"]})
    except RuntimeError as e:
        job["status"], job["error"] = "failed", "checkout could not be created"
        save()
        raise HTTPException(502, str(e)) from e
    job["payment"]["creem_checkout_id"] = out["checkout_id"]
    save()
    return {"job_id": job["job_id"], **out}


@router.post("/credits/checkout")
async def credits_checkout(body: dict):
    account = str(body.get("account", ""))[:64]
    if not account:
        raise HTTPException(422, "account required")
    if creem.mode() == "off":
        raise HTTPException(503, "No Creem key configured")
    scene_id = body.get("scene_id") if body.get("scene_id") in scenes else None
    try:
        return await orders.start_checkout("retrain_credits_3", {"account": account, "scene_id": scene_id})
    except RuntimeError as e:
        raise HTTPException(502, str(e)) from e


@router.get("/credits")
async def credits(account: str):
    return {"account": account, "credits": store["credits"].get(account, 0),
            "pack": {k: creem.CATALOG["retrain_credits_3"][k] for k in ("name", "price", "currency", "credits")}}


@router.post("/retrain")
async def retrain(body: dict):
    """Spend one credit: re-issue the Robot Pack for a changed layout that has passed its tests."""
    account, scene = str(body.get("account", "")), get_scene(body.get("scene_id"))
    if store["credits"].get(account, 0) < 1:
        raise HTTPException(402, "No credits left")
    job = orders.new_job(scene, None, account)  # raises before any credit is taken if the layout has not passed
    store["credits"][account] -= 1
    orders.start_job(job, method="credit")
    return {"job_id": job["job_id"], "credits": store["credits"][account]}


def _training_due(scene: dict, part: str) -> int:
    """What this part of the training costs for this studio right now, in cents. Raises when it cannot be bought."""
    sid = scene["scene_id"]
    if part not in orders.TRAINING_KINDS:
        raise HTTPException(422, "part must be compute or result")
    if orders.training_unlocked(sid, part):
        raise HTTPException(409, "This is already paid for this studio.")
    if part == "compute":
        return pricing.compute_fee(scene)["price"]
    if not orders.training_unlocked(sid, "compute"):
        raise HTTPException(409, "Pay the compute fee and train first.")
    fee = pricing.result_fee(scene)
    if fee["status"] != "passed":
        raise HTTPException(409, "The tests are still running." if fee["status"] == "testing" else
                            "This layout has not passed its simulation tests, so there is no result fee to pay.")
    return fee["price"]


def _training_return(scene_id: str, part: str) -> str:
    return _studio(scene_id, "training=1", "train") if part == "compute" else _studio(scene_id, "result=1", "live")


@router.get("/training/access")
async def training_access(scene_id: str, account: str | None = None):
    """What this studio has paid for and what each part costs: the compute fee opens training, the result fee
    (only for a passed test report) opens the live session."""
    scene = get_scene(scene_id)
    if creem.mode() != "off" and not orders.training_unlocked(scene_id, "result"):
        await orders.confirm_training_with_creem(scene_id)
    paid = store["training"].get(scene_id, {})
    compute = {**pricing.compute_fee(scene), "unlocked": "compute" in paid, "method": paid.get("compute", {}).get("method")}
    result = {**pricing.result_fee(scene), "unlocked": "result" in paid, "method": paid.get("result", {}).get("method"),
              "range": [pricing.RESULT_FEE_MIN, pricing.RESULT_FEE_MAX]}
    if "result" in paid:
        result["price"] = paid["result"].get("amount")
    return {"scene_id": scene_id, "creem_mode": creem.mode(), "bypass": config.PAYWALL_BYPASS, "compute": compute, "result": result}


@router.post("/training/bypass")
async def training_bypass(body: dict):
    """Skip the paywall without a payment, only when PAYWALL_BYPASS is set. Skipping the result fee also skips the
    compute fee and does not wait for a passed test report."""
    scene_id, part = get_scene(body.get("scene_id"))["scene_id"], body.get("part", "compute")
    if not config.PAYWALL_BYPASS:
        raise HTTPException(404)
    if part not in orders.TRAINING_KINDS:
        raise HTTPException(422, "part must be compute or result")
    for p in ("compute", "result")[: 1 if part == "compute" else 2]:
        orders.unlock_training(scene_id, p, str(body.get("account") or "")[:64] or None, "bypass", "paywall_bypass", 0)
    return {"scene_id": scene_id, "part": part, "unlocked": True}


@router.post("/training/checkout")
async def training_checkout(body: dict):
    """Start paying one part. The amount is always calculated here, from the scene and its stored test report."""
    scene, part, account = get_scene(body.get("scene_id")), body.get("part", "compute"), str(body.get("account") or "")[:64]
    scene_id = scene["scene_id"]
    if not account:
        raise HTTPException(422, "account required")
    amount = _training_due(scene, part)
    if amount == 0:  # nothing to train: a policy for this arm already exists
        orders.unlock_training(scene_id, part, account, "free", "cache_hit", 0)
        return {"mode": "free", "checkout_url": _training_return(scene_id, part), "amount": 0}
    if creem.mode() == "off":
        return {"mode": "dev_simulated", "amount": amount,
                "checkout_url": f"{config.API_URL}/api/dev/pay-training/{scene_id}?part={part}&account={urlquote(account, safe='')}",
                "note": "No Creem key configured: this is a simulated payment, no Creem call was made."}
    url = orders.open_training_checkout(part, scene_id, amount)
    if not url:
        try:
            url = (await orders.start_checkout(orders.TRAINING_KINDS[part], {"scene_id": scene_id, "account": account}, amount))["checkout_url"]
        except (RuntimeError, httpx.HTTPError) as e:
            raise HTTPException(502, str(e)) from e
    return {"mode": f"creem_{creem.mode()}", "checkout_url": url, "amount": amount}


@router.get("/creem/return")
async def creem_return(request: Request):
    """Creem sends the buyer back here. Nothing in the URL is trusted until the signature checks out, and then
    Creem is asked directly that the checkout is completed."""
    checkout_id = request.query_params.get("checkout_id", "")
    if not creem.verify_redirect(request.url.query):
        raise HTTPException(401, "bad redirect signature")
    remote = await creem.get_checkout(checkout_id)
    if remote.get("status") != "completed":
        raise HTTPException(402, f"checkout is {remote.get('status')}")
    known = store["checkouts"].get(checkout_id)
    paid_for = (remote.get("metadata") or {}).get("evidence_sha256")
    if known and known["kind"] == "protocol_pack" and paid_for and paid_for != known.get("evidence_sha256"):
        raise HTTPException(409, "this payment is for a different set of sources")
    ck = orders.settle(checkout_id, "signed_redirect+lookup")
    if not ck:
        raise HTTPException(404, "unknown checkout")
    if ck["kind"] == "protocol_pack":
        return RedirectResponse(f"{config.WEB_URL}/studio/{ck['protocol_id']}/pack?order={ck['order_id']}")
    if ck["kind"] in orders.TRAINING_KINDS.values():
        return RedirectResponse(_training_return(ck["scene_id"], "compute" if ck["kind"] == "training" else "result"))
    return RedirectResponse(_studio(ck.get("scene_id"), f"job={ck['job_id']}" if ck["kind"] == "robot_pack" else "credits=1"))


@router.post("/webhooks/creem")
async def creem_webhook(request: Request):
    raw = await request.body()
    if not creem.verify_webhook(raw, request.headers.get("creem-signature", "")):
        raise HTTPException(401, "bad signature")
    event = json.loads(raw)
    if event.get("eventType") == "checkout.completed":
        orders.settle((event.get("object") or {}).get("id", ""), "webhook")
    return {"ok": True}


@router.get("/dev/pay/{job_id}")
async def dev_pay(job_id: str):
    """Simulated payment, only when no Creem key is configured."""
    job = jobs.get(job_id)
    if creem.mode() != "off" or not job:
        raise HTTPException(404)
    if job["status"] == "awaiting_payment":
        orders.start_job(job, method="dev_simulated")
    return RedirectResponse(_studio(job["scene"]["scene_id"], f"job={job_id}"))


@router.get("/dev/pay-training/{scene_id}")
async def dev_pay_training(scene_id: str, part: str = "compute", account: str | None = None):
    """Simulated training payment, only when no Creem key is configured."""
    if creem.mode() != "off" or scene_id not in scenes:
        raise HTTPException(404)
    orders.unlock_training(scene_id, part, account, "dev_simulated", "dev_simulated", _training_due(scenes[scene_id], part))
    return RedirectResponse(_training_return(scene_id, part))
