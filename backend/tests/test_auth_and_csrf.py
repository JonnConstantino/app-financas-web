from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import TEST_ORIGIN, login_and_get_csrf


def test_session_reports_uninitialized_owner_before_cli_setup(client: TestClient) -> None:
    resp = client.get("/api/v1/auth/session")
    assert resp.status_code == 200
    body = resp.json()
    assert body["authenticated"] is False
    assert body["ownerInitialized"] is False
    assert body["owner"] is None


def test_login_requires_trusted_origin_and_sets_httponly_cookie(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    # Untrusted origin blocked
    bad_origin = client.post(
        "/api/v1/auth/login",
        json={"username": initialized_owner["username"], "password": initialized_owner["password"]},
        headers={"Origin": "https://evil.example"},
    )
    assert bad_origin.status_code == 403
    assert bad_origin.json()["code"] == "UNTRUSTED_ORIGIN"

    # Valid login
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": initialized_owner["username"], "password": initialized_owner["password"]},
        headers={"Origin": TEST_ORIGIN},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["authenticated"] is True
    assert body["owner"]["username"] == "jhonatan"
    assert body["owner"]["financialTimezone"] == "America/Sao_Paulo"
    assert body["dataset"]["protocolVersion"] == 1
    assert body["dataset"]["initialized"] is False
    assert body["dataset"]["currentCursor"] == "0"

    set_cookie_headers = resp.headers.get_list("set-cookie")
    session_cookie_header = next(h for h in set_cookie_headers if h.startswith("financas_session="))
    assert "HttpOnly" in session_cookie_header
    assert "SameSite=lax" in session_cookie_header


def test_csrf_enforced_on_web_mutations_and_profile_password_flow(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])

    # Mutation without CSRF header must fail with 403
    no_csrf = client.patch(
        "/api/v1/auth/profile",
        json={"displayName": "Novo Nome"},
        headers={"Origin": TEST_ORIGIN},
    )
    assert no_csrf.status_code == 403
    assert no_csrf.json()["code"] == "CSRF_VALIDATION_FAILED"

    # Valid mutation with CSRF + Origin succeeds
    ok_profile = client.patch(
        "/api/v1/auth/profile",
        json={"displayName": "Jhonatan C.", "financialTimezone": "America/Manaus"},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert ok_profile.status_code == 200
    assert ok_profile.json()["displayName"] == "Jhonatan C."
    assert ok_profile.json()["financialTimezone"] == "America/Manaus"

    # Invalid timezone rejected with 422
    bad_tz = client.patch(
        "/api/v1/auth/profile",
        json={"financialTimezone": "Mars/Olympus"},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert bad_tz.status_code == 422
    assert bad_tz.json()["code"] == "INVALID_TIMEZONE"

    # Change password
    pwd_resp = client.post(
        "/api/v1/auth/password",
        json={
            "currentPassword": initialized_owner["password"],
            "newPassword": "NovaSenhaAindaMaisForte2026!",
        },
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert pwd_resp.status_code == 200

    # Logout clears session
    logout_resp = client.post(
        "/api/v1/auth/logout",
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert logout_resp.status_code == 200

    sess_after = client.get("/api/v1/auth/session")
    assert sess_after.json()["authenticated"] is False

    # Old password fails, new password works
    old_try = client.post(
        "/api/v1/auth/login",
        json={"username": initialized_owner["username"], "password": initialized_owner["password"]},
        headers={"Origin": TEST_ORIGIN},
    )
    assert old_try.status_code == 401

    new_try = client.post(
        "/api/v1/auth/login",
        json={"username": initialized_owner["username"], "password": "NovaSenhaAindaMaisForte2026!"},
        headers={"Origin": TEST_ORIGIN},
    )
    assert new_try.status_code == 200


def test_login_rate_limiting_returns_429_structured_error(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    for _ in range(5):
        r = client.post(
            "/api/v1/auth/login",
            json={"username": initialized_owner["username"], "password": "wrong-password"},
            headers={"Origin": TEST_ORIGIN},
        )
        assert r.status_code == 401

    blocked = client.post(
        "/api/v1/auth/login",
        json={"username": initialized_owner["username"], "password": "wrong-password"},
        headers={"Origin": TEST_ORIGIN},
    )
    assert blocked.status_code == 429
    body = blocked.json()
    assert body["code"] == "RATE_LIMIT_EXCEEDED"
    assert body["requestId"].startswith("req_")
    assert "Retry-After" in blocked.headers


def test_login_rate_limiting_cannot_be_bypassed_by_spoofed_xff_leftmost_ip(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    # Reverse proxy (Caddy) appends the real LAN client IP as the rightmost hop
    for i in range(5):
        r = client.post(
            "/api/v1/auth/login",
            json={"username": initialized_owner["username"], "password": "wrong-password"},
            headers={"Origin": TEST_ORIGIN, "X-Forwarded-For": f"10.99.0.{i + 1}, 192.168.1.55"},
        )
        assert r.status_code == 401

    blocked = client.post(
        "/api/v1/auth/login",
        json={"username": initialized_owner["username"], "password": "wrong-password"},
        headers={"Origin": TEST_ORIGIN, "X-Forwarded-For": "10.99.0.250, 192.168.1.55"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "RATE_LIMIT_EXCEEDED"
