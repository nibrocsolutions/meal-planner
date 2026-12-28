from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.ingredients import aggregate_ingredients, group_by_section, search_query_for
from app.models import (
    DinnerOutSpot,
    MealPlan,
    Recipe,
    RecipeIngredient,
    ShoppingCheck,
    ShoppingManualItem,
)

MEAL_TYPES = {"breakfast", "lunch", "dinner", "snack"}
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def week_start_for(day: date) -> date:
    return day - timedelta(days=day.weekday())


def parse_meal_type(value: str | None) -> str:
    meal_type = (value or "dinner").strip().lower()
    if meal_type not in MEAL_TYPES:
        raise HTTPException(status_code=422, detail="Meal type must be breakfast, lunch, dinner, or snack.")
    return meal_type


def recipe_out(recipe: Recipe) -> dict:
    return {
        "id": recipe.id,
        "title": recipe.title,
        "image_url": recipe.image_url,
        "source_url": recipe.source_url,
        "source_name": recipe.source_name,
        "servings": recipe.servings,
        "instructions": recipe.instructions,
        "notes": recipe.notes,
        "ingredients": [
            {"id": item.id, "name": item.name, "amount": item.amount, "sort_order": item.sort_order}
            for item in recipe.ingredients
        ],
    }


def get_recipe(db: Session, recipe_id: int) -> Recipe:
    recipe = db.scalar(
        select(Recipe).options(selectinload(Recipe.ingredients)).where(Recipe.id == recipe_id)
    )
    if recipe is None:
        raise HTTPException(status_code=404, detail="That recipe is not in the library.")
    return recipe


def list_recipes(db: Session) -> list[dict]:
    recipes = db.scalars(select(Recipe).options(selectinload(Recipe.ingredients)).order_by(Recipe.title)).all()
    return [recipe_out(recipe) for recipe in recipes]


def _replace_ingredients(recipe: Recipe, ingredients: list) -> None:
    recipe.ingredients.clear()
    for index, item in enumerate(ingredients):
        name = item.name if hasattr(item, "name") else item["name"]
        amount = item.amount if hasattr(item, "amount") else item.get("amount")
        recipe.ingredients.append(RecipeIngredient(name=name, amount=amount, sort_order=index))


def create_recipe(db: Session, payload) -> dict:
    recipe = Recipe(
        title=payload.title,
        image_url=payload.image_url,
        source_url=payload.source_url,
        source_name=payload.source_name,
        servings=payload.servings,
        instructions=payload.instructions,
        notes=payload.notes,
    )
    _replace_ingredients(recipe, payload.ingredients)
    db.add(recipe)
    db.commit()
    db.refresh(recipe)
    return recipe_out(get_recipe(db, recipe.id))


def update_recipe(db: Session, recipe_id: int, payload) -> dict:
    recipe = get_recipe(db, recipe_id)
    data = payload.model_dump(exclude_unset=True)
    ingredients = data.pop("ingredients", None)
    for key, value in data.items():
        setattr(recipe, key, value)
    if ingredients is not None:
        _replace_ingredients(recipe, payload.ingredients)
    recipe.updated_at = datetime.utcnow()
    db.commit()
    return recipe_out(get_recipe(db, recipe_id))


def delete_recipe(db: Session, recipe_id: int) -> None:
    recipe = get_recipe(db, recipe_id)
    db.delete(recipe)
    db.commit()


def save_online_recipe(db: Session, payload) -> Recipe:
    source_url = (payload.source_url or "").strip() or None
    existing = None
    if source_url:
        existing = db.scalar(
            select(Recipe).options(selectinload(Recipe.ingredients)).where(Recipe.source_url == source_url)
        )
    if existing:
        return existing
    created = create_recipe(db, payload)
    return get_recipe(db, created["id"])


