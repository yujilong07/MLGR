"""Protections from the security review: request and image size limits, quotas, stream-only
tokens, per-account login lockout, the real client address, security headers and CORS."""
import io
import json

import pytest
from PIL import Image

from app import security
from app.routes import reports as reports_routes
from app.services import image_store, login_guard
from tests.conftest import make_png


# ── images ───────────────────────────────────────────────────────────────────

def test_decompression_bomb_is_refused_before_decoding(client, auth_headers, report_id):
    buf = io.BytesIO()
    Image.new("1", (11000, 11000)).save(buf, "PNG")  # tiny file, ~1 GB once decoded
    response = client.post(f"/reports/{report_id}/images", headers=auth_headers,
                           data={"caption": "c", "section_path": "0"},
                           files={"file": ("bomb.png", buf.getvalue(), "image/png")})
    assert response.status_code == 413
    assert "пікселях" in response.json()["detail"]


def test_images_per_report_are_limited(client, auth_headers, report_id, monkeypatch):
    monkeypatch.setattr(image_store, "MAX_IMAGES_PER_REPORT", 1)
    upload = lambda: client.post(f"/reports/{report_id}/images", headers=auth_headers,  # noqa: E731
                                 data={"caption": "c", "section_path": "0"},
                                 files={"file": ("a.png", make_png(), "image/png")})
    assert upload().status_code == 201
    assert upload().status_code == 409


def test_image_storage_per_user_is_limited(client, auth_headers, report_id, monkeypatch):
    monkeypatch.setattr(image_store, "MAX_IMAGE_BYTES_PER_USER", 10)
    upload = lambda: client.post("/upload/image", headers=auth_headers,  # noqa: E731
                                 data={"report_id": report_id, "section_path": "0"},
                                 files={"file": ("a.png", make_png(), "image/png")})
    assert upload().status_code == 200
    assert upload().status_code == 409


# ── request and field sizes ──────────────────────────────────────────────────

def test_oversized_body_is_refused(client, auth_headers, report_id):
    body = json.dumps({"goal": "x" * (security.MAX_BODY_BYTES + 10)})
    response = client.patch(f"/reports/{report_id}", headers={**auth_headers, "Content-Type": "application/json"},
                            content=body)
    assert response.status_code == 413


