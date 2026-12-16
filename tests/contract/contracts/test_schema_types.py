"""Independent boundary checks for the selected Pydantic-source route."""
import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError
import pytest

PRODUCT = Path(__file__).resolve().parents[3]
from tests.fixtures.contracts import probe as PROBE

FIXTURES = json.loads((PRODUCT / "tests/fixtures/contracts/strict_schema_vectors.json").read_text())["cases"]


def _validate(value):
    return PROBE.ProbeContract.model_validate_json(json.dumps(value), strict=True)


@pytest.mark.parametrize("case", FIXTURES, ids=lambda c: c["case_suffix"])
def test_fixed_business_inputs_on_selected_source(case):
    schema = PROBE.export_schema()
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    if case["expected"] == "accept":
        assert _validate(case["input"]).model_dump(mode="json") == case["input"]
        assert validator.is_valid(case["input"])
    else:
        with pytest.raises(ValidationError):
            _validate(case["input"])
        assert not validator.is_valid(case["input"])


def test_both_json_schema_modes_match_and_omit_missing_only():
    assert PROBE.export_schema("validation") == PROBE.export_schema("serialization")
    value = FIXTURES[0]["input"]
    assert "note" not in _validate(value).model_dump(mode="json")
    assert _validate(value).model_dump(mode="json")["evidence"] is None
    with pytest.raises(ValidationError):
        _validate({**value, "note": None})
    without_evidence = {k: v for k, v in value.items() if k != "evidence"}
    with pytest.raises(ValidationError):
        _validate(without_evidence)


@pytest.mark.parametrize("bad", ["1e2", "NaN", "Infinity", "00.10", "+1", 1.0])
def test_decimal_is_an_exact_string_and_never_coerced(bad):
    with pytest.raises(ValidationError):
        _validate({**FIXTURES[0]["input"], "amount": bad})


@pytest.mark.parametrize("bad", [True, "1", 0, 1.5, 9007199254740992])
def test_version_is_positive_strict_and_javascript_safe(bad):
    with pytest.raises(ValidationError):
        _validate({**FIXTURES[0]["input"], "version": bad})


@pytest.mark.parametrize("bad", ["2026-02-30", "2026-9-30", "2026-09-30T00:00:00Z", 0])
def test_date_format_and_calendar_are_both_enforced(bad):
    value = {**FIXTURES[4]["input"], "operation": {**FIXTURES[4]["input"]["operation"], "day": bad}}
    with pytest.raises(ValidationError):
        _validate(value)


def test_old_consumer_does_not_silently_accept_a_new_enum():
    with pytest.raises(ValidationError):
        _validate({**FIXTURES[0]["input"], "kind": "ratio"})


@pytest.mark.parametrize("ending", ["\n", "\r", "\u2028", "\u2029"])
@pytest.mark.parametrize("field,value", [("probe_id", "a"), ("amount", "1")])
def test_pattern_end_anchor_cannot_hide_a_line_separator(field, value, ending):
    invalid = {**FIXTURES[0]["input"], field: value + ending}
    with pytest.raises(ValidationError):
        _validate(invalid)
    assert not Draft202012Validator(PROBE.export_schema(), format_checker=FormatChecker()).is_valid(invalid)
