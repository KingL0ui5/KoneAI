"""Creem: products, hosted checkout, and three independent proofs of payment (redirect signature, checkout lookup,
webhook signature). Prices are integers in cents; Creem sells in EUR or USD."""

from __future__ import annotations

import hashlib
import hmac
import os
from urllib.parse import parse_qsl

import httpx

CATALOG = {
    "robot_pack": {
        "name": "Robot Pack", "price": 4900, "currency": "EUR", "billing_type": "onetime",
        "description": "Your robot, proven in a virtual copy of your packing station: parts list with sourced supplier links, "
                       "build steps, the robot model for your arm lengths and the simulation test report for your items.",
    },
    "retrain_credits_3": {
        "name": "Layout change credits (3)", "price": 2900, "currency": "EUR", "billing_type": "onetime",
        "description": "Three credits. Each one re-tests your robot on a changed item list or layout and issues an updated Robot Pack.",
        "credits": 3,
    },
    "protocol_pack": {
        "name": "Protocol Pack", "price": 1900, "currency": "EUR", "billing_type": "onetime",
        "description": "Your qPCR protocol as a robot-ready pipetting plan: every transfer and well, the hardware shortlist with "
                       "specifications read from the makers' pages, and the source and quote behind each number.",
    },
    # Training is sold in two parts. Both amounts are calculated per checkout in jobs/pricing.py and sent as
    # ``custom_price``; the prices here are only what the product shows in the Creem store.
    "training": {
        "name": "Training run", "price": 1800, "currency": "EUR", "billing_type": "onetime",
        "description": "Compute fee: covers the GPU time of the practice runs for one packing station.",
    },
    "training_result": {
        "name": "Training result", "price": 500, "currency": "EUR", "billing_type": "onetime",
        "description": "Result fee: charged only when your robot passes its simulation test report on your layout, "
                       "by how far above the pass marks it scores. Unlocks watching your robot run it live.",
    },
}


def key() -> str:
    return os.environ.get("CREEM_API_KEY", "")


def mode() -> str:
    return "off" if not key() else "test" if key().startswith("creem_test_") else "live"


def _base() -> str:
    return "https://test-api.creem.io" if mode() == "test" else "https://api.creem.io"


async def _call(method: str, path: str, **kw) -> dict:
    async with httpx.AsyncClient(timeout=25) as c:
        r = await c.request(method, _base() + path, headers={"x-api-key": key()}, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"Creem {method} {path}: {r.status_code} {r.text[:300]}")
    return r.json()


async def ensure_products() -> dict[str, str]:
    """Find our products in the store by name, creating any that are missing. Returns {catalog key: product id}."""
    existing = {p["name"]: p for p in (await _call("GET", "/v1/products/search", params={"page_number": 1, "page_size": 100})).get("items", [])
                if p.get("status", "active") == "active"}
    ids = {}
    for k, spec in CATALOG.items():
        p = existing.get(spec["name"])
        if p is None or p.get("price") != spec["price"] or p.get("currency") != spec["currency"]:
            p = await _call("POST", "/v1/products", json={
                "name": spec["name"], "description": spec["description"], "price": spec["price"], "currency": spec["currency"],
                "billing_type": spec["billing_type"], "tax_mode": "inclusive",
                "tax_category": "digital-goods-service"})
        ids[k] = p["id"]
    return ids


async def create_checkout(product_id: str, request_id: str, success_url: str, metadata: dict,
                          custom_price: int | None = None) -> dict:
    """``custom_price`` (cents, one-time products only, at least 100) replaces the product's price for this checkout."""
    body = {"product_id": product_id, "request_id": request_id, "success_url": success_url, "metadata": metadata}
    if custom_price is not None:
        body["custom_price"] = custom_price
    return await _call("POST", "/v1/checkouts", json=body)


async def get_checkout(checkout_id: str) -> dict:
    return await _call("GET", "/v1/checkouts", params={"checkout_id": checkout_id})


def verify_redirect(query_string: str) -> bool:
    """Creem signs the success redirect: sha256 of 'k=v|k=v|...|salt=<api key>' in URL order, empty values skipped."""
    signature, parts = "", []
    for k, v in parse_qsl(query_string, keep_blank_values=False):
        if k == "signature":
            signature = v
        elif v not in ("", "null"):
            parts.append(f"{k}={v}")
    parts.append(f"salt={key()}")
    return hmac.compare_digest(signature, hashlib.sha256("|".join(parts).encode()).hexdigest())


def verify_webhook(raw: bytes, signature: str) -> bool:
    secret = os.environ.get("CREEM_WEBHOOK_SECRET", "")
    return bool(secret) and hmac.compare_digest(hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest(), signature)
