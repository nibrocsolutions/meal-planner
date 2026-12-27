"""Grocery store search links and honest availability checks."""

from __future__ import annotations

from urllib.parse import quote_plus

import httpx

from app.ingredients import search_query_for

USER_AGENT = "MealPlanner/1.0 (Raspberry Pi home meal planner)"

SEEDED_STORES = (
    {
        "slug": "harris-teeter",
        "name": "Harris Teeter",
        "search_url_template": "https://www.harristeeter.com/search?query={query}&searchType=default_search",
        "sort_order": 1,
    },
    {
        "slug": "whole-foods",
        "name": "Whole Foods",
        "search_url_template": "https://www.wholefoodsmarket.com/grocery/search?k={query}",
        "sort_order": 2,
    },
    {
        "slug": "trader-joes",
        "name": "Trader Joe's",
        "search_url_template": "https://www.traderjoes.com/home/search?q={query}&section=products",
        "sort_order": 3,
    },
    {
        "slug": "aldi",
        "name": "Aldi",
        "search_url_template": "https://www.aldi.us/store/aldi/s?k={query}",
        "sort_order": 4,
    },
    {
        "slug": "publix",
        "name": "Publix",
        "search_url_template": "https://www.publix.com/search?searchTerm={query}&srt=products",
        "sort_order": 5,
    },
    {
        "slug": "costco",
        "name": "Costco",
        "search_url_template": "https://www.costco.com/s?keyword={query}",
        "sort_order": 6,
    },
)


def build_search_url(template: str, query: str) -> str:
    encoded = quote_plus(query.strip())
    return template.replace("{query}", encoded)


def store_links(stores: list[dict], ingredient_name: str) -> list[dict]:
    query = search_query_for(ingredient_name)
    links = []
    for store in stores:
        if not store.get("enabled"):
            continue
        links.append(
            {
                "store_id": store["id"],
                "name": store["name"],
                "slug": store["slug"],
                "query": query,
                "url": build_search_url(store["search_url_template"], query),
            }
        )
    return links


BLOCK_MARKERS = (
    "access denied",
    "captcha",
    "cf-browser-verification",
    "attention required",
    "enable javascript",
    "bot detection",
    "request unsuccessful",
)


def check_store_search(store: dict, ingredient_name: str) -> dict:
    """Try a lightweight public search. Never invent stock or prices."""
    query = search_query_for(ingredient_name)
    url = build_search_url(store["search_url_template"], query)
    result = {
        "store_id": store["id"],
        "store_name": store["name"],
        "query": query,
        "search_url": url,
        "available": None,
        "status": "unchecked",
        "message": "",
        "matches": [],
    }
    try:
        response = httpx.get(
            url,
            timeout=10.0,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept": "text/html"},
        )
    except httpx.HTTPError:
        result["status"] = "blocked"
        result["message"] = (
            f"{store['name']} did not answer an automated check. "
            "Use the store search link to look this item up yourself."
        )
        return result

    body = (response.text or "")[:200_000]
    lowered = body.lower()
    if response.status_code in {401, 403, 429} or any(marker in lowered for marker in BLOCK_MARKERS):
        result["status"] = "blocked"
        result["message"] = (
            f"{store['name']} blocked or limited this automated check. "
            "Open the store search link to see current products."
        )
        return result
    if response.status_code >= 400:
        result["status"] = "blocked"
        result["message"] = (
            f"{store['name']} returned an error for an automated check. "
            "Use the store search link instead."
        )
        return result

    matches = _extract_product_names(body, query)
    if matches:
        result["status"] = "listed"
        result["available"] = None
        result["matches"] = matches[:5]
        result["message"] = (
            f"{store['name']}'s public search page listed these products for “{query}”. "
            "That is website catalog text, not a guarantee the item is on the shelf at your store."
        )
        return result

    result["status"] = "no_public_stock"
    result["message"] = (
        f"{store['name']} does not expose public stock data that this app can read. "
        "Use the one-tap store search link to check the item."
    )
    return result


def _extract_product_names(html: str, query: str) -> list[str]:
    """Pull obvious product titles only when the HTML actually contains them."""
    import re

    words = [word for word in query.lower().split() if len(word) > 2]
    if not words:
        return []
    titles = re.findall(r"<h[1-3][^>]*>(.*?)</h[1-3]>", html, flags=re.IGNORECASE | re.DOTALL)
    titles += re.findall(r'"name"\s*:\s*"([^"]{4,80})"', html)
    found: list[str] = []
    for raw in titles:
        text = re.sub(r"<[^>]+>", " ", raw)
        text = re.sub(r"\s+", " ", text).strip()
        if not text or len(text) > 90:
            continue
        lowered = text.lower()
        if all(word in lowered for word in words) and text not in found:
            found.append(text)
    return found
