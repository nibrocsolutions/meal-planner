from datetime import date, timedelta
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


def test_stores_seed_search_links_assign_and_filter(client):
    stores = client.get("/api/stores").json()
    names = [store["name"] for store in stores]
    assert names == ["Harris Teeter", "Whole Foods", "Trader Joe's", "Aldi", "Publix", "Costco"]
    assert all("{query}" in store["search_url_template"] for store in stores)

    start = monday()
    recipe = client.post(
        "/api/recipes",
        json={
            "title": "Chicken dinner",
            "ingredients": [{"name": "boneless chicken breast", "amount": "2 lbs"}],
        },
    ).json()
    client.put(f"/api/week/{start}", json={"recipe_id": recipe["id"]})
    shopping = client.get(f"/api/shopping?start={start}").json()
    item = next(row for row in shopping["items"] if "chicken" in row["name"])
    assert item["search_query"] == "chicken breast"
    from app.ingredients import search_query_for
    assert search_query_for("1 lb ground beef") == "ground beef"
    assert search_query_for("2 lbs boneless chicken breast") == "chicken breast"
    urls = {link["name"]: link["url"] for link in item["store_links"]}
    assert "harristeeter.com/search?query=chicken+breast" in urls["Harris Teeter"]
    assert "wholefoodsmarket.com/grocery/search?k=chicken+breast" in urls["Whole Foods"]
    assert "traderjoes.com/home/search?q=chicken+breast" in urls["Trader Joe's"]
    assert "aldi.us/store/aldi/s?k=chicken+breast" in urls["Aldi"]
    assert "publix.com/search?searchTerm=chicken+breast" in urls["Publix"]
    assert "costco.com/s?keyword=chicken+breast" in urls["Costco"]

    aldi = next(store for store in stores if store["name"] == "Aldi")
    assigned = client.put(
        "/api/shopping/assign",
        json={"week_start": start, "item_key": item["key"], "store_id": aldi["id"]},
    )
    assert assigned.status_code == 200
    filtered = client.get(f"/api/shopping?start={start}&store_id={aldi['id']}").json()
    assert filtered["items"]
    assert all(row["store_id"] == aldi["id"] for row in filtered["items"])

    toggled = client.patch(f"/api/stores/{aldi['id']}", json={"enabled": False})
    assert toggled.json()["enabled"] is False
    shopping = client.get(f"/api/shopping?start={start}").json()
    item = next(row for row in shopping["items"] if "chicken" in row["name"])
    assert all(link["name"] != "Aldi" for link in item["store_links"])

    created = client.post(
        "/api/stores",
        json={
            "name": "Food Lion",
            "search_url_template": "https://www.foodlion.com/search?q={query}",
        },
    )
    assert created.status_code == 201


def test_existing_database_gains_costco_without_restoring_removed_stores(client):
    from app.database import SessionLocal
    from app.models import Store
    from app.seed import seed_if_empty
    from sqlalchemy import select

    stores = client.get("/api/stores").json()
    costco = next(store for store in stores if store["name"] == "Costco")
    deleted = client.delete(f"/api/stores/{costco['id']}")
    assert deleted.status_code == 204

    db = SessionLocal()
    try:
        seed_if_empty(db)
        names = [store.name for store in db.scalars(select(Store).order_by(Store.sort_order)).all()]
    finally:
        db.close()
    assert "Costco" not in names

    db = SessionLocal()
    try:
        costco_row = db.scalar(select(Store).where(Store.slug == "publix"))
        assert costco_row is not None
        # Simulate an older database that never received Costco or the seed marker.
        from app.settings_store import set_setting

        set_setting(db, "seeded_store_slugs", "harris-teeter,whole-foods,trader-joes,aldi,publix")
        db.commit()
        seed_if_empty(db)
        names = [store.name for store in db.scalars(select(Store).order_by(Store.sort_order)).all()]
    finally:
        db.close()
    assert names[-1] == "Costco"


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


def test_store_check_is_honest_when_blocked(client):
    stores = client.get("/api/stores").json()
    store_id = stores[0]["id"]

    class FakeResponse:
        status_code = 403
        text = "Access Denied"

    with patch("app.stores.httpx.get", return_value=FakeResponse()):
        result = client.post("/api/stores/check", json={"store_id": store_id, "item_name": "2 lbs chicken breast"})
    assert result.status_code == 200
    body = result.json()
    assert body["available"] is None
    assert body["status"] == "blocked"
    assert "search" in body["message"].lower()
    assert body["query"] == "chicken breast"
