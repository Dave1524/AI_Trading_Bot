"""Tests for Vercel configuration."""

import json
from pathlib import Path


def test_fix_vercel_spa_routing_fallback():
    """Verify vercel.json includes SPA routing fallback for React Router.

    The SPA must fallback to index.html for non-file routes so React Router
    can handle client-side navigation. Without this, /login, /charts, etc.
    return 404 instead of the app.
    """
    vercel_json_path = Path(__file__).parent.parent.parent / "vercel.json"

    with open(vercel_json_path) as f:
        config = json.load(f)

    # Must have a rewrites array
    assert "rewrites" in config, "vercel.json missing 'rewrites' key"
    rewrites = config["rewrites"]
    assert isinstance(rewrites, list), "rewrites must be an array"
    assert len(rewrites) > 0, "rewrites array is empty"

    # First rewrite should be the API proxy
    api_rewrite = rewrites[0]
    assert api_rewrite.get("source") == "/api/:path*", "First rewrite should proxy /api/*"
    assert api_rewrite.get("destination") == "http://138.201.88.30:8000/api/:path*"

    # Second rewrite must be the SPA fallback to index.html
    assert len(rewrites) >= 2, "Missing SPA fallback rewrite (should be 2+ rewrites)"
    spa_fallback = rewrites[1]
    assert spa_fallback.get("source") == "/(.*)", \
        f"SPA fallback source should be '/(.*)', got '{spa_fallback.get('source')}'"
    assert spa_fallback.get("destination") == "/index.html", \
        f"SPA fallback destination should be '/index.html', got '{spa_fallback.get('destination')}'"
