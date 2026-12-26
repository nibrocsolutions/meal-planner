import io
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont

from app.recipe_scan import parse_recipe_text

COOKBOOK = """
Grandma's Apple Crisp

Serves 6
Prep time: 20 minutes

Ingredients
- 4 cups sliced apples
- 1/2 cup brown sugar
- 1 tsp cinnamon
- 3/4 cup oats
- 1/2 cup flour
- 1/3 cup butter

Directions
1. Preheat oven to 350°F.
2. Toss apples with sugar and cinnamon.
3. Mix oats, flour, and butter; sprinkle on top.
4. Bake 40 minutes.

Notes
Best served warm with ice cream.
"""

CARD_NO_HEADINGS = """
Weeknight Tacos

1 lb ground beef
1 packet taco seasoning
8 taco shells
1 cup shredded cheese
2 cups lettuce

Brown the beef in a skillet.
Stir in seasoning and a splash of water.
Warm the shells and fill with beef, cheese, and lettuce.
"""

MESSY = """
  LEMON   PASTA


INGREDIENTS:
•  8 oz   spaghetti
•  2 tbsp olive oil
•  3 cloves garlic
•  1 lemon
•  1/4 cup parmesan

METHOD:
Boil pasta until al dente.
Saute garlic in oil.
Toss with lemon zest, juice, and cheese.
"""

FRACTIONS = """
Buttermilk Pancakes
Servings: 4

Ingredients
1 1/2 cups flour
1/2 tsp salt
2 tbsp sugar
1 cup buttermilk

Instructions
Whisk the dry ingredients.
Stir in buttermilk until just combined.
Cook on a hot griddle.
"""


def _names(parsed):
    return [item["name"].lower() for item in parsed["ingredients"]]


def test_parser_cookbook_with_headings():
    parsed = parse_recipe_text(COOKBOOK)
    assert parsed["title"] == "Grandma's Apple Crisp"
    assert parsed["servings"] == "6"
    assert parsed["prep_time"] == "20 minutes"
    names = _names(parsed)
    assert any("apple" in name for name in names)
    assert any("brown sugar" in name for name in names)
    assert any(item["amount"] and "1/2" in item["amount"] for item in parsed["ingredients"])
    assert "Preheat oven" in parsed["instructions"]
    assert "ice cream" in parsed["notes"]
    assert "4 cups sliced apples" in parsed["raw_text"]


def test_parser_recipe_card_without_headings():
    parsed = parse_recipe_text(CARD_NO_HEADINGS)
    assert parsed["title"] == "Weeknight Tacos"
    names = _names(parsed)
    assert any("ground beef" in name for name in names)
    assert any("taco shells" in name for name in names)
    assert "Brown the beef" in parsed["instructions"]
    assert "taco seasoning" in parsed["raw_text"]


def test_parser_messy_whitespace_bullets_and_fractions():
    parsed = parse_recipe_text(MESSY)
    assert parsed["title"] == "LEMON PASTA"
    names = _names(parsed)
    assert any("spaghetti" in name for name in names)
    assert any("garlic" in name for name in names)
    garlic = next(item for item in parsed["ingredients"] if "garlic" in item["name"].lower())
    assert garlic["amount"] and "3" in garlic["amount"]
    oil = next(item for item in parsed["ingredients"] if "olive oil" in item["name"].lower())
    assert oil["amount"] and "tbsp" in oil["amount"]
    assert "Boil pasta" in parsed["instructions"]


def test_parser_mixed_fractions_and_instructions_heading():
    parsed = parse_recipe_text(FRACTIONS)
    assert parsed["title"] == "Buttermilk Pancakes"
    assert parsed["servings"] == "4"
    flour = next(item for item in parsed["ingredients"] if "flour" in item["name"].lower())
    assert flour["amount"] and "1 1/2" in flour["amount"]
    salt = next(item for item in parsed["ingredients"] if "salt" in item["name"].lower())
    assert salt["amount"] and "1/2" in salt["amount"]
    assert "hot griddle" in parsed["instructions"]


