"""Contrato de autenticação por access token em memória + refresh cookie."""

from __future__ import annotations

import pytest

from app.services import auth


async def test_login_sets_http_only_refresh_cookie_without_exposing_token(client):
    response = await client.post(
        "/api/auth/login",
        json={"email": "owner@example.com", "password": "strong-password"},
    )

    assert response.status_code == 200
    assert "refresh_token" not in response.json()
    cookie = response.headers["set-cookie"]
    assert "aurora.refresh_token=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert "Path=/api/auth" in cookie


async def test_refresh_rotates_cookie_and_rejects_reuse(client):
    login = await client.post(
        "/api/auth/login",
        json={"email": "owner@example.com", "password": "strong-password"},
    )
    old_token = client.cookies.get(auth.settings.auth_refresh_cookie_name)

    refreshed = await client.post("/api/auth/refresh")
    new_token = client.cookies.get(auth.settings.auth_refresh_cookie_name)

    assert login.status_code == 200
    assert refreshed.status_code == 200
    assert old_token
    assert new_token
    assert new_token != old_token
    assert "refresh_token" not in refreshed.json()

    client.cookies.set(auth.settings.auth_refresh_cookie_name, old_token, path="/api/auth")
    reused = await client.post("/api/auth/refresh")
    assert reused.status_code == 401


async def test_logout_revokes_and_clears_refresh_cookie(client):
    await client.post(
        "/api/auth/login",
        json={"email": "owner@example.com", "password": "strong-password"},
    )
    response = await client.post("/api/auth/logout")

    assert response.status_code == 204
    assert client.cookies.get(auth.settings.auth_refresh_cookie_name) is None


async def test_cookie_endpoints_reject_untrusted_browser_origin(client):
    response = await client.post(
        "/api/auth/login",
        json={"email": "owner@example.com", "password": "strong-password"},
        headers={"Origin": "https://evil.example"},
    )
    assert response.status_code == 403


def test_production_requires_strong_jwt_secret(monkeypatch):
    monkeypatch.setattr(auth.settings, "app_env", "production")
    monkeypatch.setattr(auth.settings, "auth_jwt_secret", "")
    with pytest.raises(RuntimeError, match="AUTH_JWT_SECRET"):
        auth.validate_auth_configuration()
