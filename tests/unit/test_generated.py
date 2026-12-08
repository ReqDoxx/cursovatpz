"""Two reusable test templates consume the cases emitted by the real generator."""

import json
from pathlib import Path

import pytest

from taskflow.domain import normalize_title, validate_priority

DATA = json.loads(
    (Path(__file__).resolve().parents[2] / "test_design/generated_cases.json").read_text()
)
pytestmark = [pytest.mark.unit, pytest.mark.generated]


@pytest.mark.parametrize(
    "case", [c for c in DATA["cases"] if c["field"] == "title_length"], ids=lambda c: c["id"]
)
def test_generated_title(case):
    if case["expected_valid"]:
        assert normalize_title(case["input"]) == case["input"]
    else:
        with pytest.raises(ValueError):
            normalize_title(case["input"])


@pytest.mark.parametrize(
    "case", [c for c in DATA["cases"] if c["field"] == "priority"], ids=lambda c: c["id"]
)
def test_generated_priority(case):
    if case["expected_valid"]:
        assert validate_priority(case["input"]) == case["input"]
    else:
        with pytest.raises(ValueError):
            validate_priority(case["input"])
