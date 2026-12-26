"""Online recipe search (TheMealDB) and JSON-LD recipe import."""

from __future__ import annotations

import ipaddress
import json
import re
import socket
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlparse

import httpx

MEALDB_SEARCH = "https://www.themealdb.com/api/json/v1/1/search.php"
MEALDB_FILTER = "https://www.themealdb.com/api/json/v1/1/filter.php"
MEALDB_LOOKUP = "https://www.themealdb.com/api/json/v1/1/lookup.php"
USER_AGENT = "MealPlanner/1.0 (Raspberry Pi home meal planner)"
MAX_BYTES = 2_000_000


class RecipeFetchError(Exception):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def fetch_json(url: str, params: dict[str, str] | None = None) -> Any:
    try:
        response = httpx.get(
            url,
            params=params,
            timeout=12.0,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            follow_redirects=True,
        )
        response.raise_for_status()
        return response.json()
    except httpx.HTTPError as exc:
        raise RecipeFetchError("Could not reach the online recipe search. Try again in a moment.", 502) from exc


def fetch_text(url: str) -> str:
    assert_public_http_url(url)
    try:
        with httpx.Client(timeout=12.0, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
            with client.stream("GET", url) as response:
                if response.status_code >= 400:
                    raise RecipeFetchError(
                        "That recipe page could not be opened. The site may be blocking automated reads.",
                        422,
                    )
                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise RecipeFetchError("That recipe page is too large to import.", 422)
                    chunks.append(chunk)
                return b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
    except RecipeFetchError:
        raise
    except httpx.HTTPError as exc:
        raise RecipeFetchError(
            "That recipe page could not be opened. Check the link, or the site may be blocking automated reads.",
            422,
        ) from exc


def assert_public_http_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise RecipeFetchError("Paste a full recipe page link that starts with http:// or https://.")
    host = parsed.hostname
    if host in {"localhost", "127.0.0.1", "::1"}:
        raise RecipeFetchError("That address cannot be imported.")
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise RecipeFetchError("That recipe site could not be found.") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise RecipeFetchError("That address cannot be imported.")


def meal_from_themealdb(meal: dict) -> dict:
    ingredients = []
    for index in range(1, 21):
        name = (meal.get(f"strIngredient{index}") or "").strip()
        amount = (meal.get(f"strMeasure{index}") or "").strip()
        if name:
            ingredients.append({"name": name, "amount": amount})
    source = (meal.get("strSource") or "").strip() or f"https://www.themealdb.com/meal/{meal.get('idMeal')}"
    return {
        "external_id": str(meal.get("idMeal") or ""),
        "title": (meal.get("strMeal") or "Untitled recipe").strip(),
        "image_url": (meal.get("strMealThumb") or "").strip() or None,
        "source_url": source,
        "source_name": "TheMealDB",
        "servings": None,
        "instructions": (meal.get("strInstructions") or "").strip() or None,
        "ingredients": ingredients,
        "category": meal.get("strCategory"),
        "area": meal.get("strArea"),
    }


def search_online_recipes(query: str) -> list[dict]:
    q = (query or "").strip()
    if not q:
        return []
    found: dict[str, dict] = {}
    named = fetch_json(MEALDB_SEARCH, {"s": q}) or {}
    for meal in named.get("meals") or []:
        recipe = meal_from_themealdb(meal)
        found[recipe["external_id"]] = recipe
    ingredient = q.replace(" ", "_")
    filtered = fetch_json(MEALDB_FILTER, {"i": ingredient}) or {}
    for meal in (filtered.get("meals") or [])[:8]:
        meal_id = str(meal.get("idMeal") or "")
        if not meal_id or meal_id in found:
            continue
        detail = fetch_json(MEALDB_LOOKUP, {"i": meal_id}) or {}
        meals = detail.get("meals") or []
        if meals:
            recipe = meal_from_themealdb(meals[0])
            found[recipe["external_id"]] = recipe
        if len(found) >= 12:
            break
    return list(found.values())


class _JsonLdParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._capture = False
        self._chunks: list[str] = []
        self.blocks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "script":
            return
        attr = {key.lower(): (value or "") for key, value in attrs}
        if "ld+json" in attr.get("type", "").lower():
            self._capture = True
            self._chunks = []

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._capture:
            self.blocks.append("".join(self._chunks))
            self._capture = False
            self._chunks = []

    def handle_data(self, data: str) -> None:
        if self._capture:
            self._chunks.append(data)


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _is_recipe(node: Any) -> bool:
    if not isinstance(node, dict):
        return False
    types = node.get("@type")
    names = [str(item).lower() for item in _as_list(types)]
    return "recipe" in names


def _walk_recipes(node: Any) -> list[dict]:
    found: list[dict] = []
    if isinstance(node, list):
        for item in node:
            found.extend(_walk_recipes(item))
        return found
    if not isinstance(node, dict):
        return found
    if _is_recipe(node):
        found.append(node)
    for key in ("@graph", "mainEntity", "itemListElement"):
        if key in node:
            found.extend(_walk_recipes(node[key]))
    return found


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        return _text(value.get("text") or value.get("name") or value.get("@value") or value.get("url"))
    if isinstance(value, list):
        return "\n".join(part for part in (_text(item) for item in value) if part)
    return str(value).strip()


def _image_url(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, list) and value:
        return _image_url(value[0])
    if isinstance(value, dict):
        return _image_url(value.get("url") or value.get("contentUrl"))
    return None


def _instructions(value: Any) -> str:
    steps: list[str] = []
    for item in _as_list(value):
        if isinstance(item, dict) and str(item.get("@type", "")).lower() in {"howtosection", "itemlist"}:
            steps.extend(_instructions(item.get("itemListElement") or item.get("steps")).split("\n"))
        else:
            text = _text(item)
            if text:
                steps.append(text)
    return "\n".join(step for step in steps if step)


def parse_recipe_jsonld(html: str, page_url: str) -> dict:
    parser = _JsonLdParser()
    parser.feed(html)
    recipes: list[dict] = []
    for block in parser.blocks:
        raw = block.strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", raw)
            try:
                data = json.loads(cleaned)
            except json.JSONDecodeError:
                continue
        recipes.extend(_walk_recipes(data))
    if not recipes:
        raise RecipeFetchError(
            "That page does not publish standard recipe data (schema.org/Recipe). Try another link, or add the dinner by hand.",
            422,
        )
    node = recipes[0]
    ingredients = []
    for item in _as_list(node.get("recipeIngredient") or node.get("ingredients")):
        line = _text(item)
        if not line:
            continue
        from app.ingredients import parse_ingredient_line

        amount, name = parse_ingredient_line(line)
        ingredients.append({"name": name or line, "amount": amount})
    title = _text(node.get("name")) or "Imported recipe"
    return {
        "title": title,
        "image_url": _image_url(node.get("image")),
        "source_url": _text(node.get("url")) or page_url,
        "source_name": urlparse(page_url).hostname,
        "servings": _text(node.get("recipeYield")) or None,
        "instructions": _instructions(node.get("recipeInstructions")) or None,
        "ingredients": ingredients,
    }


def import_recipe_from_url(url: str) -> dict:
    html = fetch_text(url)
    return parse_recipe_jsonld(html, url)