def _recipe_image_bytes(text: str = "Tomato Soup\nIngredients\n2 cups tomatoes") -> bytes:
    image = Image.new("RGB", (900, 700), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 36)
    except OSError:
        font = ImageFont.load_default()
    draw.multiline_text((40, 40), text, fill="black", font=font, spacing=10)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_scrape_image_uses_ocr_and_returns_parsed_recipe(client):
    image = _recipe_image_bytes()
    with patch("app.recipe_scan.ocr_image", return_value=COOKBOOK):
        response = client.post(
            "/api/recipes/scrape-image",
            files={"file": ("recipe.png", image, "image/png")},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["method"] == "ocr"
    assert body["title"] == "Grandma's Apple Crisp"
    assert body["ingredients"]
    assert body["raw_text"]
    assert "apple" in body["ingredients"][0]["name"].lower() or any(
        "apple" in item["name"].lower() for item in body["ingredients"]
    )


def test_scrape_image_uses_vision_when_configured(client):
    client.put(
        "/api/admin/vision",
        json={
            "base_url": "https://api.openai.com/v1",
            "api_key": "secret-vision-key",
            "model": "gpt-4o-mini",
        },
    )
    image = _recipe_image_bytes()
    vision_result = {
        "title": "Vision Chili",
        "ingredients": [{"name": "beans", "amount": "2 cans"}],
        "instructions": "Simmer.",
        "notes": "",
        "servings": "4",
        "prep_time": None,
        "raw_text": "Vision Chili",
        "method": "vision",
    }
    with patch("app.recipe_scan._extract_with_vision", return_value=vision_result) as mocked:
        response = client.post(
            "/api/recipes/scrape-image",
            files={"file": ("recipe.png", image, "image/png")},
        )
    assert response.status_code == 200
    assert response.json()["method"] == "vision"
    assert response.json()["title"] == "Vision Chili"
    mocked.assert_called_once()


def test_scrape_image_falls_back_to_ocr_when_vision_fails(client):
    client.put(
        "/api/admin/vision",
        json={
            "base_url": "https://api.openai.com/v1",
            "api_key": "secret-vision-key",
            "model": "gpt-4o-mini",
        },
    )
    image = _recipe_image_bytes()
    with patch("app.recipe_scan._extract_with_vision", side_effect=RuntimeError("nope")):
        with patch("app.recipe_scan.ocr_image", return_value=COOKBOOK):
            response = client.post(
                "/api/recipes/scrape-image",
                files={"file": ("recipe.png", image, "image/png")},
            )
    assert response.status_code == 200
    assert response.json()["method"] == "ocr"
    assert response.json()["title"] == "Grandma's Apple Crisp"


def test_scrape_image_rejects_non_image_and_blank_photo(client):
    bad = client.post(
        "/api/recipes/scrape-image",
        files={"file": ("notes.txt", b"this is not an image", "text/plain")},
    )
    assert bad.status_code == 422
    assert "image" in bad.json()["detail"].lower() or "photo" in bad.json()["detail"].lower()

    blank = Image.new("RGB", (200, 200), "white")
    buffer = io.BytesIO()
    blank.save(buffer, format="PNG")
    with patch("app.recipe_scan.ocr_image", return_value="   "):
        empty = client.post(
            "/api/recipes/scrape-image",
            files={"file": ("blank.png", buffer.getvalue(), "image/png")},
        )
    assert empty.status_code == 422
    assert "readable text" in empty.json()["detail"].lower()


def test_admin_vision_settings_do_not_leak_api_key(client):
    empty = client.get("/api/admin/vision")
    assert empty.status_code == 200
    assert empty.json()["vision_api_key_set"] is False
    assert "api_key" not in empty.json()
    assert "secret" not in str(empty.json()).lower()

    saved = client.put(
        "/api/admin/vision",
        json={
            "base_url": "https://api.x.ai/v1",
            "api_key": "xai-secret-key-do-not-leak",
            "model": "grok-2-vision-1212",
        },
    )
    assert saved.status_code == 200
    body = saved.json()
    assert body["base_url"] == "https://api.x.ai/v1"
    assert body["model"] == "grok-2-vision-1212"
    assert body["vision_api_key_set"] is True
    assert body["configured"] is True
    dumped = str(body)
    assert "xai-secret-key-do-not-leak" not in dumped
    assert "api_key" not in body

    again = client.get("/api/admin/vision")
    assert again.json()["vision_api_key_set"] is True
    assert "xai-secret-key-do-not-leak" not in str(again.json())
    assert "api_key" not in again.json()

    kept = client.put(
        "/api/admin/vision",
        json={"base_url": "https://api.x.ai/v1", "model": "grok-2-vision-1212"},
    )
    assert kept.json()["vision_api_key_set"] is True

    cleared = client.put(
        "/api/admin/vision",
        json={
            "base_url": "https://api.x.ai/v1",
            "model": "grok-2-vision-1212",
            "clear_api_key": True,
        },
    )
    assert cleared.json()["vision_api_key_set"] is False
    assert cleared.json()["configured"] is False


def test_ui_remove_actions_require_standard_confirmation():
    js = Path("app/static/js/app.js").read_text(encoding="utf-8")
    html_css = Path("app/static/css/app.css").read_text(encoding="utf-8")
    assert "Are you sure you want to remove this?" in js
    assert "function confirmRemove" in js
    assert 'id="confirm-cancel"' in js
    assert 'id="confirm-remove"' in js
    assert ">Cancel<" in js
    assert ">Remove<" in js
    assert "confirm-dialog" in html_css

    delete_calls = [
        '`/api/week/${button.dataset.remove}?meal_type=dinner`, { method: "DELETE" }',
        '`/api/week?start=${state.weekStart}&meal_type=dinner`, { method: "DELETE" }',
        '`/api/shopping/manual/${button.dataset.delManual}`, { method: "DELETE" }',
        '`/api/dinner-out/${button.dataset.delSpot}`, { method: "DELETE" }',
        '`/api/reminders/custom/${button.dataset.delReminder}`, { method: "DELETE" }',
        '`/api/stores/${button.dataset.delStore}`, { method: "DELETE" }',
        '`/api/recipes/${recipe.id}`, { method: "DELETE" }',
    ]
    for marker in delete_calls:
        index = js.find(marker)
        assert index != -1, marker
        window = js[max(0, index - 180) : index]
        assert "confirmRemove" in window, marker

    assert js.count('method: "DELETE"') == 7
    assert js.count("await confirmRemove()") == 7
    assert "Scan / Upload Recipe Image" in js
    assert 'accept="image/*"' in js
    assert "Reading recipe from image..." in js
    assert "Raw extracted text" in js
