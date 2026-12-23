"""Build the smallest JSON payload that satisfies a response type's schema.

The SDK's response types are Pydantic models generated from the API definition. Writing a hand-made
response body for every one of the ~76 endpoints would be large and would drift from the schema, so the
endpoint contract tests build bodies from the JSON schema Pydantic derives for the declared return type.

The payload holds only required properties. Arrays are empty, strings use a recognisable placeholder
(or the first enum / const value), and unions take their first non-null branch. The result is plain JSON
(dicts, lists, str, int, float, bool), so it goes through the same ``response.json()`` path as a real
API response.
"""

import typing

import pydantic

PLACEHOLDER_STRING = "placeholder"
PLACEHOLDER_DATE = "2024-01-31"
PLACEHOLDER_DATETIME = "2024-01-31T12:00:00Z"


class UnsupportedSchema(Exception):
    """Raised when a schema uses a construct this generator does not understand."""


def minimal_instance(type_: typing.Any) -> typing.Any:
    """Return a minimal JSON value that validates against ``type_``."""
    schema = pydantic.TypeAdapter(type_).json_schema(mode="validation")
    return _build(schema, schema.get("$defs", {}), depth=0)


def _resolve(schema: typing.Dict[str, typing.Any], defs: typing.Dict[str, typing.Any]) -> typing.Dict[str, typing.Any]:
    ref = schema.get("$ref")
    if ref is None:
        return schema
    prefix = "#/$defs/"
    if not ref.startswith(prefix):
        raise UnsupportedSchema(f"unsupported $ref {ref!r}")
    name = ref[len(prefix) :]
    if name not in defs:
        raise UnsupportedSchema(f"unknown $ref {ref!r}")
    return defs[name]


def _is_null(schema: typing.Dict[str, typing.Any]) -> bool:
    return schema.get("type") == "null"


def _build(schema: typing.Dict[str, typing.Any], defs: typing.Dict[str, typing.Any], depth: int) -> typing.Any:
    if depth > 50:
        raise UnsupportedSchema("schema nesting too deep; a required property cycle cannot be satisfied")
    schema = _resolve(schema, defs)

    if "const" in schema:
        return schema["const"]
    if "enum" in schema:
        return schema["enum"][0]
    if "default" in schema and schema.get("default") is not None:
        return schema["default"]

    for combinator in ("anyOf", "oneOf"):
        if combinator in schema:
            branches = [b for b in schema[combinator] if not _is_null(_resolve(b, defs))]
            if not branches:
                return None
            return _build(branches[0], defs, depth + 1)
    if "allOf" in schema:
        merged: typing.Dict[str, typing.Any] = {}
        for part in schema["allOf"]:
            merged.update(_resolve(part, defs))
        return _build(merged, defs, depth + 1)

    kind = schema.get("type")
    if isinstance(kind, list):
        non_null = [k for k in kind if k != "null"]
        kind = non_null[0] if non_null else "null"

    if kind == "object" or (kind is None and "properties" in schema):
        required = schema.get("required", [])
        properties = schema.get("properties", {})
        return {name: _build(properties.get(name, {}), defs, depth + 1) for name in required}
    if kind == "array":
        min_items = schema.get("minItems", 0)
        if "prefixItems" in schema:
            return [_build(item, defs, depth + 1) for item in schema["prefixItems"]]
        if min_items == 0:
            return []
        return [_build(schema.get("items", {}), defs, depth + 1) for _ in range(min_items)]
    if kind == "string":
        fmt = schema.get("format")
        if fmt == "date":
            return PLACEHOLDER_DATE
        if fmt == "date-time":
            return PLACEHOLDER_DATETIME
        return PLACEHOLDER_STRING
    if kind == "integer":
        return int(schema.get("minimum", 1))
    if kind == "number":
        return float(schema.get("minimum", 1.5))
    if kind == "boolean":
        return True
    if kind == "null":
        return None
    if kind is None:
        # An unconstrained schema (typing.Any). Any JSON value validates; use a string.
        return PLACEHOLDER_STRING
    raise UnsupportedSchema(f"unsupported schema type {kind!r}")
