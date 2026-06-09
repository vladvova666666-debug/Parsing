from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class CatalogNode:
    name: str
    url: str | None = None
    query: str | None = None
    source: str = "unknown"
    level: int = 1
    group_id: str | None = None
    parent: str | None = None
    external_id: str | None = None
    children: list["CatalogNode"] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ProductRecord:
    item_id: str
    title: str = ""
    category: str | None = None
    category_id: str | None = None
    url: str | None = None
    price: str | None = None
    original_price: str | None = None
    area: str | None = None
    seller_name: str | None = None
    seller_id: str | None = None
    description: str | None = None
    images: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    characteristics: dict[str, Any] = field(default_factory=dict)
    source: str = "unknown"
    raw_search: dict[str, Any] | None = None
    raw_detail: dict[str, Any] | None = None

    def to_dict(self, include_raw: bool = False) -> dict[str, Any]:
        data = asdict(self)
        if not include_raw:
            data.pop("raw_search", None)
            data.pop("raw_detail", None)
        return data

