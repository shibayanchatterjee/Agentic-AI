"""Fills in `{{ block.field }}` references in a block's settings.

Only lookups are supported, never code, so a workflow file cannot run anything by itself.
"""

import json
import os
import re
from collections.abc import Iterator
from typing import Any

REFERENCE = re.compile(r"\{\{\s*([A-Za-z0-9_]+(?:\.[A-Za-z0-9_-]+)*)\s*\}\}")
SECRET_PREFIX = "AGENTFLOW_SECRET_"


class TemplateError(Exception):
    """A reference that points at nothing."""


def references(value: Any) -> Iterator[str]:
    """Every reference inside a setting, however deeply nested."""
    if isinstance(value, str):
        yield from REFERENCE.findall(value)
    elif isinstance(value, dict):
        for inner in value.values():
            yield from references(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from references(inner)


def _look_up(path: str, data: dict[str, Any]) -> Any:
    first, *rest = path.split(".")
    if first == "secrets":
        name = ".".join(rest)
        secret = os.environ.get(SECRET_PREFIX + name)
        if secret is None:
            raise TemplateError(f"Set {SECRET_PREFIX}{name} in the .env file to use this secret")
        return secret
    if first not in data:
        raise TemplateError(f"{{{{ {path} }}}}: {first} has no output, because it did not run")
    value = data[first]
    for key in rest:
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and key.isdigit() and int(key) < len(value):
            value = value[int(key)]
        else:
            raise TemplateError(f"{{{{ {path} }}}}: there is no {key!r}")
    return value


def _as_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def fill(value: Any, data: dict[str, Any]) -> Any:
    """Replace references in `value`. A setting that is one whole reference keeps its type."""
    if isinstance(value, str):
        if whole := REFERENCE.fullmatch(value.strip()):
            return _look_up(whole[1], data)
        return REFERENCE.sub(lambda match: _as_text(_look_up(match[1], data)), value)
    if isinstance(value, dict):
        return {key: fill(inner, data) for key, inner in value.items()}
    if isinstance(value, list):
        return [fill(inner, data) for inner in value]
    return value
