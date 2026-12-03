"""Email + password login: signup, adopting the anonymous account id, login, throttling and tokens."""

import json

import pytest
from fastapi.testclient import TestClient

from kone_api import auth, config, store
from kone_api.main import app
from kone_api.routes import auth as auth_routes

PASSWORD = "correct horse battery"


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "STORE_FILE", tmp_path / "store.json")  # never touch the real store
    monkeypatch.setitem(store.store, "users", {})
    monkeypatch.setitem(store.store, "auth", {})
    monkeypatch.setattr(config, "AUTH_SECRET", "")
    monkeypatch.setattr(auth_routes, "_failures", {})
    return TestClient(app)


def _signup(client, email="ada@example.com", password=PASSWORD, account_id=None):
    return client.post("/api/auth/signup", json={"email": email, "password": password, "account_id": account_id})


def _me(client, token):
    return client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})


def test_signup_returns_a_token_that_me_accepts(client):
    r = _signup(client, email="  Ada@Example.com ")
    assert r.status_code == 200
    body = r.json()
    assert body["account"]["email"] == "ada@example.com" and body["account"]["account_id"].startswith("acct_")
    assert set(body) == {"token", "account"} and set(body["account"]) == {"account_id", "email"}
    assert _me(client, body["token"]).json() == body["account"]
    assert client.post("/api/auth/logout").json() == {"ok": True}


def test_signup_adopts_an_anonymous_account_only_once(client):
    anon = "acct_1b9d6bcd-bbf"
    store.store["credits"][anon] = 3
    try:
        assert _signup(client, account_id=anon).json()["account"]["account_id"] == anon
        other = _signup(client, email="bob@example.com", account_id=anon).json()["account"]["account_id"]
        assert other != anon and auth_routes.ACCOUNT_ID.fullmatch(other) and len(other) == 17
        bad = _signup(client, email="eve@example.com", account_id="../etc").json()["account"]["account_id"]
        assert auth_routes.ACCOUNT_ID.fullmatch(bad)
        assert client.get("/api/credits", params={"account": anon}).json()["credits"] == 3
    finally:
        store.store["credits"].pop(anon, None)


def test_signup_rejects_duplicates_and_bad_input(client):
    assert _signup(client).status_code == 200
    r = _signup(client, email="ADA@example.com")
    assert r.status_code == 409 and r.json()["detail"] == "An account with this email already exists."
    for email in ("nope", "a@b", "a b@c.de", "a@@b.de", "a@b.", "x" * 250 + "@b.de"):
        r = _signup(client, email=email)
        assert r.status_code == 422 and r.json()["detail"] == "Enter a valid email address.", email
    for password in ("short", "x" * 201):
        r = _signup(client, email="new@example.com", password=password)
        assert r.status_code == 422 and r.json()["detail"] == "Use a password of at least 8 characters."


def test_login(client):
    account = _signup(client).json()["account"]
    r = client.post("/api/auth/login", json={"email": " ADA@example.com", "password": PASSWORD})
    assert r.status_code == 200 and r.json()["account"] == account
    assert _me(client, r.json()["token"]).json() == account
    wrong = client.post("/api/auth/login", json={"email": "ada@example.com", "password": "not the password"})
    unknown = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": PASSWORD})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Wrong email or password."}


def test_login_is_throttled_per_email(client, monkeypatch):
    _signup(client)
    _signup(client, email="bob@example.com")
    bad = {"email": "ada@example.com", "password": "not the password"}
    assert [client.post("/api/auth/login", json=bad).status_code for _ in range(6)] == [401] * 5 + [429]
    r = client.post("/api/auth/login", json={"email": "ada@example.com", "password": PASSWORD})  # even when right
    assert r.status_code == 429 and r.json()["detail"] == "Too many attempts. Try again in a few minutes."
    assert client.post("/api/auth/login", json={"email": "bob@example.com", "password": PASSWORD}).status_code == 200
    real = auth_routes.time.time
    monkeypatch.setattr(auth_routes.time, "time", lambda: real() + auth_routes.WINDOW + 1)  # the window passes
    assert client.post("/api/auth/login", json={"email": "ada@example.com", "password": PASSWORD}).status_code == 200


def test_a_success_clears_the_failure_count(client):
    _signup(client)
    for _ in range(2):
        for _ in range(4):
            assert client.post("/api/auth/login", json={"email": "ada@example.com", "password": "nope nope"}).status_code == 401
        assert client.post("/api/auth/login", json={"email": "ada@example.com", "password": PASSWORD}).status_code == 200


def test_bad_tokens_are_refused(client):
    body = _signup(client).json()
    account_id, token = body["account"]["account_id"], body["token"]
    encoded, expiry, signature = token.split(".")
    forged = auth.make_token("acct_someone-else").split(".")[0]
    candidates = [f"{encoded}.{int(expiry) + 1}.{signature}", f"{forged}.{expiry}.{signature}", token[:-1] + ("0" if token[-1] != "0" else "1"),
                  auth.make_token(account_id, ttl=-1), auth.make_token("acct_never-signed-up"), "", "a.b", "a.b.c"]
    for candidate in candidates:
        r = _me(client, candidate)
        assert r.status_code == 401 and r.json()["detail"] == "Not signed in.", candidate
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": token}).status_code == 401  # no "Bearer"
    assert auth.read_token("é.1.é") is None and auth.read_token(auth.make_token(account_id, ttl=60)) == account_id


def test_the_secret_and_users_persist_without_the_password(client, tmp_path):
    token = _signup(client).json()["token"]
    saved = json.loads((tmp_path / "store.json").read_text())
    user = saved["users"]["ada@example.com"]
    assert set(user) == {"account_id", "salt", "hash", "created_at"}
    assert len(user["salt"]) == 32 and len(user["hash"]) == 64 and PASSWORD not in json.dumps(saved)
    assert len(saved["auth"]["secret"]) == 64
    store.store["auth"].clear()  # a different secret (as after losing the store) invalidates old tokens
    assert _me(client, token).status_code == 401


def test_auth_secret_from_the_environment_wins(client, monkeypatch):
    monkeypatch.setattr(config, "AUTH_SECRET", "from-the-environment")
    token = _signup(client).json()["token"]
    assert _me(client, token).status_code == 200 and "secret" not in store.store["auth"]
    monkeypatch.setattr(config, "AUTH_SECRET", "another")
    assert _me(client, token).status_code == 401