def meal_out(meal: MealPlan | None) -> dict | None:
    if meal is None:
        return None
    recipe = meal.recipe
    return {
        "id": meal.id,
        "date": meal.plan_date.isoformat(),
        "meal_type": meal.meal_type,
        "recipe_id": meal.recipe_id,
        "title": meal.title,
        "notes": meal.notes,
        "image_url": recipe.image_url if recipe else None,
        "recipe": recipe_out(recipe) if recipe else None,
        "plan_kind": meal.plan_kind or "home",
        "dining_style": meal.dining_style,
        "reservation_note": meal.reservation_note,
        "menu_url": meal.menu_url,
        "spot_id": meal.spot_id,
    }


def get_meal(db: Session, plan_date: date, meal_type: str) -> MealPlan | None:
    return db.scalar(
        select(MealPlan)
        .options(selectinload(MealPlan.recipe).selectinload(Recipe.ingredients))
        .where(MealPlan.plan_date == plan_date, MealPlan.meal_type == meal_type)
    )


def week_plan(db: Session, start: date, meal_type: str = "dinner") -> dict:
    meal_type = parse_meal_type(meal_type)
    monday = week_start_for(start)
    days = []
    for offset in range(7):
        day = monday + timedelta(days=offset)
        meal = get_meal(db, day, meal_type)
        days.append(
            {
                "date": day.isoformat(),
                "weekday": WEEKDAYS[day.weekday()],
                "meal": meal_out(meal),
            }
        )
    return {
        "start": monday.isoformat(),
        "end": (monday + timedelta(days=6)).isoformat(),
        "meal_type": meal_type,
        "days": days,
    }


def write_meal(db: Session, plan_date: date, payload) -> dict:
    meal_type = parse_meal_type(payload.meal_type)
    plan_kind = getattr(payload, "plan_kind", "home") or "home"
    recipe = None
    spot = None
    title = (payload.title or "").strip()
    if plan_kind == "out":
        if payload.spot_id:
            spot = db.get(DinnerOutSpot, payload.spot_id)
            if spot is None:
                raise HTTPException(status_code=404, detail="That Dinner Out spot is not saved.")
            title = title or spot.name
        if not title:
            raise HTTPException(status_code=422, detail="Enter a restaurant or takeout spot.")
        if payload.save_spot:
            spot = DinnerOutSpot(
                name=title,
                dining_style=payload.dining_style or (spot.dining_style if spot else "takeout"),
                menu_url=payload.menu_url or (spot.menu_url if spot else None),
                notes=payload.notes or (spot.notes if spot else None),
            )
            db.add(spot)
            db.flush()
    elif payload.recipe_id:
        recipe = get_recipe(db, payload.recipe_id)
        title = title or recipe.title
    elif payload.save_recipe and title:
        recipe = Recipe(title=title, notes=payload.notes, source_name="Custom dinner")
        _replace_ingredients(recipe, payload.ingredients)
        db.add(recipe)
        db.flush()
    if not title:
        raise HTTPException(status_code=422, detail="Pick a recipe or enter a dinner name.")
    meal = get_meal(db, plan_date, meal_type)
    if meal is None:
        meal = MealPlan(plan_date=plan_date, meal_type=meal_type, title=title)
        db.add(meal)
    meal.recipe_id = recipe.id if recipe else None
    meal.title = title
    meal.notes = payload.notes
    meal.plan_kind = plan_kind
    meal.dining_style = (payload.dining_style or (spot.dining_style if spot else None)) if plan_kind == "out" else None
    meal.reservation_note = payload.reservation_note if plan_kind == "out" else None
    meal.menu_url = (payload.menu_url or (spot.menu_url if spot else None)) if plan_kind == "out" else None
    meal.spot_id = spot.id if spot else None
    db.commit()
    return meal_out(get_meal(db, plan_date, meal_type))


def delete_meal(db: Session, plan_date: date, meal_type: str) -> None:
    meal = get_meal(db, plan_date, parse_meal_type(meal_type))
    if meal is None:
        raise HTTPException(status_code=404, detail="No dinner is planned for that day.")
    db.delete(meal)
    db.commit()


