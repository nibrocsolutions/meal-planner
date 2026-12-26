"""Extract a recipe from a photo with optional vision API, then local Tesseract OCR."""

from __future__ import annotations

import base64
import io
import json
import re
from typing import Any

import httpx
from PIL import Image, ImageEnhance, ImageFilter, ImageOps, UnidentifiedImageError

from app.ingredients import parse_ingredient_line

MAX_IMAGE_BYTES = 15 * 1024 * 1024
MIN_READABLE_LETTERS = 8
ALLOWED_CONTENT_TYPES = {
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
    "image/gif",
    "image/heic",
    "image/heif",
    "image/bmp",
    "application/octet-stream",
}

INGREDIENT_HEADINGS = {
    "ingredient",
    "ingredients",
    "ingredient list",
    "what you need",
    "what you'll need",
    "what you’ll need",
    "you will need",
    "you'll need",
    "you’ll need",
}
INSTRUCTION_HEADINGS = {
    "direction",
    "directions",
    "instruction",
    "instructions",
    "method",
    "methods",
    "step",
    "steps",
    "preparation",
    "how to make",
    "how to prepare",
    "procedure",
    "cooking instructions",
    "to make",
}
NOTE_HEADINGS = {
    "note",
    "notes",
    "tip",
    "tips",
    "cook's notes",
    "cooks notes",
    "cook’s notes",
}
SKIP_TITLES = {
    "recipe",
    "recipes",
    "cookbook",
    "dinner",
    "ingredients",
    "directions",
    "instructions",
    "method",
}

BULLET_RE = re.compile(r"^[\s]*([•●○▪▫■□‣∙·\-\*\u2022\u25E6\u25AA]+|\u2013|\u2014)\s+")
STEP_RE = re.compile(r"^\s*(?:step\s*)?\d+\s*[\.\)\:\-]\s+\S", re.IGNORECASE)
HEADING_CLEAN_RE = re.compile(r"[^a-z0-9'’\s]+")
SERVINGS_RE = re.compile(
    r"(?:serves|servings?|yield|makes)\s*:?\s*(\d+(?:\s*(?:-|–|to)\s*\d+)?)",
    re.IGNORECASE,
)
TIME_RE = re.compile(
    r"(?P<label>prep(?:aration)?(?:\s*time)?|cook(?:ing)?(?:\s*time)?|total(?:\s*time)?|ready in)"
    r"\s*:?\s*(?P<value>\d+\s*(?:hours?|hrs?|h|minutes?|mins?|m)"
    r"(?:\s*(?:and\s*)?\d+\s*(?:minutes?|mins?|m))?)",
    re.IGNORECASE,
)
UNIT_HINT_RE = re.compile(
    r"\b(cups?|tbsps?|tsps?|tablespoons?|teaspoons?|ounces?|oz|lbs?|pounds?|"
    r"grams?|kg|ml|liters?|litres?|cloves?|cans?|pinch(?:es)?|dash(?:es)?|"
    r"packages?|pkg|bags?|bunch(?:es)?|heads?|slices?|sticks?|sprigs?|"
    r"handfuls?)\b",
    re.IGNORECASE,
)
FRACTION_SPACE_RE = re.compile(r"(\d+)\s*/\s*(\d+)")
PAGE_RE = re.compile(r"^(page|pg\.?|chapter)\s+\d+", re.IGNORECASE)


class RecipeScanError(Exception):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def validate_image_bytes(data: bytes, content_type: str | None = None) -> Image.Image:
    if not data:
        raise RecipeScanError("Choose a recipe photo to scan.")
    if len(data) > MAX_IMAGE_BYTES:
        raise RecipeScanError("That image is too large. Use a photo under 15 MB.")
    kind = (content_type or "").split(";")[0].strip().lower()
    if kind and kind not in ALLOWED_CONTENT_TYPES and not kind.startswith("image/"):
        raise RecipeScanError("Upload a photo of the recipe, such as a JPEG or PNG.")
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except UnidentifiedImageError as exc:
        raise RecipeScanError("That file is not a readable image. Try a JPEG or PNG photo.") from exc
    except OSError as exc:
        raise RecipeScanError("That image could not be opened. Try another photo.") from exc
    if image.width < 8 or image.height < 8:
        raise RecipeScanError("That image is too small to read a recipe from.")
    return image


