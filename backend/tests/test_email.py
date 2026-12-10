"""Password reset and address verification by e-mail (routes/auth.py, services/mailer.py,
services/email_tokens.py)."""
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlmodel import select

from app.models.user import EmailToken, User
from app.services import mailer


@pytest.fixture(name="letters")
def letters_fixture(monkeypatch):
    """E-mail on; letters are collected instead of sent: (to, kind, lang, token)."""
    sent = []
    monkeypatch.setattr(mailer.settings, "brevo_api_key", "test-key")
    monkeypatch.setattr(mailer.settings, "mail_from", "noreply@example.com")
    monkeypatch.setattr(mailer, "send", lambda to, kind, lang, token: sent.append((to, kind, lang, token)) or True)
    return sent


def register(client, email="ivan@example.com", password="password123", **extra):
    res = client.post("/auth/register", json={"email": email, "password": password, **extra})
    assert res.status_code == 201
    return res.json()


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


# ── without a mail provider ──────────────────────────────────────────────────

def test_without_provider_nothing_is_sent_and_the_user_is_told(client):
    data = register(client)
    assert data["user"]["email_verified"] is False
    res = client.post("/auth/password/forgot", json={"email": "ivan@example.com"})
    assert res.status_code == 503
    me = client.get("/auth/me", headers=bearer(data["access_token"])).json()
    assert me["mail_enabled"] is False and me["email_verified"] is False
    assert client.post("/auth/email/resend", json={}, headers=bearer(data["access_token"])).status_code == 503


# ── password reset ──────────────────────────────────────────────────────────

def test_forgot_answers_the_same_for_unknown_addresses(client, letters):
    register(client)
    letters.clear()
    known = client.post("/auth/password/forgot", json={"email": "Ivan@Example.com", "lang": "en"})
    unknown = client.post("/auth/password/forgot", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert [(to, kind, lang) for to, kind, lang, _ in letters] == [("ivan@example.com", "reset", "en")]


def test_reset_sets_the_password_verifies_and_ends_old_sessions(client, session, letters):
    old = register(client)["access_token"]
    client.post("/auth/password/forgot", json={"email": "ivan@example.com"})
    token = letters[-1][3]

    res = client.post("/auth/password/reset", json={"token": token, "password": "new-password-1"})
    assert res.status_code == 200
    data = res.json()
    assert data["user"]["email_verified"] is True
    # the old session is over, the new one works
    assert client.get("/auth/me", headers=bearer(old)).status_code == 401
    assert client.get("/auth/me", headers=bearer(data["access_token"])).status_code == 200
    # the new password logs in, the old one does not
    assert client.post("/auth/login", json={"email": "ivan@example.com", "password": "new-password-1"}).status_code == 200
    assert client.post("/auth/login", json={"email": "ivan@example.com", "password": "password123"}).status_code == 401
    # the link worked once
    again = client.post("/auth/password/reset", json={"token": token, "password": "another-pass"})
    assert again.status_code == 400
    assert session.exec(select(EmailToken)).all() == []


def test_reset_refuses_expired_unknown_and_short(client, session, letters):
    register(client)
    client.post("/auth/password/forgot", json={"email": "ivan@example.com"})
    token = letters[-1][3]
    assert client.post("/auth/password/reset", json={"token": token, "password": "short"}).status_code == 422
    assert client.post("/auth/password/reset", json={"token": "made-up", "password": "password-x"}).status_code == 400

    row = session.exec(select(EmailToken).where(EmailToken.purpose == "reset")).one()
    row.expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=1)
    session.add(row)
    session.commit()
    assert client.post("/auth/password/reset", json={"token": token, "password": "password-x"}).status_code == 400


def test_a_new_link_replaces_the_old_one(client, letters, monkeypatch):
    from app.routes import auth as auth_routes
    monkeypatch.setattr(auth_routes, "_first_in", lambda key, seconds: True)
    register(client)
    client.post("/auth/password/forgot", json={"email": "ivan@example.com"})
    client.post("/auth/password/forgot", json={"email": "ivan@example.com"})
    first, second = letters[-2][3], letters[-1][3]
    assert client.post("/auth/password/reset", json={"token": first, "password": "password-x"}).status_code == 400
    assert client.post("/auth/password/reset", json={"token": second, "password": "password-x"}).status_code == 200


def test_one_reset_letter_a_minute_per_account(client, letters, fake_redis):
    register(client)
    letters.clear()
    for _ in range(3):
        assert client.post("/auth/password/forgot", json={"email": "ivan@example.com"}).status_code == 202
    assert len(letters) == 1


def test_reset_unlocks_a_locked_login(client, letters, fake_redis):
    register(client)
    for _ in range(10):
        client.post("/auth/login", json={"email": "ivan@example.com", "password": "wrong-pass"})
    assert client.post("/auth/login", json={"email": "ivan@example.com", "password": "password123"}).status_code == 429
    client.post("/auth/password/forgot", json={"email": "ivan@example.com"})
    client.post("/auth/password/reset", json={"token": letters[-1][3], "password": "password-new"})
    assert client.post("/auth/login", json={"email": "ivan@example.com", "password": "password-new"}).status_code == 200


