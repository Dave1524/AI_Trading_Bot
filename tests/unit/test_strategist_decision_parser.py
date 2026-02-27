"""Unit tests for strategist.decision_parser."""

import pytest
from strategist.decision_parser import parse_decisions


class TestParseDecisions:
    def test_valid_json_array(self):
        text = '[{"parameter_path": "risk.min_confidence_threshold", "old_value": "0.58", "new_value": "0.62", "reason": "test"}]'
        result = parse_decisions(text)
        assert len(result) == 1
        assert result[0].parameter_path == "risk.min_confidence_threshold"
        assert result[0].new_value == "0.62"

    def test_markdown_code_block(self):
        text = '```json\n[{"parameter_path": "x.y", "new_value": "1"}]\n```'
        result = parse_decisions(text)
        assert len(result) == 1

    def test_single_object(self):
        text = '{"parameter_path": "x.y", "new_value": "1", "reason": "test"}'
        result = parse_decisions(text)
        assert len(result) == 1

    def test_max_three_decisions(self):
        items = [{"parameter_path": f"x.{i}", "new_value": str(i)} for i in range(5)]
        import json
        text = json.dumps(items)
        result = parse_decisions(text)
        assert len(result) == 3

    def test_empty_array(self):
        result = parse_decisions("[]")
        assert len(result) == 0

    def test_invalid_json(self):
        result = parse_decisions("not json at all")
        assert len(result) == 0

    def test_missing_parameter_path(self):
        text = '[{"new_value": "1"}]'
        result = parse_decisions(text)
        assert len(result) == 0

    def test_missing_new_value(self):
        text = '[{"parameter_path": "x.y"}]'
        result = parse_decisions(text)
        assert len(result) == 0

    def test_extra_text_around_json(self):
        text = 'Here are my recommendations:\n[{"parameter_path": "x.y", "new_value": "1"}]\nThank you.'
        result = parse_decisions(text)
        assert len(result) == 1
