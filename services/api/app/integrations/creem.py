"""Creem test-mode checkout and webhook verification. Keys stay on the server."""

from __future__ import annotations

import hashlib
import hmac

import httpx

from app.config import is_real, settings


class CreemError(Exception):
    pass


def configured() -> bool:
    s = settings()
    return is_real(s.creem_api_key)


def webhook_configured() -> bool:
    return is_real(settings().creem_webhook_secret)


async def create_checkout(product_id: str, request_id: str, success_url: str, metadata: dict) -> dict:
    s = settings()
    if not is_real(product_id):
        raise CreemError("No Creem product id is set for this product")
    async with httpx.AsyncClient(timeout=30) as client:
        res = await client.post(
            f"{s.creem_api_url}/v1/checkouts",
            headers={"x-api-key": s.creem_api_key},
            json={"product_id": product_id, "request_id": request_id, "success_url": success_url, "metadata": metadata},
        )
    if res.status_code >= 400:
        raise CreemError(f"Creem returned {res.status_code}: {res.text[:200]}")
    return res.json()


async def get_checkout(checkout_id: str) -> dict:
    s = settings()
    async with httpx.AsyncClient(timeout=30) as client:
        res = await client.get(f"{s.creem_api_url}/v1/checkouts", params={"checkout_id": checkout_id}, headers={"x-api-key": s.creem_api_key})
    if res.status_code >= 400:
        raise CreemError(f"Creem returned {res.status_code}")
    return res.json()


def sign(payload: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()


def verify_webhook(payload: bytes, signature: str | None) -> bool:
    """Creem signs the raw request body with HMAC-SHA256 and sends the hex digest in `creem-signature`."""
    secret = settings().creem_webhook_secret
    return bool(signature) and is_real(secret) and hmac.compare_digest(sign(payload, secret), signature.strip())