def test_a_verification_link_does_not_reset_the_password(client, letters):
    register(client)
    verify_token = letters[-1][3]
    assert letters[-1][1] == "verify"
    assert client.post("/auth/password/reset", json={"token": verify_token, "password": "password-x"}).status_code == 400


def test_stream_tokens_from_before_a_reset_are_refused(client, session, letters):
    old = register(client)["access_token"]
    stream = client.post("/auth/stream-token", headers=bearer(old)).json()["token"]
    client.post("/auth/password/forgot", json={"email": "ivan@example.com"})
    client.post("/auth/password/reset", json={"token": letters[-1][3], "password": "password-x"})
    from app.services.auth_service import authenticate_token, STREAM_SCOPE
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        authenticate_token(stream, session, scope=STREAM_SCOPE)


def test_tokens_from_before_versions_still_work(client, session):
    from app.services.auth_service import create_access_token
    register(client)
    legacy = create_access_token({"email": "ivan@example.com"})   # no "v"
    assert client.get("/auth/me", headers=bearer(legacy)).status_code == 200


# ── address verification ────────────────────────────────────────────────────

def test_registration_sends_a_verification_letter_in_the_interface_language(client, letters):
    data = register(client, lang="it")
    assert [(to, kind, lang) for to, kind, lang, _ in letters] == [("ivan@example.com", "verify", "it")]
    token = letters[-1][3]
    assert client.post("/auth/email/verify", json={"token": token}).json() == {"email_verified": True}
    me = client.get("/auth/me", headers=bearer(data["access_token"])).json()
    assert me["email_verified"] is True and me["mail_enabled"] is True
    assert client.post("/auth/email/verify", json={"token": token}).status_code == 400
    # nothing more to send
    res = client.post("/auth/email/resend", json={}, headers=bearer(data["access_token"]))
    assert res.json() == {"email_verified": True, "sent": False}


def test_resend_replaces_the_link_and_waits_a_minute(client, letters, fake_redis, session):
    data = register(client)
    first = letters[-1][3]
    user = session.exec(select(User)).one()
    user.profile = {"language": "en"}
    session.add(user)
    session.commit()
    res = client.post("/auth/email/resend", json={}, headers=bearer(data["access_token"]))
    assert res.json() == {"email_verified": False, "sent": True}
    assert letters[-1][2] == "en"     # "Мої дані" language when the page did not say
    assert client.post("/auth/email/resend", json={}, headers=bearer(data["access_token"])).status_code == 429
    assert client.post("/auth/email/verify", json={"token": first}).status_code == 400
    assert client.post("/auth/email/verify", json={"token": letters[-1][3]}).status_code == 200


# ── the letters themselves ──────────────────────────────────────────────────

def test_send_posts_to_brevo(monkeypatch):
    monkeypatch.setattr(mailer.settings, "brevo_api_key", "key-1")
    monkeypatch.setattr(mailer.settings, "mail_from", "noreply@example.com")
    monkeypatch.setattr(mailer.settings, "public_url", "https://mlgr.example/")
    calls = []

    def post(url, json, timeout, headers):
        calls.append((url, json, headers))
        return httpx.Response(201, json={"messageId": "x"})

    monkeypatch.setattr(mailer.httpx, "post", post)
    assert mailer.send("ivan@example.com", "reset", "en", "TOKEN_1") is True
    url, payload, headers = calls[0]
    assert url == mailer.BREVO_URL and headers["api-key"] == "key-1"
    assert payload["to"] == [{"email": "ivan@example.com"}]
    assert payload["sender"]["email"] == "noreply@example.com"
    assert payload["subject"] == "Reset your MLGR password"
    assert "https://mlgr.example/auth.html#reset=TOKEN_1" in payload["textContent"]
    assert 'href="https://mlgr.example/auth.html#reset=TOKEN_1"' in payload["htmlContent"]


def test_send_never_raises(monkeypatch):
    monkeypatch.setattr(mailer.settings, "brevo_api_key", "key-1")
    monkeypatch.setattr(mailer.settings, "mail_from", "noreply@example.com")

    def down(*args, **kwargs):
        raise httpx.ConnectTimeout("timeout")

    monkeypatch.setattr(mailer.httpx, "post", down)
    assert mailer.send("ivan@example.com", "verify", "uk", "T") is False
    monkeypatch.setattr(mailer.httpx, "post", lambda *a, **k: httpx.Response(401, text="bad key"))
    assert mailer.send("ivan@example.com", "verify", "uk", "T") is False


def test_each_kind_of_letter_has_a_daily_share(monkeypatch, fake_redis):
    monkeypatch.setitem(mailer.DAILY, "verify", 2)
    assert [mailer.within_budget("verify") for _ in range(3)] == [True, True, False]
    assert mailer.within_budget("reset") is True


@pytest.mark.parametrize("lang", ["uk", "en", "it", "xx"])
def test_letters_exist_in_every_language(lang):
    for kind in ("reset", "verify"):
        subject, text, body = mailer.compose(kind, lang, "https://x/auth.html#k=<t>")
        assert subject and "https://x/auth.html#k=<t>" in text
        assert "#k=&lt;t&gt;" in body and "<t>" not in body
