"""Local maintenance command support and legacy PowerShell value semantics."""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

from .workspace_runtime import runtime_pipeline
ROOT = runtime_pipeline()


def read_json(path: Path) -> Any:
    if not path.exists():
        raise ValueError(f"Missing required file: {path}")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def values(value: Any) -> list:
    return value if isinstance(value, list) else [] if value is None else [value]


def property_value(value: Any, name: str) -> Any:
    result = value.get(name) if isinstance(value, dict) else None
    # PowerShell functions enumerate returned arrays, including empty ones.
    return (result[0] if len(result) == 1 else result or None) if isinstance(result, list) else result


def path_value(value: Any, path: str) -> Any:
    for name in path.split("."):
        value = value.get(name) if isinstance(value, dict) else None
    return value


def text(value: Any) -> str:
    return "" if value is None else str(value)


def equal(value: Any, expected: Any) -> bool:
    if isinstance(value, (int, float)):
        try:
            return value == float(expected)
        except (TypeError, ValueError):
            return False
    return text(value).casefold() == text(expected).casefold()


def nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def integer(value: Any) -> int:
    # [int] rounds numeric values to the nearest even integer, rather than truncating.
    return int(round(float(value or 0)))


def timestamp(value: Any) -> dt.datetime:
    parsed = dt.datetime.fromisoformat(text(value).replace("Z", "+00:00"))
    return parsed.astimezone(dt.timezone.utc)


def format_summary(summary: dict) -> str:
    width = max(map(len, summary))
    return "\n" + "\n".join(f"{key:<{width}} : {value}" for key, value in summary.items()) + "\n"


def run(action) -> int:
    try:
        result = action()
        if result is not None:
            print(format_summary(result) if isinstance(result, dict) else result)
        return 0
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as error:
        print(str(error), file=sys.stderr)
        return 1