def preprocess_for_ocr(image: Image.Image) -> Image.Image:
    prepared = ImageOps.exif_transpose(image) or image
    prepared = prepared.convert("L")
    prepared = ImageOps.autocontrast(prepared)
    prepared = ImageEnhance.Contrast(prepared).enhance(1.7)
    prepared = prepared.filter(ImageFilter.SHARPEN)
    longest = max(prepared.size)
    if longest < 1200:
        scale = 1200 / longest
        prepared = prepared.resize(
            (max(1, int(prepared.width * scale)), max(1, int(prepared.height * scale))),
            Image.Resampling.LANCZOS,
        )
    elif longest > 2400:
        scale = 2400 / longest
        prepared = prepared.resize(
            (max(1, int(prepared.width * scale)), max(1, int(prepared.height * scale))),
            Image.Resampling.LANCZOS,
        )
    return prepared


def ocr_image(image: Image.Image) -> str:
    try:
        import pytesseract
    except ImportError as exc:
        raise RecipeScanError("Recipe scanning is not installed on this server.", 500) from exc
    prepared = preprocess_for_ocr(image)
    try:
        text = pytesseract.image_to_string(prepared, config="--psm 6")
    except pytesseract.TesseractNotFoundError as exc:
        raise RecipeScanError("Tesseract OCR is not installed on this server.", 500) from exc
    except Exception as exc:
        raise RecipeScanError("Could not read that recipe photo. Try a clearer picture.") from exc
    return (text or "").strip()


def readable_text(text: str) -> bool:
    letters = re.findall(r"[A-Za-z]", text or "")
    return len(letters) >= MIN_READABLE_LETTERS


def parse_recipe_text(text: str) -> dict[str, Any]:
    raw = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [_clean_line(line) for line in raw.split("\n")]
    lines = [line for line in lines if line]
    servings = _find_servings(raw)
    prep_time = _find_prep_time(raw)

    sections = _split_sections(lines)
    title = _find_title(lines, sections)
    ingredients = [
        _ingredient_from_line(line)
        for line in sections["ingredients"]
        if not _is_meta_line(line) and not _heading_key(line)
    ]
    ingredients = [item for item in ingredients if item["name"]]
    instructions = "\n".join(
        _strip_step_prefix(line) if _looks_like_step(line) else line
        for line in sections["instructions"]
        if not _is_meta_line(line)
    ).strip()
    notes = "\n".join(sections["notes"]).strip()

    if not ingredients and not instructions:
        guessed_ingredients, guessed_instructions = _guess_without_headings(lines, title)
        ingredients = guessed_ingredients
        instructions = guessed_instructions

    if prep_time and prep_time.lower() not in (notes or "").lower():
        notes = f"{notes}\nPrep time: {prep_time}".strip() if notes else f"Prep time: {prep_time}"

    return {
        "title": title,
        "ingredients": ingredients,
        "instructions": instructions,
        "notes": notes,
        "servings": servings,
        "prep_time": prep_time,
        "raw_text": raw.strip(),
    }


def extract_recipe_from_image(
    data: bytes,
    content_type: str | None = None,
    vision: dict[str, str] | None = None,
) -> dict[str, Any]:
    image = validate_image_bytes(data, content_type)
    vision = vision or {}
    if _vision_configured(vision):
        try:
            parsed = _extract_with_vision(image, data, content_type, vision)
            if parsed and (parsed.get("title") or parsed.get("ingredients") or parsed.get("instructions") or readable_text(parsed.get("raw_text") or "")):
                parsed["method"] = "vision"
                return parsed
        except Exception:
            pass

    raw_text = ocr_image(image)
    if not readable_text(raw_text):
        raise RecipeScanError("No readable text was found in that image. Try a clearer photo of the recipe.")
    parsed = parse_recipe_text(raw_text)
    parsed["method"] = "ocr"
    parsed["raw_text"] = raw_text
    return parsed


