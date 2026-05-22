"""Tests for dashboard_api.services.hl._safe — lock the coercion contract."""

from __future__ import annotations

import pytest

from dashboard_api.services.hl._safe import safe_float, safe_int, safe_json


class TestSafeFloat:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("3.14", 3.14),
            (3.14, 3.14),
            (0, 0.0),
            ("0", 0.0),
            ("-1.5", -1.5),
        ],
    )
    def test_parses_numeric(self, value: object, expected: float) -> None:
        assert safe_float(value) == expected

    @pytest.mark.parametrize("value", [None, "", "not-a-number", object()])
    def test_returns_none_on_invalid(self, value: object) -> None:
        assert safe_float(value) is None


class TestSafeInt:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("3.14", 3),
            ("3", 3),
            (3.9, 3),
            (-5, -5),
            ("0", 0),
        ],
    )
    def test_parses_numeric(self, value: object, expected: int) -> None:
        assert safe_int(value) == expected

    @pytest.mark.parametrize("value", [None, "", "not-a-number", object()])
    def test_returns_none_on_invalid(self, value: object) -> None:
        assert safe_int(value) is None


class TestSafeJson:
    def test_parses_valid_dict(self) -> None:
        assert safe_json('{"a": 1, "b": "two"}') == {"a": 1, "b": "two"}

    def test_returns_empty_dict_on_invalid_json(self) -> None:
        assert safe_json("not json") == {}

    def test_returns_empty_dict_on_none(self) -> None:
        assert safe_json(None) == {}

    def test_returns_empty_dict_on_empty_string(self) -> None:
        assert safe_json("") == {}

    def test_returns_empty_dict_on_non_dict_json(self) -> None:
        assert safe_json("[1, 2, 3]") == {}
        assert safe_json('"a string"') == {}
        assert safe_json("42") == {}
