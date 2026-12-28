from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

MEAL = {
    "idMeal": "52771",
    "strMeal": "Spicy Arrabiata Penne",
    "strMealThumb": "https://example.com/penne.jpg",
    "strInstructions": "Boil the pasta.",
    "strSource": "https://example.com/penne",
    "strIngredient1": "penne rigate",
    "strMeasure1": "1 pound",
    "strIngredient2": "garlic",
    "strMeasure2": "3 cloves",
}

JSONLD_HTML = """
<html><head>
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "Recipe",
  "name": "Lemon Chicken",
  "recipeYield": "4",
  "recipeIngredient": ["2 lbs chicken breast", "1 lemon"],
  "recipeInstructions": [{"@type": "HowToStep", "text": "Roast until done."}]
}
</script>
</head></html>
"""


def monday() -> str:
    today = date.today()
    start = today - timedelta(days=today.weekday())
    return start.isoformat()


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    home = client.get("/")
    assert home.status_code == 200
    assert "Meal Planner" in home.text
    admin = client.get("/admin")
    assert admin.status_code == 200


def test_week_dinner_crud_and_move(client):
    start = monday()
    recipes = client.get("/api/recipes").json()
    recipe_id = recipes[0]["id"]
    saved = client.put(
        f"/api/week/{start}",
        json={"meal_type": "dinner", "recipe_id": recipe_id},
    )
    assert saved.status_code == 200
    assert saved.json()["title"] == recipes[0]["title"]

    week = client.get(f"/api/week?start={start}").json()
    assert week["meal_type"] == "dinner"
    assert week["days"][0]["meal"]["recipe_id"] == recipe_id

    next_day = (date.fromisoformat(start) + timedelta(days=1)).isoformat()
    moved = client.post(
        f"/api/week/{start}/move",
        json={"to_date": next_day, "meal_type": "dinner", "copy": False},
    )
    assert moved.status_code == 200
    week = client.get(f"/api/week?start={start}").json()
    assert week["days"][0]["meal"] is None
    assert week["days"][1]["meal"]["title"] == recipes[0]["title"]

    copied = client.post(
        f"/api/week/{next_day}/move",
        json={"to_date": start, "meal_type": "dinner", "copy": True},
    )
    assert copied.status_code == 200
    week = client.get(f"/api/week?start={start}").json()
    assert week["days"][0]["meal"]["title"] == recipes[0]["title"]
    assert week["days"][1]["meal"]["title"] == recipes[0]["title"]

    deleted = client.delete(f"/api/week/{start}?meal_type=dinner")
    assert deleted.status_code == 200
    week = client.get(f"/api/week?start={start}").json()
    assert week["days"][0]["meal"] is None


def test_meal_type_extensibility(client):
    start = monday()
    dinner = client.put(f"/api/week/{start}", json={"title": "Tacos", "meal_type": "dinner"})
    breakfast = client.put(f"/api/week/{start}", json={"title": "Oatmeal", "meal_type": "breakfast"})
    assert dinner.status_code == 200
    assert breakfast.status_code == 200
    dinners = client.get(f"/api/week?start={start}&meal_type=dinner").json()
    breakfasts = client.get(f"/api/week?start={start}&meal_type=breakfast").json()
    assert dinners["days"][0]["meal"]["title"] == "Tacos"
    assert breakfasts["days"][0]["meal"]["title"] == "Oatmeal"
    defaulted = client.get(f"/api/week?start={start}").json()
    assert defaulted["meal_type"] == "dinner"


def test_recipe_library_crud(client):
    created = client.post(
        "/api/recipes",
        json={
            "title": "Tomato soup",
            "servings": "2",
            "notes": "Use the immersion blender.",
            "ingredients": [{"name": "tomato", "amount": "4"}],
        },
    )
    assert created.status_code == 201
    recipe_id = created.json()["id"]
    updated = client.patch(
        f"/api/recipes/{recipe_id}",
        json={"servings": "3", "ingredients": [{"name": "tomato", "amount": "6"}]},
    )
    assert updated.status_code == 200
    assert updated.json()["servings"] == "3"
    assert updated.json()["ingredients"][0]["amount"] == "6"
    deleted = client.delete(f"/api/recipes/{recipe_id}")
    assert deleted.status_code == 204
    missing = client.get(f"/api/recipes/{recipe_id}")
    assert missing.status_code == 404


def test_online_search_and_assign(client):
    def fake_fetch(url, params=None):
        if "search.php" in url:
            return {"meals": [MEAL]}
        if "filter.php" in url:
            return {"meals": []}
        return {"meals": [MEAL]}

    with patch("app.online.fetch_json", side_effect=fake_fetch):
        found = client.get("/api/recipes/search?q=arrabiata")
    assert found.status_code == 200
    result = found.json()["results"][0]
    assert result["title"] == "Spicy Arrabiata Penne"
    assert result["ingredients"][0]["name"] == "penne rigate"

    start = monday()
    assigned = client.post(
        f"/api/week/{start}/from-online",
        json={"meal_type": "dinner", "recipe": result},
    )
    assert assigned.status_code == 200
    assert assigned.json()["title"] == "Spicy Arrabiata Penne"
    library = client.get("/api/recipes").json()
    assert any(item["title"] == "Spicy Arrabiata Penne" for item in library)