def normalize_vision_payload(payload: dict[str, Any], raw_text: str = "") -> dict[str, Any]:
    ingredients_in = payload.get("ingredients") or []
    ingredients: list[dict[str, str | None]] = []
    if isinstance(ingredients_in, str):
        ingredients_in = [line for line in ingredients_in.split("\n") if line.strip()]
    for item in ingredients_in:
        if isinstance(item, dict):
            name = str(item.get("name") or item.get("ingredient") or "").strip()
            amount = item.get("amount") or item.get("measure") or item.get("quantity")
            amount = str(amount).strip() if amount else None
            if not name and amount:
                parsed_amount, parsed_name = parse_ingredient_line(amount)
                name = parsed_name
                amount = parsed_amount or amount
            if name:
                ingredients.append({"name": name[:200], "amount": (amount[:80] if amount else None)})
        else:
            parsed = _ingredient_from_line(str(item))
            if parsed["name"]:
                ingredients.append(parsed)

    instructions = payload.get("instructions") or payload.get("directions") or payload.get("method") or ""
    if isinstance(instructions, list):
        instructions = "\n".join(str(step).strip() for step in instructions if str(step).strip())
    notes = payload.get("notes") or ""
    if isinstance(notes, list):
        notes = "\n".join(str(item).strip() for item in notes if str(item).strip())
    servings = payload.get("servings") or payload.get("yield")
    prep_time = payload.get("prep_time") or payload.get("prepTime")
    title = str(payload.get("title") or payload.get("name") or "").strip()
    raw = raw_text or str(payload.get("raw_text") or "").strip()
    if not raw:
        raw = "\n".join(
            part
            for part in (
                title,
                f"Servings: {servings}" if servings else "",
                "Ingredients:",
                "\n".join(
                    f"{item['amount']} {item['name']}".strip() if item.get("amount") else item["name"]
                    for item in ingredients
                ),
                "Instructions:",
                str(instructions).strip(),
                str(notes).strip(),
            )
            if part
        )
    result = {
        "title": title[:200],
        "ingredients": ingredients,
        "instructions": str(instructions).strip(),
        "notes": str(notes).strip(),
        "servings": str(servings).strip() if servings else None,
        "prep_time": str(prep_time).strip() if prep_time else None,
        "raw_text": raw,
    }
    if result["prep_time"] and result["prep_time"].lower() not in (result["notes"] or "").lower():
        extra = f"Prep time: {result['prep_time']}"
        result["notes"] = f"{result['notes']}\n{extra}".strip() if result["notes"] else extra
    return result


def _vision_configured(vision: dict[str, str]) -> bool:
    return bool((vision.get("base_url") or "").strip() and (vision.get("api_key") or "").strip())


def _extract_with_vision(
    image: Image.Image,
    original: bytes,
    content_type: str | None,
    vision: dict[str, str],
) -> dict[str, Any]:
    jpeg = _to_jpeg_bytes(image)
    b64 = base64.b64encode(jpeg).decode("ascii")
    base_url = vision["base_url"].rstrip("/")
    model = (vision.get("model") or "").strip() or "gpt-4o-mini"
    prompt = (
        "Extract the recipe from this image. Return strict JSON only with keys "
        "title, ingredients, instructions, notes, servings, prep_time. "
        "ingredients must be an array of objects with amount and name. "
        "instructions should be a single string with one step per line. "
        "If a field is missing, use an empty string or empty array."
    )
    body = {
        "model": model,
        "temperature": 0,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                ],
            }
        ],
    }
    headers = {
        "Authorization": f"Bearer {vision['api_key']}",
        "Content-Type": "application/json",
    }
    response = httpx.post(f"{base_url}/chat/completions", json=body, headers=headers, timeout=45.0)
    response.raise_for_status()
    data = response.json()
    content = (
        data.get("choices", [{}])[0]
        .get("message", {})
        .get("content", "")
    )
    payload = _parse_json_content(content)
    raw_text = ""
    try:
        raw_text = ocr_image(image)
    except RecipeScanError:
        raw_text = ""
    parsed = normalize_vision_payload(payload, raw_text=raw_text)
    if not parsed["title"] and not parsed["ingredients"] and not parsed["instructions"]:
        raise RecipeScanError("The vision service did not return a recipe.")
    return parsed


def _to_jpeg_bytes(image: Image.Image) -> bytes:
    prepared = ImageOps.exif_transpose(image) or image
    if prepared.mode not in {"RGB", "L"}:
        prepared = prepared.convert("RGB")
    elif prepared.mode == "L":
        prepared = prepared.convert("RGB")
    buffer = io.BytesIO()
    prepared.save(buffer, format="JPEG", quality=88)
    return buffer.getvalue()


