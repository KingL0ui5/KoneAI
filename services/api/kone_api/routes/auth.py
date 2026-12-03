"""Email + password accounts. A person who signs up keeps the anonymous account id their browser already uses
(`acct_...`, see routes/billing.py), so credits bought before signing up stay with them."""

from __future__ import annotations

import re
import secrets
import threading
import time

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from kone_api import auth
from kone_api.store import now, save, store

router = APIRouter(prefix="/api/auth")

EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
ACCOUNT_ID = re.compile(r"acct_[A-Za-z0-9-]{6,40}")
MAX_FAILURES, WINDOW = 5, 300  # failed logins per email, per this many seconds
_failures: dict[str, list[float]] = {}  # email -> times of recent failed logins (in memory: a restart clears it)
_lock = threading.Lock()  # the routes are sync (scrypt would block the event loop), so they run on worker threads
_DUMMY = auth.hash_password(secrets.token_hex(16))  # checked when the email is unknown, so both cases take as long


class Signup(BaseModel):
    email: str
    password: str
    account_id: str | None = None


class Login(BaseModel):
    email: str
    password: str


def _session(email: str, account_id: str) -> dict:
    return {"token": auth.make_token(account_id), "account": {"account_id": account_id, "email": email}}


def current_account(authorization: str | None = Header(None)) -> dict:
    """Dependency for routes that need a signed-in person: {"account_id", "email"} or 401."""
    scheme, _, token = (authorization or "").partition(" ")
    account_id = auth.read_token(token.strip()) if scheme.lower() == "bearer" else None
    email = next((e for e, u in list(store["users"].items()) if u["account_id"] == account_id), None) if account_id else None
    if not email:
        raise HTTPException(401, "Not signed in.")
    return {"account_id": account_id, "email": email}


@router.post("/signup")
def signup(body: Signup):
    email = body.email.strip().lower()
    if len(email) > 254 or not EMAIL.fullmatch(email):
        raise HTTPException(422, "Enter a valid email address.")
    if not 8 <= len(body.password) <= 200:
        raise HTTPException(422, "Use a password of at least 8 characters.")
    if email in store["users"]:
        raise HTTPException(409, "An account with this email already exists.")
    salt, hashed = auth.hash_password(body.password)
    with _lock:
        if email in store["users"]:  # someone signed up with it while we were hashing
            raise HTTPException(409, "An account with this email already exists.")
        account_id = body.account_id or ""
        if not ACCOUNT_ID.fullmatch(account_id) or any(u["account_id"] == account_id for u in store["users"].values()):
            account_id = f"acct_{secrets.token_hex(6)}"
        store["users"][email] = {"account_id": account_id, "salt": salt, "hash": hashed, "created_at": now()}
        save()
    return _session(email, account_id)


@router.post("/login")
def login(body: Login):
    email, t = body.email.strip().lower()[:254], time.time()
    with _lock:
        if len(_failures) > 10_000:  # drop emails whose window has passed, so the table cannot grow without limit
            for key in [k for k, times in _failures.items() if times[-1] <= t - WINDOW]:
                del _failures[key]
        recent = [x for x in _failures.get(email, []) if x > t - WINDOW]
        if len(recent) >= MAX_FAILURES:
            raise HTTPException(429, "Too many attempts. Try again in a few minutes.")
    user = store["users"].get(email)
    salt, hashed = (user["salt"], user["hash"]) if user else _DUMMY
    ok = auth.check_password(body.password[:201], salt, hashed) and user is not None
    with _lock:
        if ok:
            _failures.pop(email, None)
        else:
            _failures[email] = [x for x in _failures.get(email, []) if x > t - WINDOW] + [t]
    if not ok:
        raise HTTPException(401, "Wrong email or password.")
    return _session(email, user["account_id"])


@router.get("/me")
def me(account: dict = Depends(current_account)):
    return account


@router.post("/logout")
def logout():
    """Tokens are stateless, so there is nothing to revoke: the client signs out by forgetting its token. This
    route exists so the client has one call to make (and a place to add revocation later)."""
    return {"ok": True}
