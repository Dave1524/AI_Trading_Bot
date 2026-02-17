"""Unit tests for utils (time, logging)."""

import json
import logging
import time
import pytest

from utils.time import now_timestamp, elapsed_ms, sleep_until_next_cycle
from utils.logging import setup_logging, JsonFormatter, ConsoleFormatter


class TestTimeUtils:
    def test_now_timestamp(self):
        before = time.time()
        ts = now_timestamp()
        after = time.time()
        assert before <= ts <= after

    def test_elapsed_ms(self):
        start = time.time()
        time.sleep(0.01)
        ms = elapsed_ms(start)
        assert ms >= 10

    def test_sleep_until_next_cycle_no_sleep_when_exceeded(self):
        # If cycle already exceeded interval, should return immediately
        start = time.time() - 10  # 10 seconds ago
        before = time.time()
        sleep_until_next_cycle(1.0, start)
        after = time.time()
        assert (after - before) < 0.1

    def test_sleep_until_next_cycle_sleeps(self):
        start = time.time()
        sleep_until_next_cycle(0.05, start)
        elapsed = time.time() - start
        assert elapsed >= 0.04  # Allow small tolerance


class TestLogging:
    def test_setup_json_logging(self):
        logger = setup_logging(level="DEBUG", log_format="json")
        assert logger.name == "polyscalper"
        assert logger.level == logging.DEBUG
        assert len(logger.handlers) == 1
        assert isinstance(logger.handlers[0].formatter, JsonFormatter)

    def test_setup_console_logging(self):
        logger = setup_logging(level="WARNING", log_format="console")
        assert logger.level == logging.WARNING
        assert isinstance(logger.handlers[0].formatter, ConsoleFormatter)

    def test_json_formatter_output(self):
        formatter = JsonFormatter()
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=0,
            msg="hello %s", args=("world",), exc_info=None,
        )
        output = formatter.format(record)
        data = json.loads(output)
        assert data["message"] == "hello world"
        assert data["level"] == "INFO"
        assert "timestamp" in data

    def test_json_formatter_with_exception(self):
        formatter = JsonFormatter()
        try:
            raise ValueError("test error")
        except ValueError:
            import sys
            exc_info = sys.exc_info()

        record = logging.LogRecord(
            name="test", level=logging.ERROR, pathname="", lineno=0,
            msg="error", args=(), exc_info=exc_info,
        )
        output = formatter.format(record)
        data = json.loads(output)
        assert "exception" in data

    def test_setup_logging_with_agent_name(self):
        logger = setup_logging(level="INFO", log_format="json", agent_name="ta_agent")
        assert logger.name == "polyscalper"

    def test_no_duplicate_handlers(self):
        setup_logging()
        setup_logging()
        logger = logging.getLogger("polyscalper")
        assert len(logger.handlers) == 1

    def test_agent_name_record_factory(self):
        """Verify agent_name record factory attaches 'agent' attribute to log records."""
        old_factory = logging.getLogRecordFactory()
        try:
            setup_logging(level="INFO", log_format="json", agent_name="test_agent")
            record = logging.getLogRecordFactory()(
                "test", logging.INFO, "", 0, "msg", (), None
            )
            assert hasattr(record, "agent")
            assert record.agent == "test_agent"
        finally:
            logging.setLogRecordFactory(old_factory)