def _parse_json_content(content: Any) -> dict[str, Any]:
    if isinstance(content, list):
        content = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in content
        )
    text = str(content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            raise RecipeScanError("The vision service returned an unreadable recipe.")
        payload = json.loads(match.group(0))
    if not isinstance(payload, dict):
        raise RecipeScanError("The vision service returned an unreadable recipe.")
    return payload


def _clean_line(line: str) -> str:
    text = (line or "").replace("\u00a0", " ").replace("ﬁ", "fi").replace("ﬂ", "fl")
    text = FRACTION_SPACE_RE.sub(r"\1/\2", text)
    text = re.sub(r"[ \t]+", " ", text).strip()
    text = text.strip(" |")
    return text


def _heading_key(line: str) -> str | None:
    cleaned = HEADING_CLEAN_RE.sub(" ", line.lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" :")
    if cleaned in INGREDIENT_HEADINGS:
        return "ingredients"
    if cleaned in INSTRUCTION_HEADINGS:
        return "instructions"
    if cleaned in NOTE_HEADINGS:
        return "notes"
    return None


def _strip_bullet(line: str) -> str:
    return BULLET_RE.sub("", line).strip()


def _strip_step_prefix(line: str) -> str:
    return re.sub(r"^\s*(?:step\s*)?\d+\s*[\.\)\:\-]\s+", "", line, flags=re.IGNORECASE).strip() or line


def _is_meta_line(line: str) -> bool:
    if SERVINGS_RE.search(line) or TIME_RE.search(line):
        return True
    if PAGE_RE.match(line):
        return True
    return False


def _looks_like_step(line: str) -> bool:
    if not STEP_RE.match(line):
        return False
    rest = _strip_step_prefix(line)
    if UNIT_HINT_RE.search(rest) and parse_ingredient_line(rest)[0]:
        return False
    return True


def _looks_like_ingredient(line: str) -> bool:
    if _heading_key(line) or _is_meta_line(line) or _looks_like_step(line):
        return False
    cleaned = _strip_bullet(line)
    if not cleaned:
        return False
    amount, name = parse_ingredient_line(cleaned)
    if amount:
        return True
    if UNIT_HINT_RE.search(cleaned):
        return True
    if re.search(r"\bto taste\b", cleaned, re.IGNORECASE):
        return True
    if BULLET_RE.match(line) and len(cleaned.split()) <= 8 and not cleaned.endswith("."):
        return True
    return False


def _ingredient_from_line(line: str) -> dict[str, str | None]:
    cleaned = _strip_bullet(line)
    cleaned = _strip_step_prefix(cleaned) if STEP_RE.match(line) else cleaned
    amount, name = parse_ingredient_line(cleaned)
    name = (name or cleaned).strip(" -•")
    return {"name": name[:200], "amount": amount[:80] if amount else None}


def _find_servings(text: str) -> str | None:
    match = SERVINGS_RE.search(text or "")
    if not match:
        return None
    return match.group(1).replace("–", "-").strip()


def _find_prep_time(text: str) -> str | None:
    match = TIME_RE.search(text or "")
    if not match:
        return None
    label = re.sub(r"\s+", " ", match.group("label")).strip()
    value = re.sub(r"\s+", " ", match.group("value")).strip()
    if label.lower().startswith("prep"):
        return value
    return f"{label}: {value}"


def _split_sections(lines: list[str]) -> dict[str, list[str]]:
    sections = {"ingredients": [], "instructions": [], "notes": [], "preamble": []}
    current = "preamble"
    found_heading = False
    for line in lines:
        heading = _heading_key(line)
        if heading:
            current = heading
            found_heading = True
            continue
        if current == "preamble":
            sections["preamble"].append(line)
        else:
            sections[current].append(line)
    if not found_heading:
        sections["ingredients"] = []
        sections["instructions"] = []
        sections["notes"] = []
    return sections


def _find_title(lines: list[str], sections: dict[str, list[str]]) -> str:
    candidates = sections["preamble"] or lines
    for line in candidates:
        if _heading_key(line) or _is_meta_line(line) or _looks_like_ingredient(line) or _looks_like_step(line):
            continue
        cleaned = _strip_bullet(line)
        if cleaned.lower() in SKIP_TITLES:
            continue
        if len(cleaned) < 2:
            continue
        return cleaned[:200]
    return ""


def _guess_without_headings(lines: list[str], title: str) -> tuple[list[dict[str, str | None]], str]:
    ingredients: list[dict[str, str | None]] = []
    instructions: list[str] = []
    mode = "seek"
    for line in lines:
        if title and line == title:
            continue
        if _heading_key(line) or _is_meta_line(line):
            continue
        if mode != "instructions" and _looks_like_ingredient(line):
            ingredients.append(_ingredient_from_line(line))
            mode = "ingredients"
            continue
        if ingredients and (_looks_like_step(line) or mode == "ingredients" or mode == "instructions"):
            instructions.append(_strip_step_prefix(line) if _looks_like_step(line) else line)
            mode = "instructions"
            continue
        if not ingredients and not _looks_like_ingredient(line):
            # Keep looking; leftover preamble lines after the title are ignored until ingredients start.
            continue
    return ingredients, "\n".join(instructions).strip()
