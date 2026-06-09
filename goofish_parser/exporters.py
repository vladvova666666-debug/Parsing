from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from .models import ProductRecord
from .utils import dump_json, ensure_dir, flatten_dict


def export_products_json(
    path: Path,
    products: list[ProductRecord],
    include_raw: bool = False,
) -> None:
    dump_json(path, [product.to_dict(include_raw=include_raw) for product in products])


def export_products_csv(path: Path, products: list[ProductRecord]) -> None:
    ensure_dir(path.parent)
    rows = [flatten_dict(product.to_dict(include_raw=False)) for product in products]
    fieldnames: list[str] = []
    for row in rows:
        for key in row:
            if key not in fieldnames:
                fieldnames.append(key)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def export_raw_responses(path: Path, responses: list[dict[str, Any]]) -> None:
    dump_json(path, responses)

