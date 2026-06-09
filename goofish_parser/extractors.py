from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote_plus

from playwright.async_api import Page

from .browser_client import DETAIL_API, GOOFISH_HOME, SEARCH_API, GoofishBrowser
from .models import ProductRecord
from .utils import (
    collect_named_values,
    compact_text,
    deep_get,
    dedupe_dicts,
    parse_item_url,
    primitive_pairs,
)


def build_search_params(
    keyword: str,
    page_number: int = 1,
    rows_per_page: int = 30,
    sort_field: str = "",
    sort_value: str = "",
) -> dict[str, Any]:
    return {
        "pageNumber": page_number,
        "keyword": keyword,
        "fromFilter": bool(sort_field or sort_value),
        "rowsPerPage": rows_per_page,
        "searchReqFromPage": "pcSearch",
        "propValueStr": {"searchFilter": ""},
        "extraFilterValue": "{}",
        "userPositionJson": "{}",
        "sortValue": sort_value,
        "sortField": sort_field,
        "customDistance": "",
        "gps": "",
        "customGps": "",
    }


async def extract_home_catalog_from_dom(page: Page) -> dict[str, Any]:
    data = await page.evaluate(
        """
        () => {
          const normalize = (value) => String(value || "")
            .replace(/^\\//, "")
            .replace(/\\s+/g, " ")
            .trim();
          const urlPart = (href, key) => {
            try { return new URL(href).searchParams.get(key); } catch (_) { return null; }
          };
          const main = document.querySelector("main") || document.body;
          const anchors = Array.from(main.querySelectorAll("a"));
          const categories = [];
          for (const anchor of anchors) {
            const href = anchor.href || "";
            if (href.includes("/mach-feeds") || href.includes("/item?")) break;
            if (!href.includes("/search?q=")) continue;
            const name = normalize(anchor.textContent);
            if (!name) continue;
            const idx = categories.length;
            categories.push({
              name,
              query: urlPart(href, "q"),
              url: href,
              source: "home_nav",
              level: 1,
              group_id: `home_group_${Math.floor(idx / 3) + 1}`
            });
          }

          const topics = Array.from(main.querySelectorAll('a[href*="/mach-feeds"]')).map((anchor) => {
            const lines = normalize(anchor.innerText).split(" ").filter(Boolean);
            const itemLinks = Array.from(anchor.querySelectorAll('a[href*="/item?id="]')).map((item) => ({
              text: normalize(item.innerText || item.getAttribute("aria-label")),
              url: item.href,
              item_id: urlPart(item.href, "id"),
              category_id: urlPart(item.href, "categoryId")
            }));
            return {
              name: lines[0] || normalize(anchor.textContent),
              subtitle: lines[1] || "",
              url: anchor.href,
              mach_id: urlPart(anchor.href, "machId"),
              source: "home_mach_feed",
              sample_items: itemLinks
            };
          }).filter((topic) => topic.name);

          return { categories, topics };
        }
        """
    )
    data["categories"] = dedupe_dicts(data.get("categories", []), "name")
    data["topics"] = dedupe_dicts(data.get("topics", []), "mach_id")
    return data


async def extract_products_from_dom(page: Page, category: str | None = None) -> list[ProductRecord]:
    rows = await page.evaluate(
        """
        () => {
          const normalize = (value) => String(value || "").replace(/\\s+/g, " ").trim();
          const urlPart = (href, key) => {
            try { return new URL(href).searchParams.get(key); } catch (_) { return null; }
          };
          const seen = new Set();
          const items = [];
          for (const anchor of document.querySelectorAll('a[href*="/item?id="]')) {
            const href = anchor.href;
            const itemId = urlPart(href, "id");
            if (!itemId || seen.has(itemId)) continue;
            seen.add(itemId);
            const text = normalize(anchor.innerText || anchor.textContent);
            const img = anchor.querySelector("img");
            const title = normalize((img && img.alt) || text.replace(/¥\\s*[\\d.]+.*/, ""));
            const priceMatch = text.match(/¥\\s*([0-9]+(?:\\.[0-9]+)?)/);
            items.push({
              item_id: itemId,
              category_id: urlPart(href, "categoryId"),
              url: href,
              title,
              price: priceMatch ? priceMatch[1] : "",
              text
            });
          }
          return items;
        }
        """
    )
    products: list[ProductRecord] = []
    for row in rows:
        products.append(
            ProductRecord(
                item_id=str(row.get("item_id")),
                title=compact_text(row.get("title")),
                category=category,
                category_id=row.get("category_id"),
                url=row.get("url"),
                price=compact_text(row.get("price")) or None,
                source="dom",
                raw_search={"dom_text": row.get("text")},
            )
        )
    return products


