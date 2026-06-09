from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
from typing import Any

from .browser_client import GOOFISH_HOME, GoofishBrowser
from .exporters import export_products_csv, export_products_json, export_raw_responses
from .extractors import (
    extract_home_catalog_from_dom,
    extract_search_catalog,
    fetch_item_detail,
    needs_login,
    search_category,
)
from .models import ProductRecord
from .utils import dump_json, ensure_dir, utc_now_iso


DEFAULT_PROFILE_DIR = Path(".goofish-profile")
DEFAULT_OUTPUT_DIR = Path("output")


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    asyncio.run(run(args))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="goofish-parser",
        description="Parse Goofish catalog structure, categories and item characteristics.",
    )
    parser.add_argument("--profile-dir", type=Path, default=DEFAULT_PROFILE_DIR)
    parser.add_argument("--headless", action="store_true", help="Run browser without UI.")
    parser.add_argument("--timeout-ms", type=int, default=30_000)
    subparsers = parser.add_subparsers(dest="command", required=True)

    login = subparsers.add_parser("login", help="Open Goofish and save browser session.")
    login.add_argument("--url", default="https://www.goofish.com/login")

    catalog = subparsers.add_parser("catalog", help="Export homepage catalog structure.")
    catalog.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_DIR / "catalog.json")
    catalog.add_argument(
        "--probe-search",
        action="store_true",
        help="Open search for each category and collect available filter/subcategory trees.",
    )
    catalog.add_argument("--rows", type=int, default=20)

    crawl = subparsers.add_parser("crawl", help="Crawl category search results and item details.")
    crawl.add_argument("--categories", nargs="*", default=[])
    crawl.add_argument(
        "--all-home-categories",
        action="store_true",
        help="Use all categories found on the Goofish homepage.",
    )
    crawl.add_argument("--pages", type=int, default=1)
    crawl.add_argument("--rows", type=int, default=20)
    crawl.add_argument("--max-items", type=int, default=100)
    crawl.add_argument("--no-details", action="store_true")
    crawl.add_argument("--delay-ms", type=int, default=800)
    crawl.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    crawl.add_argument("--save-raw", action="store_true")
    crawl.add_argument(
        "--format",
        choices=["json", "csv", "both"],
        default="both",
        help="Output format for products.",
    )
    return parser


async def run(args: argparse.Namespace) -> None:
    ensure_dir(args.profile_dir)
    if args.command == "login":
        await run_login(args)
    elif args.command == "catalog":
        await run_catalog(args)
    elif args.command == "crawl":
        await run_crawl(args)
    else:
        raise ValueError(f"unknown command: {args.command}")


async def run_login(args: argparse.Namespace) -> None:
    async with GoofishBrowser(
        profile_dir=args.profile_dir,
        headless=False,
        timeout_ms=args.timeout_ms,
    ) as client:
        page = await client.new_page()
        await client.goto(page, args.url)
        print("Открыл Goofish. Войдите в аккаунт в браузере, затем вернитесь сюда.")
        input("Нажмите Enter после успешного входа...")
        await client.context.storage_state(path=str(args.profile_dir / "storage_state.json"))  # type: ignore[union-attr]
        print(f"Сессия сохранена в {args.profile_dir.resolve()}")


async def run_catalog(args: argparse.Namespace) -> None:
    async with GoofishBrowser(
        profile_dir=args.profile_dir,
        headless=args.headless,
        timeout_ms=args.timeout_ms,
    ) as client:
        page = await client.new_page()
        await client.goto(page, GOOFISH_HOME)
        await client.wait_for_app(page)
        home_catalog = await extract_home_catalog_from_dom(page)

        search_catalog: list[dict[str, Any]] = []
        if args.probe_search:
            for category in [item["name"] for item in home_catalog.get("categories", [])]:
                response, products = await search_category(client, page, category, 1, args.rows)
                if response:
                    search_catalog.append(extract_search_catalog(response, category))
                if needs_login(response, products):
                    print(f"Нет товаров для категории '{category}'. Возможно, нужна авторизация.")

        payload = {
            "created_at": utc_now_iso(),
            "site": GOOFISH_HOME,
            "home": home_catalog,
            "search_catalog": search_catalog,
        }
        dump_json(args.output, payload)
        print(f"Каталог сохранен: {args.output.resolve()}")


async def run_crawl(args: argparse.Namespace) -> None:
    async with GoofishBrowser(
        profile_dir=args.profile_dir,
        headless=args.headless,
        timeout_ms=args.timeout_ms,
    ) as client:
        page = await client.new_page()
        await client.goto(page, GOOFISH_HOME)
        await client.wait_for_app(page)
        home_catalog = await extract_home_catalog_from_dom(page)
        categories = resolve_categories(args, home_catalog)
        if not categories:
            raise SystemExit("Укажите --categories ... или --all-home-categories.")

        products: list[ProductRecord] = []
        search_catalog: list[dict[str, Any]] = []
        raw_responses: list[dict[str, Any]] = []

        for category in categories:
            for page_number in range(1, args.pages + 1):
                response, found = await search_category(
                    client,
                    page,
                    category,
                    page_number,
                    args.rows,
                )
                if response:
                    raw_responses.append(response)
                    search_catalog.append(extract_search_catalog(response, category))
                if needs_login(response, found):
                    print(f"Категория '{category}', страница {page_number}: нет доступа или нужен логин.")
                products.extend(merge_products(products, found))
                print(
                    f"Категория '{category}', страница {page_number}: найдено {len(found)} товаров."
                )
                if args.max_items and len(products) >= args.max_items:
                    break
                await page.wait_for_timeout(args.delay_ms)
            if args.max_items and len(products) >= args.max_items:
                products = products[: args.max_items]
                break

        if not args.no_details:
            for index, product in enumerate(products, start=1):
                print(f"Детали {index}/{len(products)}: {product.item_id}")
                detailed = await fetch_item_detail(client, page, product)
                raw_responses.append({"api": "detail", "payload": detailed.raw_detail})
                await page.wait_for_timeout(args.delay_ms)

        output_dir = ensure_dir(args.output_dir)
        dump_json(
            output_dir / "catalog.json",
            {
                "created_at": utc_now_iso(),
                "site": GOOFISH_HOME,
                "home": home_catalog,
                "search_catalog": search_catalog,
            },
        )
        if args.format in ("json", "both"):
            export_products_json(output_dir / "products.json", products, include_raw=args.save_raw)
        if args.format in ("csv", "both"):
            export_products_csv(output_dir / "products.csv", products)
        if args.save_raw:
            export_raw_responses(output_dir / "raw_mtop_responses.json", raw_responses)
        print(f"Готово. Результаты: {output_dir.resolve()}")


def resolve_categories(args: argparse.Namespace, home_catalog: dict[str, Any]) -> list[str]:
    if args.categories:
        return args.categories
    if args.all_home_categories:
        return [item["name"] for item in home_catalog.get("categories", []) if item.get("name")]
    return []


def merge_products(existing: list[ProductRecord], new_items: list[ProductRecord]) -> list[ProductRecord]:
    existing_ids = {product.item_id for product in existing}
    return [product for product in new_items if product.item_id not in existing_ids]

