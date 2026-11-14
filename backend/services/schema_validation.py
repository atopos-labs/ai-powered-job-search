"""Pydantic validation for the checked-in configuration and agent JSON contracts.

The JSON files remain the source of truth. Error paths, keywords and copy retain
the existing JSON Schema contract; validated values are never coerced into state.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from pydantic import TypeAdapter, ValidationError
from pydantic_core import PydanticCustomError, core_schema as cs


@dataclass
class SchemaError:
    absolute_path: tuple
    validator: str
    validator_value: Any
    message: str


def _compile(schema: dict, formats: bool):
    supported = {"$schema", "$id", "title", "description", "type", "properties", "required",
                 "additionalProperties", "items", "enum", "minimum", "maximum", "pattern",
                 "minLength", "maxLength", "minItems", "maxItems", "minProperties", "format"}
    unknown = set(schema) - supported
    if unknown:
        raise ValueError(f"Unsupported schema keywords: {', '.join(sorted(unknown))}")
    kind = schema.get("type")
    if isinstance(kind, list):
        if len(kind) != 2 or "null" not in kind:
            raise ValueError("Only nullable schema type unions are supported")
        return cs.nullable_schema(_compile({**schema, "type": next(t for t in kind if t != "null")}, formats))
    if "enum" in schema:
        return cs.literal_schema(schema["enum"])
    if kind == "object":
        required = schema.get("required", [])
        properties = schema.get("properties", {})
        # JSON Schema may require fields without defining their value schema.
        # Required-field ordering also determines the first legacy error.
        fields = {key: cs.typed_dict_field(_compile(properties.get(key, {}), formats), required=key in required)
                  for key in dict.fromkeys([*required, *properties])}
        additional = schema.get("additionalProperties", True)
        result = cs.typed_dict_schema(fields, strict=True, extra_behavior="forbid" if additional is False else "allow",
                                      extras_schema=_compile(additional, formats) if isinstance(additional, dict) else None)
        if "minProperties" in schema:
            def property_count(value):
                if len(value) < schema["minProperties"]:
                    raise PydanticCustomError("schema_min_properties", "Too few properties")
                return value
            result = cs.no_info_after_validator_function(property_count, result)
    elif kind == "array":
        result = cs.list_schema(_compile(schema.get("items", {}), formats), strict=True,
                                min_length=schema.get("minItems"), max_length=schema.get("maxItems"))
    elif kind == "string":
        result = cs.str_schema(strict=True, min_length=schema.get("minLength"), max_length=schema.get("maxLength"))
        # Python regex semantics match the existing schema validator.
        if "pattern" in schema:
            pattern = re.compile(schema["pattern"])
            def matches(value):
                if pattern.search(value) is None:
                    raise PydanticCustomError("schema_pattern", "Pattern mismatch")
                return value
            result = cs.no_info_after_validator_function(matches, result)
        # The locked jsonschema installation checked dates but had no optional
        # URI-format checker. Preserve that contract rather than adding a gate.
        if formats and schema.get("format") == "date":
            def check_format(value):
                try:
                    valid = bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)) and dt.date.fromisoformat(value) is not None
                except ValueError:
                    valid = False
                if not valid:
                    raise PydanticCustomError("schema_format", "Invalid format")
                return value
            result = cs.no_info_after_validator_function(check_format, result)
    elif kind == "integer":
        result = cs.int_schema(strict=True, ge=schema.get("minimum"), le=schema.get("maximum"))
        result = cs.no_info_before_validator_function(lambda v: int(v) if isinstance(v, float) and v.is_integer() else v, result)
    elif kind == "number":
        result = cs.float_schema(strict=True, ge=schema.get("minimum"), le=schema.get("maximum"))
    elif kind == "boolean":
        result = cs.bool_schema(strict=True)
    elif kind == "null":
        result = cs.none_schema()
    elif kind is None:
        result = cs.any_schema()
    else:
        raise ValueError(f"Unsupported schema type: {kind}")
    return result


@lru_cache(maxsize=32)
def _adapter(encoded: str, formats: bool) -> TypeAdapter:
    schema = _compile(json.loads(encoded), formats)
    class Document:
        @classmethod
        def __get_pydantic_core_schema__(cls, source, handler):
            return schema
    return TypeAdapter(Document)


class SchemaAdapter:
    def __init__(self, schema: dict, *, formats: bool = False):
        self.schema = schema
        self.adapter = _adapter(json.dumps(schema, sort_keys=True), formats)

    def errors(self, value: Any) -> list[SchemaError]:
        try:
            self.adapter.validate_python(value)
            return []
        except ValidationError as exc:
            errors = []
            for error in exc.errors(include_url=False):
                path = tuple(error["loc"])
                keyword = {"missing": "required", "extra_forbidden": "additionalProperties", "literal_error": "enum",
                           "string_too_short": "minLength", "string_too_long": "maxLength",
                           "too_short": "minItems", "too_long": "maxItems", "greater_than_equal": "minimum",
                           "less_than_equal": "maximum", "schema_pattern": "pattern", "schema_format": "format",
                           "schema_min_properties": "minProperties"}.get(error["type"], "type")
                if keyword in {"required", "additionalProperties"}:
                    field = path[-1]; path = path[:-1]
                node, item = self.schema, value
                for part in path:
                    if isinstance(part, int):
                        node, item = node["items"], item[part]
                    else:
                        node = node.get("properties", {}).get(part, node.get("additionalProperties", {}))
                        item = item[part]
                rule = node.get(keyword)
                if keyword == "required": message = f"{field!r} is a required property"
                elif keyword == "additionalProperties":
                    extra = sorted(set(item) - set(node.get("properties", {})))
                    message = "Additional properties are not allowed (" + ", ".join(map(repr, extra)) + (" was unexpected)" if len(extra) == 1 else " were unexpected)")
                elif keyword == "type":
                    expected = ", ".join(map(repr, rule)) if isinstance(rule, list) else repr(rule)
                    message = f"{item!r} is not of type {expected}"
                elif keyword == "enum": message = f"{item!r} is not one of {rule!r}"
                elif keyword in {"minLength", "minItems"}: message = f"{item!r} should be non-empty" if rule == 1 else f"{item!r} is too short"
                elif keyword in {"maxLength", "maxItems"}: message = f"{item!r} is too long"
                elif keyword == "minimum": message = f"{item!r} is less than the minimum of {rule}"
                elif keyword == "maximum": message = f"{item!r} is greater than the maximum of {rule}"
                elif keyword == "pattern": message = f"{item!r} does not match {rule!r}"
                elif keyword == "format": message = f"{item!r} is not a {rule!r}"
                else: message = f"{item!r} should be non-empty" if rule == 1 else f"{item!r} does not have enough properties"
                errors.append(SchemaError(path, keyword, rule, message))
            return sorted(errors, key=lambda e: (list(map(str, e.absolute_path)), e.validator))
