"""Expected errors were captured from the Phase 1 JSON Schema validator.

The fixtures contain synthetic inputs only and need no jsonschema dependency.
"""
import copy
import json
from pathlib import Path

import pytest

from backend.services.schema_validation import SchemaAdapter

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "tests/fixtures/schema_validation_cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name,index", [(name, index) for name, entry in CASES.items() for index in range(len(entry["cases"]))])
def test_validation_acceptance_paths_keywords_and_messages_match_baseline(name, index):
    entry = CASES[name]
    case = entry["cases"][index]
    value = copy.deepcopy(entry["base"])
    if case["path"]:
        cursor = value
        for part in case["path"][:-1]: cursor = cursor[part]
        cursor[case["path"][-1]] = copy.deepcopy(case["value"])
    else:
        value = copy.deepcopy(case["value"])
    original = copy.deepcopy(value)
    schema = json.loads((ROOT / "pipeline/schemas" / f"{name}.schema.json").read_text(encoding="utf-8"))
    errors = SchemaAdapter(schema, formats=not name.startswith("application_")).errors(value)
    actual = [list(errors[0].absolute_path), errors[0].validator, errors[0].message] if errors else None
    assert actual == case["error"]
    assert value == original


def test_nullable_integers_keep_json_schema_numeric_semantics():
    adapter = SchemaAdapter({"type": ["integer", "null"], "minimum": 1, "maximum": 20})
    for value in [None, 1, 1.0, 20]: assert not adapter.errors(value)
    for value in [True, False, "1", 1.5, 0, 21]: assert adapter.errors(value)


def test_unrecognized_schema_keywords_fail_closed():
    with pytest.raises(ValueError, match="Unsupported schema keywords"):
        SchemaAdapter({"type": "object", "oneOf": []})


def test_date_format_and_unchecked_uri_format_preserve_locked_contract():
    date = SchemaAdapter({"type": "string", "format": "date"}, formats=True)
    assert not date.errors('2026-10-13')
    assert date.errors('2026-02-30')[0].message == "'2026-02-30' is not a 'date'"
    assert not SchemaAdapter({"type": "string", "format": "uri"}, formats=True).errors('not a URI')