def move_meal(db: Session, plan_date: date, payload) -> dict:
    meal_type = parse_meal_type(payload.meal_type)
    source = get_meal(db, plan_date, meal_type)
    if source is None:
        raise HTTPException(status_code=404, detail="No dinner is planned for that day.")
    target = get_meal(db, payload.to_date, meal_type)
    if target is None:
        target = MealPlan(plan_date=payload.to_date, meal_type=meal_type, title=source.title)
        db.add(target)
    target.recipe_id = source.recipe_id
    target.title = source.title
    target.notes = source.notes
    target.plan_kind = source.plan_kind
    target.dining_style = source.dining_style
    target.reservation_note = source.reservation_note
    target.menu_url = source.menu_url
    target.spot_id = source.spot_id
    if not payload.copy:
        db.delete(source)
    db.commit()
    return {
        "from": meal_out(get_meal(db, plan_date, meal_type)),
        "to": meal_out(get_meal(db, payload.to_date, meal_type)),
    }


def clear_week(db: Session, start: date, meal_type: str = "dinner") -> dict:
    meal_type = parse_meal_type(meal_type)
    monday = week_start_for(start)
    sunday = monday + timedelta(days=6)
    meals = db.scalars(
        select(MealPlan).where(
            MealPlan.meal_type == meal_type,
            MealPlan.plan_date >= monday,
            MealPlan.plan_date <= sunday,
        )
    ).all()
    for meal in meals:
        db.delete(meal)
    db.commit()
    return week_plan(db, monday, meal_type)


def _checked_map(db: Session, week_start: date) -> dict[str, bool]:
    rows = db.scalars(select(ShoppingCheck).where(ShoppingCheck.week_start == week_start)).all()
    return {row.item_key: row.checked for row in rows}


def shopping_list(db: Session, start: date, meal_type: str = "dinner") -> dict:
    meal_type = parse_meal_type(meal_type)
    monday = week_start_for(start)
    sunday = monday + timedelta(days=6)
    meals = db.scalars(
        select(MealPlan)
        .options(selectinload(MealPlan.recipe).selectinload(Recipe.ingredients))
        .where(
            MealPlan.meal_type == meal_type,
            MealPlan.plan_date >= monday,
            MealPlan.plan_date <= sunday,
        )
        .order_by(MealPlan.plan_date)
    ).all()
    rows = []
    dinners = []
    for meal in meals:
        dinners.append({"date": meal.plan_date.isoformat(), "title": meal.title, "plan_kind": meal.plan_kind})
        if meal.plan_kind == "out":
            continue
        if meal.recipe:
            for ingredient in meal.recipe.ingredients:
                rows.append(
                    {
                        "name": ingredient.name,
                        "amount": ingredient.amount,
                        "dinner": meal.title,
                    }
                )
        else:
            rows.append({"name": meal.title, "amount": "", "dinner": meal.title})
    items = aggregate_ingredients(rows)
    manuals = db.scalars(select(ShoppingManualItem).order_by(ShoppingManualItem.id)).all()
    for manual in manuals:
        items.append(
            {
                "key": f"manual:{manual.id}",
                "name": manual.name,
                "amount": "",
                "dinners": [],
                "section": "Other",
                "search_query": search_query_for(manual.name),
                "manual": True,
                "manual_id": manual.id,
            }
        )
    checks = _checked_map(db, monday)
    for item in items:
        item["checked"] = bool(checks.get(item["key"]))
    unchecked = sum(1 for item in items if not item["checked"])
    return {
        "start": monday.isoformat(),
        "end": sunday.isoformat(),
        "meal_type": meal_type,
        "dinners": dinners,
        "items": items,
        "sections": group_by_section(items),
        "unchecked_count": unchecked,
        "copy_text": shopping_copy_text(items),
    }


def shopping_copy_text(items: list[dict]) -> str:
    lines: list[str] = []
    current = None
    for section in group_by_section(items):
        if current:
            lines.append("")
        current = section["section"]
        lines.append(section["section"])
        for item in section["items"]:
            mark = "[x]" if item.get("checked") else "[ ]"
            amount = f"{item['amount']} " if item.get("amount") else ""
            dinners = f" — {', '.join(item['dinners'])}" if item.get("dinners") else ""
            lines.append(f"{mark} {amount}{item['name']}{dinners}")
    return "\n".join(lines).strip()


