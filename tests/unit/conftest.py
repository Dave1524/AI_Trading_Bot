"""Shared unit-test fixtures — pytest auto-discovers this file."""

import pytest


@pytest.fixture(autouse=True)
def _bypass_jwt(request):
    """Override jwt_required on main.app so route tests don't need auth tokens.

    Skipped for tests in test_dashboard_auth.py, which test the real JWT flow
    using their own FastAPI app instance.
    """
    if "test_dashboard_auth" in request.fspath.basename:
        yield
        return

    try:
        from dashboard_api.auth import jwt_required
        from dashboard_api.main import app

        app.dependency_overrides[jwt_required] = lambda: {"sub": "test"}
        yield
        app.dependency_overrides.pop(jwt_required, None)
    except Exception:
        yield
