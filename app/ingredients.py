"""Parse, clean, combine, and group grocery ingredients."""

from __future__ import annotations

import re
from collections import defaultdict

SECTIONS = (
    "Produce",
    "Meat & Seafood",
    "Dairy",
    "Pantry",
    "Spices & Condiments",
    "Other",
)

UNITS = {
    "teaspoon",
    "teaspoons",
    "tsp",
    "tablespoon",
    "tablespoons",
    "tbsp",
    "cup",
    "cups",
    "ounce",
    "ounces",
    "oz",
    "pound",
    "pounds",
    "lb",
    "lbs",
    "gram",
    "grams",
    "g",
    "kg",
    "ml",
    "l",
    "liter",
    "litre",
    "pinch",
    "dash",
    "clove",
    "cloves",
    "can",
    "cans",
    "tin",
    "tins",
    "jar",
    "jars",
    "package",
    "packages",
    "pkg",
    "bag",
    "bags",
    "bunch",
    "bunches",
    "head",
    "heads",
    "slice",
    "slices",
    "piece",
    "pieces",
    "stick",
    "sticks",
    "sprig",
    "sprigs",
    "leaf",
    "leaves",
}

PREP_WORDS = {
    "fresh",
    "dried",
    "chopped",
    "diced",
    "minced",
    "sliced",
    "grated",
    "shredded",
    "crushed",
    "boneless",
    "skinless",
    "large",
    "small",
    "medium",
    "organic",
    "optional",
    "to",
    "taste",
    "for",
    "serving",
    "plus",
    "more",
}

PRODUCE = {
    "onion",
    "garlic",
    "tomato",
    "lettuce",
    "spinach",
    "carrot",
    "potato",
    "pepper",
    "bell pepper",
    "lemon",
    "lime",
    "apple",
    "banana",
    "cilantro",
    "parsley",
    "basil",
    "avocado",
    "cucumber",
    "broccoli",
    "mushroom",
    "ginger",
    "scallion",
    "green onion",
    "celery",
    "zucchini",
    "corn",
    "cabbage",
    "kale",
    "berry",
    "orange",
    "herb",
    "jalapeno",
    "jalapeño",
    "chili pepper",
    "shallot",
    "leek",
    "asparagus",
    "cauliflower",
    "sweet potato",
    "green bean",
    "pea",
    "salad",
    "arugula",
    "mint",
    "thyme sprig",
    "rosemary sprig",
}

MEAT = {
    "chicken",
    "beef",
    "pork",
    "turkey",
    "bacon",
    "sausage",
    "salmon",
    "fish",
    "shrimp",
    "lamb",
    "steak",
    "ham",
    "cod",
    "tuna",
    "tilapia",
    "crab",
    "scallop",
    "meat",
    "brisket",
    "ribs",
}

DAIRY = {
    "milk",
    "cheese",
    "butter",
    "yogurt",
    "cream",
    "egg",
    "sour cream",
    "mozzarella",
    "cheddar",
    "parmesan",
    "parmigiano",
    "feta",
    "ricotta",
    "half and half",
    "buttermilk",
    "cream cheese",
}

SPICES = {
    "salt",
    "pepper",
    "cumin",
    "paprika",
    "oregano",
    "chili",
    "chile",
    "soy sauce",
    "vinegar",
    "oil",
    "olive oil",
    "mustard",
    "ketchup",
    "mayo",
    "mayonnaise",
    "honey",
    "spice",
    "cinnamon",
    "thyme",
    "rosemary",
    "curry",
    "salsa",
    "hot sauce",
    "seasoning",
    "garlic powder",
    "onion powder",
    "red pepper",
    "bay leaf",
    "vanilla",
    "worcestershire",
    "fish sauce",
    "sesame oil",
    "maple syrup",
}

PANTRY = {
    "rice",
    "pasta",
    "flour",
    "sugar",
    "bread",
    "tortilla",
    "bean",
    "broth",
    "stock",
    "noodle",
    "oat",
    "cereal",
    "peanut",
    "coconut milk",
    "tomato paste",
    "chickpea",
    "lentil",
    "quinoa",
    "couscous",
    "breadcrumb",
    "panko",
    "cracker",
    "penne",
    "spaghetti",
    "macaroni",
    "soybean",
    "tofu",
    "nut",
    "almond",
    "walnut",
    "raisin",
    "chocolate",
    "cocoa",
    "baking powder",
    "baking soda",
    "yeast",
    "cornstarch",
    "corn starch",
    "tomato sauce",
    "diced tomatoes",
    "canned",
}