def test_jsonld_import_and_blocked_page(client):
    with patch("app.online.fetch_text", return_value=JSONLD_HTML):
        imported = client.post("/api/recipes/import", json={"url": "https://example.com/lemon-chicken"})
    assert imported.status_code == 200
    body = imported.json()
    assert body["title"] == "Lemon Chicken"
    assert body["ingredients"][0]["name"]
    assert "chicken" in body["ingredients"][0]["name"]

    with patch("app.online.fetch_text", return_value="<html><body>No recipe here</body></html>"):
        failed = client.post("/api/recipes/import", json={"url": "https://example.com/plain"})
    assert failed.status_code == 422
    assert "schema.org/Recipe" in failed.json()["detail"]


def test_shopping_list_aggregation_checkoff_and_manual(client):
    start = monday()
    first = client.post(
        "/api/recipes",
        json={
            "title": "Garlic pasta",
            "ingredients": [
                {"name": "garlic", "amount": "2 cloves"},
                {"name": "pasta", "amount": "8 oz"},
            ],
        },
    ).json()
    second = client.post(
        "/api/recipes",
        json={
            "title": "Garlic chicken",
            "ingredients": [
                {"name": "garlic", "amount": "3 cloves"},
                {"name": "chicken breast", "amount": "1 lb"},
            ],
        },
    ).json()
    client.put(f"/api/week/{start}", json={"recipe_id": first["id"], "meal_type": "dinner"})
    next_day = (date.fromisoformat(start) + timedelta(days=1)).isoformat()
    client.put(f"/api/week/{next_day}", json={"recipe_id": second["id"], "meal_type": "dinner"})

    shopping = client.get(f"/api/shopping?start={start}").json()
    garlic = next(item for item in shopping["items"] if item["name"] == "garlic")
    assert garlic["amount"] == "5 cloves"
    assert set(garlic["dinners"]) == {"Garlic pasta", "Garlic chicken"}
    assert garlic["section"] in {"Produce", "Spices & Condiments"}
    assert garlic["search_query"] == "garlic"

    checked = client.put(
        "/api/shopping/check",
        json={"week_start": start, "item_key": garlic["key"], "checked": True},
    )
    assert checked.status_code == 200
    garlic = next(item for item in checked.json()["items"] if item["name"] == "garlic")
    assert garlic["checked"] is True

    extra = client.post("/api/shopping/manual", json={"name": "Paper towels", "week_start": start})
    assert extra.status_code == 200
    towels = next(item for item in extra.json()["items"] if item["name"] == "Paper towels")
    assert towels["manual"] is True
    again = client.get(f"/api/shopping?start={start}").json()
    assert any(item["name"] == "Paper towels" for item in again["items"])
    assert "Paper towels" in again["copy_text"]


def test_manual_items_carry_over_and_checks_are_weekly(client):
    start = monday()
    next_week = (date.fromisoformat(start) + timedelta(days=7)).isoformat()
    added = client.post("/api/shopping/manual", json={"name": "Paper towels", "week_start": start})
    assert added.status_code == 200
    towels = next(item for item in added.json()["items"] if item["name"] == "Paper towels")
    checked = client.put(
        "/api/shopping/check",
        json={"week_start": start, "item_key": towels["key"], "checked": True},
    )
    assert checked.status_code == 200
    towels = next(item for item in checked.json()["items"] if item["name"] == "Paper towels")
    assert towels["checked"] is True

    later = client.get(f"/api/shopping?start={next_week}").json()
    carried = next(item for item in later["items"] if item["name"] == "Paper towels")
    assert carried["manual"] is True
    assert carried["checked"] is False
    assert "stores" not in later
    assert "store_id" not in carried

    again = client.post("/api/shopping/manual", json={"name": "paper towels", "week_start": next_week})
    names = [item["name"] for item in again.json()["items"] if item.get("manual")]
    assert names.count("Paper towels") == 1

    removed = client.delete(f"/api/shopping/manual/{carried['manual_id']}?start={next_week}")
    assert removed.status_code == 200
    assert all(item["name"] != "Paper towels" for item in removed.json()["items"])


def test_store_and_recipe_scan_endpoints_are_gone(client):
    assert client.get("/api/stores").status_code == 404
    assert client.post("/api/recipes/scrape-image").status_code in {404, 405}
    assert client.get("/api/admin/vision").status_code == 404
    js = Path("app/static/js/app.js").read_text(encoding="utf-8")
    assert "Scan / Upload Recipe Image" not in js
    assert "Group by store" not in js
    assert "/api/stores" not in js


