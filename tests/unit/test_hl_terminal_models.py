from dashboard_api.models.hl_terminal_models import HLEventLogEntry


def test_fix_event_log_entry_includes_symbol():
    entry = HLEventLogEntry(
        id="signal-BTC-test",
        timestamp=1000,
        symbol="BTC",
        kind="signal",
        level="info",
        title="LONG signal",
        detail="test_setup",
        status="ready",
    )
    assert entry.model_dump()["symbol"] == "BTC"
