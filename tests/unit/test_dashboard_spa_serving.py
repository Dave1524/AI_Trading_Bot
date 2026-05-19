import pytest
from fastapi.testclient import TestClient

from dashboard_api import main


pytestmark = pytest.mark.skipif(
    not (main._dist / "assets").exists(),
    reason="frontend dist/ not built — SPA serving is disabled",
)

client = TestClient(main.app)


def test_serves_built_asset():
    asset = next(path for path in (main._dist / "assets").iterdir() if path.is_file())

    response = client.get(f"/assets/{asset.name}")

    assert response.status_code == 200
    assert response.content


def test_missing_static_asset_returns_404():
    response = client.get("/tradingview/charting_library/charting_library.js")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


def test_spa_routes_still_serve_index():
    response = client.get("/charts")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "<!doctype html>" in response.text.lower()