def extract_search_catalog(response: dict[str, Any], category: str) -> dict[str, Any]:
    payload = response.get("payload", response)
    data = payload.get("data", {}) if isinstance(payload, dict) else {}
    cpv = deep_get(data, "resultInfo.sqiControlFields.cpvNavigatorDo", {})
    tabs = cpv.get("tabList", []) if isinstance(cpv, dict) else []

    subcategories: list[dict[str, Any]] = []
    for tab in tabs:
        tab_name = compact_text(tab.get("pname") or tab.get("name") or tab.get("title"))
        children = []
        for term in tab.get("pvTermList", []) or []:
            children.append(
                {
                    "name": compact_text(term.get("vname") or term.get("pname")),
                    "external_id": compact_text(term.get("vid") or term.get("pid")),
                    "request": term.get("request"),
                    "raw": term,
                }
            )
        subcategories.append(
            {
                "name": tab_name,
                "external_id": compact_text(tab.get("pid")),
                "category": category,
                "source": "search_cpv",
                "children": children,
                "raw": tab,
            }
        )

    filter_bar = data.get("filterBar") if isinstance(data, dict) else None
    return {
        "category": category,
        "subcategories": subcategories,
        "filter_bar": filter_bar,
        "result_info": data.get("resultInfo") if isinstance(data, dict) else None,
    }


def extract_products_from_search_response(
    response: dict[str, Any],
    category: str | None = None,
) -> list[ProductRecord]:
    payload = response.get("payload", response)
    data = payload.get("data", {}) if isinstance(payload, dict) else {}
    result_list = data.get("resultList", []) if isinstance(data, dict) else []
    products: list[ProductRecord] = []

    for item in result_list:
        main = deep_get(item, "data.item.main", {})
        ex = main.get("exContent", {}) if isinstance(main, dict) else {}
        item_id = compact_text(ex.get("itemId") or deep_get(ex, "detailParams.itemId"))
        if not item_id:
            continue
        target_url = main.get("targetUrl") or f"https://www.goofish.com/item?id={item_id}"
        parsed_url = parse_item_url(target_url)
        price = "".join(
            compact_text(part.get("text"))
            for part in ex.get("price", []) or []
            if isinstance(part, dict)
        )
        tags = extract_tag_texts(ex.get("fishTags"))
        products.append(
            ProductRecord(
                item_id=item_id,
                title=compact_text(ex.get("title") or deep_get(ex, "detailParams.title")),
                category=category,
                category_id=parsed_url.get("category_id"),
                url=target_url,
                price=price or compact_text(deep_get(ex, "detailParams.soldPrice")) or None,
                area=compact_text(ex.get("area")) or None,
                seller_name=compact_text(ex.get("userNickName")) or None,
                images=[ex.get("picUrl")] if ex.get("picUrl") else [],
                tags=tags,
                characteristics=collect_named_values(ex),
                source="mtop_search",
                raw_search=item,
            )
        )
    return products


def extract_tag_texts(tags: Any) -> list[str]:
    result: list[str] = []
    if not isinstance(tags, dict):
        return result
    for group in tags.values():
        if not isinstance(group, dict):
            continue
        for tag in group.get("tagList", []) or []:
            text = compact_text(deep_get(tag, "data.content") or deep_get(tag, "data.text"))
            if text:
                result.append(text)
    return list(dict.fromkeys(result))


