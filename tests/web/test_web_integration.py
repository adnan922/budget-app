from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth import AuthService
from app.main import create_app
from app.platform import Settings, get_db_session, get_settings


@pytest.mark.integration
def test_web_login_redirect_and_health_endpoints(
    db_session: Session,
    test_settings: Settings,
) -> None:
    AuthService(db_session, test_settings).create_user("webuser", "WebUserPass123!")

    app = create_app()
    app.dependency_overrides[get_db_session] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: test_settings

    client = TestClient(app, follow_redirects=False)

    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200
    assert client.get("/").status_code == 303
    assert client.get("/").headers["location"] == "/login"
    assert client.get("/manifest.webmanifest").status_code == 200
    assert client.get("/sw.js").status_code == 200

    # Login via HTML form with CSRF cookie
    login_get = client.get("/login")
    assert login_get.status_code == 200
    assert login_get.headers["X-Frame-Options"] == "DENY"
    csrf = client.cookies["budget_csrf"]

    login_post = client.post(
        "/login",
        data={"username": "webuser", "password": "WebUserPass123!", "csrf_token": csrf},
    )
    assert login_post.status_code == 303
    assert login_post.headers["location"] == "/"

    dash = client.get("/")
    assert dash.status_code == 200
    assert "Total Balance" in dash.text
    assert "Backup not set up" in dash.text


@pytest.mark.integration
def test_api_csrf_enforced_when_session_cookie_present_and_login_rate_limit(
    db_session: Session,
    test_settings: Settings,
) -> None:
    AuthService(db_session, test_settings).create_user("apiuser", "ApiUserPass123!")

    app = create_app()
    app.dependency_overrides[get_db_session] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: test_settings

    client = TestClient(app)

    # Wrong password repeated via JSON API must persist and trigger 429
    for _ in range(test_settings.login_rate_limit_max_attempts):
        r = client.post(
            "/api/v1/auth/login",
            json={"username": "apiuser", "password": "wrong-password-123"},
            headers={"X-Forwarded-For": "1.1.1.1, 198.51.100.10"},
        )
        assert r.status_code == 401
    blocked = client.post(
        "/api/v1/auth/login",
        json={"username": "apiuser", "password": "ApiUserPass123!"},
        headers={"X-Forwarded-For": "2.2.2.2, 198.51.100.10"},
    )
    assert blocked.status_code == 429

    # Fresh IP + fresh user for CSRF test
    AuthService(db_session, test_settings).create_user("csrfuser", "CsrfUserPass123!")
    ok = client.post(
        "/api/v1/auth/login",
        json={"username": "csrfuser", "password": "CsrfUserPass123!"},
        headers={"X-Forwarded-For": "198.51.100.20"},
    )
    assert ok.status_code == 200
    assert "budget_session" in client.cookies
    assert "budget_csrf" in client.cookies

    # POST without X-CSRF-Token header -> 403
    no_hdr = client.post("/api/v1/auth/logout")
    assert no_hdr.status_code == 403

    # POST with CSRF cookie removed but session cookie still present -> 403
    del client.cookies["budget_csrf"]
    no_cookie = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": "anything"})
    assert no_cookie.status_code == 403
