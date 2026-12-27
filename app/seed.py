from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Recipe, RecipeIngredient, Store
from app.settings_store import get_setting, set_setting
from app.stores import SEEDED_STORES

STARTER_RECIPES = (
    {
        "title": "Sheet-pan chicken and vegetables",
        "servings": "4",
        "notes": "A weeknight tray bake.",
        "instructions": "Heat the oven to 425°F. Toss chicken, potatoes, broccoli, and onion with olive oil, salt, and pepper. Roast 25 to 30 minutes, until the chicken is cooked through.",
        "ingredients": (
            ("1.5 lb", "chicken breast"),
            ("1 lb", "potatoes"),
            ("1 head", "broccoli"),
            ("1", "onion"),
            ("2 tbsp", "olive oil"),
            ("1 tsp", "salt"),
            ("1/2 tsp", "pepper"),
        ),
    },
    {
        "title": "Weeknight pasta with tomato sauce",
        "servings": "4",
        "notes": "Keep a box of pasta in the pantry.",
        "instructions": "Boil the pasta. Warm olive oil, garlic, and tomato sauce in a skillet. Toss with pasta and finish with basil and parmesan.",
        "ingredients": (
            ("12 oz", "pasta"),
            ("24 oz", "tomato sauce"),
            ("3 cloves", "garlic"),
            ("2 tbsp", "olive oil"),
            ("1/4 cup", "basil"),
            ("1/4 cup", "parmesan"),
        ),
    },
    {
        "title": "Beef tacos",
        "servings": "4",
        "instructions": "Brown the beef with onion and taco seasoning. Warm the tortillas and serve with lettuce, tomato, cheese, and salsa.",
        "ingredients": (
            ("1 lb", "ground beef"),
            ("1", "onion"),
            ("8", "tortillas"),
            ("2 cups", "lettuce"),
            ("1", "tomato"),
            ("1 cup", "cheddar cheese"),
            ("1/2 cup", "salsa"),
        ),
    },
    {
        "title": "Salmon, rice, and green beans",
        "servings": "4",
        "instructions": "Cook the rice. Roast salmon with olive oil, lemon, salt, and pepper. Steam the green beans and serve together.",
        "ingredients": (
            ("4", "salmon fillets"),
            ("1.5 cups", "rice"),
            ("12 oz", "green beans"),
            ("1", "lemon"),
            ("1 tbsp", "olive oil"),
            ("1 tsp", "salt"),
        ),
    },
    {
        "title": "Vegetable stir-fry",
        "servings": "4",
        "instructions": "Stir-fry chicken or tofu with broccoli, pepper, and carrot. Add soy sauce and garlic, then serve over rice.",
        "ingredients": (
            ("1 lb", "chicken breast"),
            ("2 cups", "broccoli"),
            ("1", "bell pepper"),
            ("2", "carrots"),
            ("3 tbsp", "soy sauce"),
            ("2 cloves", "garlic"),
            ("1.5 cups", "rice"),
        ),
    },
)


def ensure_seeded_stores(db: Session) -> None:
    """Add newly seeded stores to existing databases without restoring stores the user removed."""
    existing = {store.slug for store in db.scalars(select(Store)).all()}
    remembered = {slug for slug in get_setting(db, "seeded_store_slugs").split(",") if slug}
    for item in SEEDED_STORES:
        slug = item["slug"]
        if slug in existing:
            remembered.add(slug)
            continue
        if slug in remembered:
            continue
        db.add(Store(**item, enabled=True))
        remembered.add(slug)
    set_setting(db, "seeded_store_slugs", ",".join(sorted(remembered)))


def seed_if_empty(db: Session) -> None:
    if db.scalar(select(Store.id).limit(1)) is None:
        for item in SEEDED_STORES:
            db.add(Store(**item, enabled=True))
        db.flush()
    ensure_seeded_stores(db)
    if db.scalar(select(Recipe.id).limit(1)) is None:
        for recipe in STARTER_RECIPES:
            row = Recipe(
                title=recipe["title"],
                servings=recipe.get("servings"),
                notes=recipe.get("notes"),
                instructions=recipe.get("instructions"),
                source_name="Starter library",
            )
            db.add(row)
            db.flush()
            for index, (amount, name) in enumerate(recipe["ingredients"]):
                db.add(
                    RecipeIngredient(
                        recipe_id=row.id,
                        name=name,
                        amount=amount,
                        sort_order=index,
                    )
                )
    db.commit()
