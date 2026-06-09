from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qs, urlparse


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def compact_text(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def dedupe_dicts(items: Iterable[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for item in items:
        value = compact_text(item.get(key))
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(item)
    return result


def parse_item_url(url: str | None) -> dict[str, str | None]:
    if not url:
        return {"item_id": None, "category_id": None}
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    return {
        "item_id": first_value(query.get("id")),
        "category_id": first_value(query.get("categoryId")),
    }


def first_value(values: list[str] | None) -> str | None:
    if not values:
        return None
    return values[0]


def dump_json(path: Path, data: Any) -> None:
    ensure_dir(path.parent)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def parse_json_or_jsonp(text: str) -> Any:
    body = text.strip()
    if not body:
        raise ValueError("empty response")
    if body.startswith("{") or body.startswith("["):
        return json.loads(body)
    start = body.find("(")
    end = body.rfind(")")
    if start != -1 and end != -1 and end > start:
        return json.loads(body[start + 1 : end])
    raise ValueError("response is not JSON or JSONP")


def deep_get(data: Any, path: str, default: Any = None) -> Any:
    current = data
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return default
    return current


def flatten_dict(data: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for key, value in data.items():
        name = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, dict):
            flat.update(flatten_dict(value, name))
        elif isinstance(value, list):
            flat[name] = json.dumps(value, ensure_ascii=False)
        else:
            flat[name] = value
    return flat


def primitive_pairs(data: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in data.items():
        if isinstance(value, (str, int, float, bool)) or value is None:
            result[key] = value
    return result


def collect_named_values(data: Any) -> dict[str, Any]:
    """Find common name/value pairs inside a changing marketplace payload."""
    found: dict[str, Any] = {}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            name = (
                node.get("name")
                or node.get("title")
                or node.get("key")
                or node.get("propertyName")
                or node.get("label")
            )
            value = (
                node.get("value")
                or node.get("text")
                or node.get("propertyValue")
                or node.get("content")
            )
            if isinstance(name, str) and name.strip() and value not in (None, "", []):
                found[compact_text(name)] = value
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(data)
    return found

