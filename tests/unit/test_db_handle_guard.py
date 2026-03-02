"""Unit tests for PR-Q: DB handle path-guard in trade_log._get_storage_db."""

from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

# Import the module under test so we can mutate and call its globals
import dashboard_api.routes.trade_log as trade_log_module


def test_db_instance_created_on_first_call(tmp_path):
    path = str(tmp_path / "a.db")
    config = MagicMock()
    config.storage.sqlite_path = path

    with patch.object(trade_log_module, "load_config", return_value=config):
        trade_log_module._db_instance = None
        trade_log_module._db_configured_path = None

        db1 = trade_log_module._get_storage_db()
        db2 = trade_log_module._get_storage_db()

    assert db1 is db2


def test_db_instance_recreated_on_path_change(tmp_path):
    path_a = str(tmp_path / "a.db")
    path_b = str(tmp_path / "b.db")
    config_a = MagicMock()
    config_a.storage.sqlite_path = path_a
    config_b = MagicMock()
    config_b.storage.sqlite_path = path_b

    with patch.object(trade_log_module, "load_config", return_value=config_a):
        trade_log_module._db_instance = None
        trade_log_module._db_configured_path = None
        instance_a = trade_log_module._get_storage_db()

    with patch.object(trade_log_module, "load_config", return_value=config_b):
        trade_log_module._db_configured_path = path_a
        trade_log_module._db_instance = instance_a
        result = trade_log_module._get_storage_db()

    assert result is not instance_a


def test_db_instance_reset_between_tests(tmp_path):
    path = str(tmp_path / "reset.db")
    config = MagicMock()
    config.storage.sqlite_path = path

    trade_log_module._db_instance = None
    trade_log_module._db_configured_path = None

    with patch.object(trade_log_module, "load_config", return_value=config):
        instance = trade_log_module._get_storage_db()

    assert instance is not None
