"""JSON Schema Draft 2020-12 loader, validator, and prompt loader."""

from __future__ import annotations

import functools
import json
from typing import Any

import jsonschema
from jsonschema.protocols import Validator

from akshara.core.paths import RepoPaths


class SchemaValidationError(ValueError):
    pass


@functools.lru_cache(maxsize=32)
def load_schema(schema_name: str) -> dict[str, Any]:
    filename = schema_name if schema_name.endswith(".json") else f"{schema_name}.schema.json"
    path = RepoPaths.from_root().schemas_dir / filename
    if not path.is_file():
        raise FileNotFoundError(f"Schema not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


@functools.lru_cache(maxsize=32)
def load_prompt(prompt_name: str) -> str:
    filename = prompt_name if prompt_name.endswith(".md") else f"{prompt_name}.md"
    path = RepoPaths.from_root().prompts_dir / filename
    if not path.is_file():
        raise FileNotFoundError(f"Prompt not found: {path}")
    return path.read_text(encoding="utf-8").strip()


def gemini_clean_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Strip top-level $schema keyword for strict SDK transport compatibility while keeping structure intact."""

    def _clean(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: _clean(v) for k, v in node.items() if k != "$schema"}
        if isinstance(node, list):
            return [_clean(item) for item in node]
        return node

    return _clean(schema)


@functools.lru_cache(maxsize=32)
def _get_validator(schema_name: str) -> Validator:
    return jsonschema.Draft202012Validator(load_schema(schema_name))


def validate_data(schema_name: str, data: Any) -> None:
    validator = _get_validator(schema_name)
    errors = sorted(validator.iter_errors(data), key=lambda err: list(err.absolute_path))
    if errors:
        first = errors[0]
        loc = ".".join(str(part) for part in first.absolute_path) or "<root>"
        raise SchemaValidationError(f"{schema_name} invalid at {loc}: {first.message}")
