from dashboard_api import main


def test_cors_origins_default_to_permissive_local_mode(monkeypatch):
    monkeypatch.delenv("DASHBOARD_CORS_ORIGINS", raising=False)

    assert main._cors_origins_from_env() == ["*"]


def test_cors_origins_can_be_configured_from_env(monkeypatch):
    monkeypatch.setenv(
        "DASHBOARD_CORS_ORIGINS",
        "https://dashboard.example.com, http://localhost:5173",
    )

    assert main._cors_origins_from_env() == [
        "https://dashboard.example.com",
        "http://localhost:5173",
    ]