AMOUNT_RE = re.compile(
    r"""
    ^\s*
    (?P<amount>
        (?:\d+\s+\d+/\d+)
        |(?:\d+/\d+)
        |(?:\d+(?:\.\d+)?)
        |(?:[½⅓⅔¼¾⅛])
    )
    \s*
    (?P<rest>.*)$
    """,
    re.VERBOSE,
)
UNIT_RE = re.compile(
    r"^(?P<unit>" + "|".join(sorted(UNITS, key=len, reverse=True)) + r")\b\.?\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
FRACTIONS = {"½": 0.5, "⅓": 1 / 3, "⅔": 2 / 3, "¼": 0.25, "¾": 0.75, "⅛": 0.125}


def normalize_name(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", name.lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if cleaned.endswith("es") and cleaned[:-2] in {"tomato", "potato"}:
        cleaned = cleaned[:-2]
    elif cleaned.endswith("s") and not cleaned.endswith("ss") and len(cleaned) > 3:
        singular = cleaned[:-1]
        if singular in PRODUCE or singular in MEAT or singular in DAIRY or singular in PANTRY:
            cleaned = singular
    return cleaned


def parse_ingredient_line(line: str) -> tuple[str, str]:
    text = re.sub(r"\s+", " ", (line or "").strip())
    if not text:
        return "", ""
    match = AMOUNT_RE.match(text)
    if not match:
        return "", text
    amount = match.group("amount")
    rest = match.group("rest").strip(" ,")
    unit_match = UNIT_RE.match(rest)
    if unit_match:
        amount = f"{amount} {unit_match.group('unit')}".strip()
        rest = unit_match.group("rest").strip(" ,")
    rest = re.sub(r"^(of)\s+", "", rest, flags=re.IGNORECASE)
    return amount, rest or text


def search_query_for(name: str) -> str:
    """Turn a recipe ingredient into a short grocery name like 'chicken breast'."""
    text = name or ""
    text = re.sub(r"\([^)]*\)", " ", text)
    amount, parsed = parse_ingredient_line(text)
    text = parsed or text
    text = re.sub(r"[^A-Za-z0-9\s]", " ", text)
    words = [word for word in text.lower().split() if word not in UNITS and word not in PREP_WORDS]
    query = " ".join(words).strip()
    return query or normalize_name(name) or name.strip()


def categorize(name: str) -> str:
    key = normalize_name(name)
    haystack = f" {key} "
    for section, words in (
        ("Meat & Seafood", MEAT),
        ("Dairy", DAIRY),
        ("Spices & Condiments", SPICES),
        ("Produce", PRODUCE),
        ("Pantry", PANTRY),
    ):
        for word in sorted(words, key=len, reverse=True):
            if f" {word} " in haystack or key == word or key.endswith(f" {word}") or key.startswith(f"{word} "):
                return section
    return "Other"


def _parse_number(value: str) -> float | None:
    value = value.strip()
    if value in FRACTIONS:
        return FRACTIONS[value]
    if " " in value and "/" in value:
        whole, frac = value.split(" ", 1)
        try:
            num, den = frac.split("/", 1)
            return float(whole) + (float(num) / float(den))
        except ValueError:
            return None
    if "/" in value:
        try:
            num, den = value.split("/", 1)
            return float(num) / float(den)
        except ValueError:
            return None
    try:
        return float(value)
    except ValueError:
        return None


def combine_amounts(amounts: list[str]) -> str:
    cleaned = [amount.strip() for amount in amounts if amount and amount.strip()]
    if not cleaned:
        return ""
    parsed: list[tuple[float, str]] = []
    for amount in cleaned:
        match = re.match(r"^(\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?|[½⅓⅔¼¾⅛])\s*(.*)$", amount)
        if not match:
            return " + ".join(dict.fromkeys(cleaned))
        number = _parse_number(match.group(1))
        if number is None:
            return " + ".join(dict.fromkeys(cleaned))
        parsed.append((number, match.group(2).strip().lower()))
    units = {unit for _, unit in parsed}
    if len(units) != 1:
        return " + ".join(dict.fromkeys(cleaned))
    total = sum(number for number, _ in parsed)
    unit = parsed[0][1]
    pretty = str(int(total)) if total.is_integer() else f"{total:.2f}".rstrip("0").rstrip(".")
    return f"{pretty} {unit}".strip()


def aggregate_ingredients(rows: list[dict]) -> list[dict]:
    grouped: dict[str, dict] = {}
    for row in rows:
        name = (row.get("name") or "").strip()
        if not name:
            continue
        key = normalize_name(name)
        item = grouped.setdefault(
            key,
            {
                "key": f"ing:{key}",
                "name": name,
                "amounts": [],
                "dinners": [],
                "section": categorize(name),
                "search_query": search_query_for(name),
            },
        )
        if row.get("amount"):
            item["amounts"].append(row["amount"])
        dinner = row.get("dinner")
        if dinner and dinner not in item["dinners"]:
            item["dinners"].append(dinner)
        if len(name) < len(item["name"]):
            item["name"] = name
    items = []
    for item in grouped.values():
        items.append(
            {
                "key": item["key"],
                "name": item["name"],
                "amount": combine_amounts(item["amounts"]),
                "dinners": item["dinners"],
                "section": item["section"],
                "search_query": item["search_query"],
                "manual": False,
            }
        )
    items.sort(key=lambda item: (SECTIONS.index(item["section"]), item["name"].lower()))
    return items


def group_by_section(items: list[dict]) -> list[dict]:
    buckets: dict[str, list[dict]] = defaultdict(list)
    for item in items:
        buckets[item["section"]].append(item)
    return [{"section": section, "items": buckets[section]} for section in SECTIONS if buckets[section]]