def test_existing_weekly_manual_items_become_one_running_list(client):
    from sqlalchemy import text

    from app.database import engine
    from app.migrate import migrate_schema

    start = monday()
    next_week = (date.fromisoformat(start) + timedelta(days=7)).isoformat()
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE IF EXISTS shopping_manual_items"))
        connection.execute(
            text(
                """
                CREATE TABLE shopping_manual_items (
                    id INTEGER NOT NULL PRIMARY KEY,
                    week_start DATE NOT NULL,
                    name VARCHAR(200) NOT NULL,
                    checked BOOLEAN NOT NULL,
                    created_at DATETIME NOT NULL
                )
                """
            )
        )
        connection.execute(
            text(
                "INSERT INTO shopping_manual_items (id, week_start, name, checked, created_at) "
                "VALUES (1, :start, 'Honey', 1, '2026-01-01 00:00:00'), "
                "(2, :next_week, 'honey', 0, '2026-01-08 00:00:00'), "
                "(3, :start, 'Paper towels', 0, '2026-01-01 00:00:00')"
            ),
            {"start": start, "next_week": next_week},
        )
        connection.execute(
            text(
                "INSERT INTO shopping_checks (week_start, item_key, checked) "
                "VALUES (:start, 'manual:1', 1), (:next_week, 'manual:2', 1)"
            ),
            {"start": start, "next_week": next_week},
        )
        connection.execute(
            text(
                """
                CREATE TABLE stores (
                    id INTEGER NOT NULL PRIMARY KEY,
                    slug VARCHAR(80) NOT NULL,
                    name VARCHAR(120) NOT NULL,
                    enabled BOOLEAN NOT NULL,
                    search_url_template VARCHAR(400) NOT NULL,
                    sort_order INTEGER NOT NULL
                )
                """
            )
        )
    migrate_schema(engine)
    this_week = client.get(f"/api/shopping?start={start}").json()
    manuals = [item for item in this_week["items"] if item.get("manual")]
    assert sorted(item["name"] for item in manuals) == ["Honey", "Paper towels"]
    honey = next(item for item in manuals if item["name"] == "Honey")
    assert honey["checked"] is True
    later = client.get(f"/api/shopping?start={next_week}").json()
    honey_later = next(item for item in later["items"] if item["name"] == "Honey")
    assert honey_later["checked"] is True
    with engine.begin() as connection:
        tables = {row[0] for row in connection.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
    assert "stores" not in tables


def test_dinner_out_spots_and_night_add_no_shopping_items(client):
    created = client.post(
        "/api/dinner-out",
        json={
            "name": "Chipotle",
            "dining_style": "takeout",
            "menu_url": "https://www.chipotle.com",
            "notes": "Burrito bowls",
        },
    )
    assert created.status_code == 201
    spot_id = created.json()["id"]
    listed = client.get("/api/dinner-out").json()
    assert any(spot["name"] == "Chipotle" for spot in listed)

    start = monday()
    assigned = client.put(
        f"/api/week/{start}",
        json={
            "meal_type": "dinner",
            "plan_kind": "out",
            "spot_id": spot_id,
            "dining_style": "takeout",
            "reservation_note": "Pickup at 6:30",
        },
    )
    assert assigned.status_code == 200
    meal = assigned.json()
    assert meal["plan_kind"] == "out"
    assert meal["title"] == "Chipotle"
    assert meal["dining_style"] == "takeout"
    assert meal["reservation_note"] == "Pickup at 6:30"

    next_day = (date.fromisoformat(start) + timedelta(days=1)).isoformat()
    one_off = client.put(
        f"/api/week/{next_day}",
        json={
            "meal_type": "dinner",
            "plan_kind": "out",
            "title": "Local pizza",
            "dining_style": "dine-in",
            "save_spot": True,
        },
    )
    assert one_off.status_code == 200
    spots = client.get("/api/dinner-out").json()
    assert any(spot["name"] == "Local pizza" for spot in spots)

    shopping = client.get(f"/api/shopping?start={start}").json()
    generated = [item for item in shopping["items"] if not item.get("manual")]
    assert generated == []

    updated = client.patch(f"/api/dinner-out/{spot_id}", json={"dining_style": "delivery"})
    assert updated.json()["dining_style"] == "delivery"
    deleted = client.delete(f"/api/dinner-out/{spot_id}")
    assert deleted.status_code == 204


def test_dinner_out_reminder_text(client):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.database import SessionLocal
    from app.reminders import dinner_message

    start = monday()
    client.put(
        f"/api/week/{start}",
        json={"meal_type": "dinner", "plan_kind": "out", "title": "Chipotle", "dining_style": "takeout"},
    )
    db = SessionLocal()
    try:
        message = dinner_message(db, date.fromisoformat(start))
    finally:
        db.close()
    assert message == "Tonight: Dinner Out — Chipotle (Takeout)"
