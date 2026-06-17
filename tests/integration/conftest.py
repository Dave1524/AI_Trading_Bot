"""Shared integration-test fixtures."""

import pytest


@pytest.fixture(autouse=True)
def _bypass_jwt():
    """Override jwt_required on main.app so integration tests don't need auth tokens."""
    try:
        from dashboard_api.auth import jwt_required
        from dashboard_api.main import app

        app.dependency_overrides[jwt_required] = lambda: {"sub": "test"}
        yield
        app.dependency_overrides.pop(jwt_required, None)
    except Exception:
        yield