def set_check(db: Session, week_start: date, item_key: str, checked: bool) -> dict:
    monday = week_start_for(week_start)
    if item_key.startswith("manual:"):
        manual_id = int(item_key.split(":", 1)[1])
        manual = db.get(ShoppingManualItem, manual_id)
        if manual is None:
            raise HTTPException(status_code=404, detail="That item is not on the list.")
    row = db.scalar(
        select(ShoppingCheck).where(ShoppingCheck.week_start == monday, ShoppingCheck.item_key == item_key)
    )
    if row is None:
        row = ShoppingCheck(week_start=monday, item_key=item_key, checked=checked)
        db.add(row)
    else:
        row.checked = checked
    db.commit()
    return shopping_list(db, monday)


def add_manual_item(db: Session, start: date, name: str) -> dict:
    return add_manual_items(db, start, [name])


def _clear_manual_checks(db: Session, item_key: str) -> None:
    for row in db.scalars(select(ShoppingCheck).where(ShoppingCheck.item_key == item_key)).all():
        db.delete(row)


def _existing_manual_names(db: Session) -> set[str]:
    return {item.name.strip().lower() for item in db.scalars(select(ShoppingManualItem)).all()}


def add_manual_items(db: Session, start: date, names: list[str]) -> dict:
    monday = week_start_for(start)
    existing = _existing_manual_names(db)
    for name in names:
        cleaned = name.strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in existing:
            continue
        item = ShoppingManualItem(name=cleaned)
        db.add(item)
        db.flush()
        # SQLite can reuse a deleted item id, so clear any leftover weekly checks first.
        _clear_manual_checks(db, f"manual:{item.id}")
        existing.add(key)
    db.commit()
    return shopping_list(db, monday)


def delete_manual_item(db: Session, item_id: int, start: date) -> dict:
    item = db.get(ShoppingManualItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="That item is not on the list.")
    _clear_manual_checks(db, f"manual:{item.id}")
    db.delete(item)
    db.commit()
    return shopping_list(db, start)


def spot_out(spot: DinnerOutSpot) -> dict:
    return {
        "id": spot.id,
        "name": spot.name,
        "dining_style": spot.dining_style,
        "menu_url": spot.menu_url,
        "notes": spot.notes,
    }


def list_spots(db: Session) -> list[dict]:
    spots = db.scalars(select(DinnerOutSpot).order_by(DinnerOutSpot.name)).all()
    return [spot_out(spot) for spot in spots]


def create_spot(db: Session, payload) -> dict:
    spot = DinnerOutSpot(
        name=payload.name,
        dining_style=payload.dining_style,
        menu_url=payload.menu_url,
        notes=payload.notes,
    )
    db.add(spot)
    db.commit()
    db.refresh(spot)
    return spot_out(spot)


def update_spot(db: Session, spot_id: int, payload) -> dict:
    spot = db.get(DinnerOutSpot, spot_id)
    if spot is None:
        raise HTTPException(status_code=404, detail="That Dinner Out spot is not saved.")
    data = payload.model_dump(exclude_unset=True)
    if "dining_style" in data and data["dining_style"]:
        style = data["dining_style"].strip().lower()
        if style not in {"dine-in", "takeout", "delivery"}:
            raise HTTPException(status_code=422, detail="Style must be dine-in, takeout, or delivery.")
        data["dining_style"] = style
    for key, value in data.items():
        setattr(spot, key, value)
    db.commit()
    db.refresh(spot)
    return spot_out(spot)


def delete_spot(db: Session, spot_id: int) -> None:
    spot = db.get(DinnerOutSpot, spot_id)
    if spot is None:
        raise HTTPException(status_code=404, detail="That Dinner Out spot is not saved.")
    db.delete(spot)
    db.commit()


def shopping_ntfy_message(payload: dict) -> str:
    unchecked = [item for item in payload["items"] if not item.get("checked")]
    if not unchecked:
        return "The grocery list is clear. Nothing left to buy."
    lines = [f"Grocery list for week of {payload['start']}", ""]
    for item in unchecked:
        amount = f"{item['amount']} " if item.get("amount") else ""
        lines.append(f"- {amount}{item['name']}")
    return "\n".join(lines).strip()