def extract_detail(response: dict[str, Any], product: ProductRecord) -> ProductRecord:
    payload = response.get("payload", response)
    data = payload.get("data", {}) if isinstance(payload, dict) else {}
    item_do = data.get("itemDO", {}) if isinstance(data, dict) else {}
    seller_do = data.get("sellerDO", {}) if isinstance(data, dict) else {}

    product.title = compact_text(item_do.get("title") or product.title)
    product.description = compact_text(item_do.get("desc")) or product.description
    product.price = compact_text(
        item_do.get("soldPrice")
        or item_do.get("minPrice")
        or item_do.get("maxPrice")
        or product.price
    )
    product.original_price = compact_text(item_do.get("originalPrice")) or product.original_price
    product.seller_name = compact_text(seller_do.get("nick") or product.seller_name)
    product.seller_id = compact_text(seller_do.get("sellerId")) or product.seller_id
    product.area = compact_text(seller_do.get("city") or product.area)
    product.images = extract_images(item_do) or product.images
    product.tags = list(dict.fromkeys(product.tags + extract_item_labels(item_do)))

    characteristics = {}
    characteristics.update(primitive_pairs(item_do))
    characteristics.update(collect_named_values(item_do))
    characteristics.update(extract_sku_characteristics(item_do))
    characteristics.update(
        {
            f"seller.{key}": value
            for key, value in primitive_pairs(seller_do).items()
            if value not in (None, "")
        }
    )
    product.characteristics.update(characteristics)
    product.raw_detail = payload
    return product


def extract_images(item_do: dict[str, Any]) -> list[str]:
    images: list[str] = []
    for image in item_do.get("imageInfos", []) or []:
        if isinstance(image, dict) and image.get("url"):
            images.append(str(image["url"]))
    return images


def extract_item_labels(item_do: dict[str, Any]) -> list[str]:
    labels: list[str] = []
    for label in item_do.get("itemLabelExtList", []) or []:
        if not isinstance(label, dict):
            continue
        text = compact_text(
            label.get("content")
            or label.get("text")
            or label.get("labelName")
            or label.get("title")
        )
        if text:
            labels.append(text)
    return labels


def extract_sku_characteristics(item_do: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for index, sku in enumerate(item_do.get("skuList", []) or [], start=1):
        if not isinstance(sku, dict):
            continue
        for prop in sku.get("propertyList", []) or []:
            if not isinstance(prop, dict):
                continue
            name = compact_text(prop.get("name") or prop.get("propertyName"))
            value = compact_text(prop.get("value") or prop.get("propertyValue"))
            if name and value:
                result[f"sku.{index}.{name}"] = value
    return result


async def search_category(
    client: GoofishBrowser,
    page: Page,
    category: str,
    page_number: int,
    rows_per_page: int,
) -> tuple[dict[str, Any] | None, list[ProductRecord]]:
    params = build_search_params(category, page_number, rows_per_page)
    direct = await client.mtop_request(page, SEARCH_API, params)
    if direct.get("ok") and isinstance(direct.get("payload"), dict):
        response = {"api": SEARCH_API, "payload": direct["payload"], "source": "direct_mtop"}
        products = extract_products_from_search_response(response, category)
        return response, products

    url = f"{GOOFISH_HOME.rstrip('/')}/search?q={quote_plus(category)}"
    if page_number > 1:
        url += f"&page={page_number}"
    await client.goto(page, url)
    await client.wait_for_app(page)
    captured = client.capture.latest_api(SEARCH_API)
    if captured:
        products = extract_products_from_search_response(captured, category)
        if products:
            return captured, products
    dom_products = await extract_products_from_dom(page, category)
    return captured, dom_products


async def fetch_item_detail(
    client: GoofishBrowser,
    page: Page,
    product: ProductRecord,
) -> ProductRecord:
    direct = await client.mtop_request(page, DETAIL_API, {"itemId": product.item_id})
    if direct.get("ok") and isinstance(direct.get("payload"), dict):
        return extract_detail({"api": DETAIL_API, "payload": direct["payload"]}, product)

    url = product.url or f"https://www.goofish.com/item?id={product.item_id}"
    await client.goto(page, url)
    await client.wait_for_app(page)
    captured = client.capture.latest_api(DETAIL_API)
    if captured:
        return extract_detail(captured, product)

    product.characteristics.setdefault("detail_status", "not_loaded")
    product.raw_detail = {"error": "detail response was not captured"}
    return product


def needs_login(response: dict[str, Any] | None, products: list[ProductRecord]) -> bool:
    if products:
        return False
    if not response:
        return True
    payload = response.get("payload", response)
    text = str(payload)
    return bool(re.search(r"login|SESSION|登录", text, re.IGNORECASE))