def test_oversized_body_without_content_length_is_refused(client, auth_headers, report_id):
    chunk = b"x" * 1024 * 1024

    def stream():
        yield b'{"goal": "'
        for _ in range(security.MAX_BODY_BYTES // len(chunk) + 2):
            yield chunk
        yield b'"}'

    response = client.patch(f"/reports/{report_id}", headers={**auth_headers, "Content-Type": "application/json"},
                            content=stream())
    assert response.status_code == 413


def test_field_limits(client, auth_headers, report_id):
    assert client.patch(f"/reports/{report_id}", headers=auth_headers, json={"title": "x" * 501}).status_code == 422
    huge = [{"title": "Р", "text": "т" * 1_000_000} for _ in range(4)]
    response = client.patch(f"/reports/{report_id}", headers=auth_headers, json={"sections": huge})
    # 4M characters of Cyrillic are ~8 MB of JSON: refused either by size or by the field limit
    assert response.status_code in (413, 422)
    assert client.patch(f"/reports/{report_id}", headers=auth_headers,
                        json={"sections": [{"title": "R", "text": "t" * 3_100_000}]}).status_code == 422


def test_reports_per_user_are_limited(client, auth_headers, report_id, monkeypatch):
    monkeypatch.setattr(reports_routes, "MAX_REPORTS_PER_USER", 1)
    payload = {"title": "T", "discipline": "D", "teacher": "T", "group": "G"}
    assert client.post("/reports", headers=auth_headers, json=payload).status_code == 409


# ── tokens ───────────────────────────────────────────────────────────────────

def test_stream_token_only_opens_streams(client, auth_headers, auth_token, stream_token, report_id):
    assert client.get("/reports", headers={"Authorization": f"Bearer {stream_token}"}).status_code == 401
    # the session token is no longer accepted in a URL
    assert client.get(f"/reports/{report_id}/stream-conclusion?token={auth_token}").status_code == 401
    assert client.post("/auth/stream-token").status_code == 401


# ── login ────────────────────────────────────────────────────────────────────

def test_login_is_locked_after_repeated_failures(client, auth_token, fake_redis, monkeypatch):
    monkeypatch.setattr(login_guard, "MAX_FAILURES", 3)
    wrong = {"email": "test@example.com", "password": "wrong-password"}
    assert [client.post("/auth/login", json=wrong).status_code for _ in range(3)] == [401, 401, 401]
    # even the right password waits now: the guesser cannot tell when it found it
    right = {"email": "TEST@example.com", "password": "password123"}
    assert client.post("/auth/login", json=right).status_code == 429
    fake_redis.delete("loginfail:test@example.com")
    assert client.post("/auth/login", json=right).status_code == 200


def test_successful_login_resets_the_counter(client, auth_token, fake_redis, monkeypatch):
    monkeypatch.setattr(login_guard, "MAX_FAILURES", 3)
    wrong = {"email": "test@example.com", "password": "wrong-password"}
    right = {"email": "test@example.com", "password": "password123"}
    client.post("/auth/login", json=wrong)
    client.post("/auth/login", json=wrong)
    assert client.post("/auth/login", json=right).status_code == 200
    assert fake_redis.get("loginfail:test@example.com") is None


def test_oversized_password_is_rejected_cleanly(client):
    response = client.post("/auth/register", json={"email": "a@gmail.com", "password": "x" * 200})
    assert response.status_code == 422


# ── client address ───────────────────────────────────────────────────────────

class _Req:
    def __init__(self, headers, host="10.0.0.1"):
        from starlette.datastructures import Headers
        self.headers = Headers(headers)
        self.client = type("C", (), {"host": host})()


def test_client_ip_comes_from_the_trusted_header(monkeypatch):
    monkeypatch.setattr(security, "CLIENT_IP_HEADER", "True-Client-IP")
    assert security.client_ip(_Req({"true-client-ip": "203.0.113.7", "x-forwarded-for": "1.1.1.1"})) == "203.0.113.7"
    assert security.client_ip(_Req({})) == "10.0.0.1"
    monkeypatch.setattr(security, "CLIENT_IP_HEADER", "")
    assert security.client_ip(_Req({"true-client-ip": "203.0.113.7"})) == "10.0.0.1"


def test_mask_email():
    assert security.mask_email("ivan.petrenko@gmail.com") == "iv***@gmail.com"
    assert security.mask_email("my secret password") == "my***"
    assert security.mask_email("") == ""


# ── headers and CORS ─────────────────────────────────────────────────────────

def test_security_headers(client):
    response = client.get("/health")
    csp = response.headers["content-security-policy"]
    assert "script-src 'self' https://cdnjs.cloudflare.com" in csp and "'unsafe-inline'" not in csp.split("style-src")[0]
    assert "frame-ancestors 'none'" in csp
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "strict-transport-security" not in response.headers  # plain HTTP
    from fastapi.testclient import TestClient
    from app.main import app
    https = TestClient(app, base_url="https://testserver").get("/health")
    assert https.headers["strict-transport-security"].startswith("max-age=")


@pytest.mark.parametrize("origin, allowed", [("http://localhost:3000", True), ("https://evil.example", False)])
def test_cors_only_for_known_origins(client, origin, allowed):
    response = client.options("/reports", headers={"Origin": origin, "Access-Control-Request-Method": "GET"})
    assert (response.headers.get("access-control-allow-origin") == origin) is allowed


def test_failed_login_does_not_log_what_was_typed(client, capsys):
    client.post("/auth/login", json={"email": "my secret password", "password": "x"})
    assert "my secret password" not in capsys.readouterr().out
