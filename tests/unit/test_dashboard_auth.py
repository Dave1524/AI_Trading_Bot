"""Unit tests for dashboard_api JWT authentication."""

from datetime import timedelta

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from dashboard_api.auth import create_access_token, jwt_required, verify_token
from dashboard_api.routes.auth import router as auth_router


@pytest.fixture(autouse=True)
def _set_env_vars(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-for-testing-only")
    monkeypatch.setenv("DASHBOARD_USERNAME", "admin")
    monkeypatch.setenv("DASHBOARD_PASSWORD", "password123")


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(auth_router, prefix="/api")

    @app.get("/api/protected", dependencies=[Depends(jwt_required)])
    def protected():
        return {"status": "ok"}

    return TestClient(app)


def test_create_and_verify_token_roundtrip():
    token = create_access_token({"sub": "admin"})
    payload = verify_token(token)
    assert payload["sub"] == "admin"


def test_verify_token_raises_on_tampered_token():
    from fastapi import HTTPException

    token = create_access_token({"sub": "admin"})
    tampered = token[:-3] + "xxx"
    with pytest.raises(HTTPException) as exc_info:
        verify_token(tampered)
    assert exc_info.value.status_code == 401


def test_verify_token_raises_on_expired_token():
    from fastapi import HTTPException

    token = create_access_token({"sub": "admin"}, expires_delta=timedelta(minutes=-1))
    with pytest.raises(HTTPException) as exc_info:
        verify_token(token)
    assert exc_info.value.status_code == 401


def test_login_returns_token_on_valid_credentials(client):
    response = client.post(
        "/api/auth/login",
        data={"username": "admin", "password": "password123"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"


def test_login_returns_401_on_wrong_password(client):
    response = client.post(
        "/api/auth/login",
        data={"username": "admin", "password": "wrong"},
    )
    assert response.status_code == 401


def test_login_returns_401_on_wrong_username(client):
    response = client.post(
        "/api/auth/login",
        data={"username": "hacker", "password": "password123"},
    )
    assert response.status_code == 401


def test_protected_route_returns_401_without_token(client):
    response = client.get("/api/protected")
    assert response.status_code == 401


def test_protected_route_returns_200_with_valid_token(client):
    token = create_access_token({"sub": "admin"})
    response = client.get(
        "/api/protected",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
