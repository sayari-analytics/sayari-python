import typing

import pydantic

PLACEHOLDER_STRING = "placeholder"
PLACEHOLDER_DATE = "2024-01-31"
PLACEHOLDER_DATETIME = "2024-01-31T12:00:00Z"
MAX_SCHEMA_DEPTH = 50


class UnsupportedSchema(Exception):
    pass


# Bodies come from each return type's JSON schema so they cannot drift from the generated models.
def minimal_instance(type_: typing.Any) -> typing.Any:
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
    if depth > MAX_SCHEMA_DEPTH:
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
        # Unconstrained schema (typing.Any): any JSON value validates.
        return PLACEHOLDER_STRING
    raise UnsupportedSchema(f"unsupported schema type {kind!r}")
