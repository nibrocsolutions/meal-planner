from datetime import date

from pydantic import BaseModel, Field, field_validator


class IngredientIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    amount: str | None = Field(default=None, max_length=80)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Each ingredient needs a name.")
        return cleaned


class RecipeIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    image_url: str | None = None
    source_url: str | None = None
    source_name: str | None = None
    servings: str | None = None
    instructions: str | None = None
    notes: str | None = None
    ingredients: list[IngredientIn] = Field(default_factory=list)

    @field_validator("title")
    @classmethod
    def strip_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Give the recipe a name.")
        return cleaned


class RecipeUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    image_url: str | None = None
    source_url: str | None = None
    source_name: str | None = None
    servings: str | None = None
    instructions: str | None = None
    notes: str | None = None
    ingredients: list[IngredientIn] | None = None


class MealWrite(BaseModel):
    meal_type: str = "dinner"
    recipe_id: int | None = None
    title: str | None = None
    notes: str | None = None
    save_recipe: bool = False
    ingredients: list[IngredientIn] = Field(default_factory=list)
    plan_kind: str = "home"
    dining_style: str | None = None
    reservation_note: str | None = None
    menu_url: str | None = None
    spot_id: int | None = None
    save_spot: bool = False

    @field_validator("plan_kind")
    @classmethod
    def known_kind(cls, value: str) -> str:
        cleaned = (value or "home").strip().lower()
        if cleaned not in {"home", "out"}:
            raise ValueError("Choose a home dinner or Dinner Out.")
        return cleaned

    @field_validator("dining_style")
    @classmethod
    def known_style(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        cleaned = value.strip().lower()
        if cleaned not in {"dine-in", "takeout", "delivery"}:
            raise ValueError("Style must be dine-in, takeout, or delivery.")
        return cleaned


class DinnerOutSpotIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    dining_style: str = "takeout"
    menu_url: str | None = None
    notes: str | None = None

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Give the restaurant a name.")
        return cleaned

    @field_validator("dining_style")
    @classmethod
    def known_style(cls, value: str) -> str:
        cleaned = (value or "takeout").strip().lower()
        if cleaned not in {"dine-in", "takeout", "delivery"}:
            raise ValueError("Style must be dine-in, takeout, or delivery.")
        return cleaned


class DinnerOutSpotUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    dining_style: str | None = None
    menu_url: str | None = None
    notes: str | None = None


class MealMove(BaseModel):
    to_date: date
    meal_type: str = "dinner"
    copy: bool = False


class OnlineAssign(BaseModel):
    meal_type: str = "dinner"
    recipe: RecipeIn


class ImportUrl(BaseModel):
    url: str = Field(min_length=8, max_length=1000)


class ManualItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    week_start: date | None = None
    store_id: int | None = None


class ManualItemsIn(BaseModel):
    names: list[str] = Field(min_length=1, max_length=30)
    week_start: date | None = None
    store_id: int | None = None

    @field_validator("names")
    @classmethod
    def clean_names(cls, value: list[str]) -> list[str]:
        cleaned = []
        for name in value:
            text = (name or "").strip()
            if not text:
                continue
            if len(text) > 200:
                raise ValueError("Each grocery item needs a shorter name.")
            cleaned.append(text)
        if not cleaned:
            raise ValueError("Say or type at least one grocery item.")
        return cleaned


class CheckIn(BaseModel):
    week_start: date
    item_key: str
    checked: bool


class AssignStoreIn(BaseModel):
    week_start: date
    item_key: str
    store_id: int | None = None


class StoreIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    search_url_template: str = Field(min_length=8, max_length=400)
    enabled: bool = True
    sort_order: int | None = None

    @field_validator("search_url_template")
    @classmethod
    def template_has_query(cls, value: str) -> str:
        cleaned = value.strip()
        if "{query}" not in cleaned:
            raise ValueError("The search URL needs a {query} placeholder.")
        if not cleaned.startswith("http://") and not cleaned.startswith("https://"):
            raise ValueError("The search URL must start with http:// or https://.")
        return cleaned


class StoreUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    search_url_template: str | None = None
    enabled: bool | None = None
    sort_order: int | None = None


class StoreCheckIn(BaseModel):
    store_id: int
    item_name: str = Field(min_length=1, max_length=200)


class VisionSettingsIn(BaseModel):
    base_url: str = Field(default="", max_length=300)
    api_key: str | None = None
    model: str = Field(default="", max_length=120)
    clear_api_key: bool = False

    @field_validator("base_url")
    @classmethod
    def base_url_http(cls, value: str) -> str:
        cleaned = (value or "").strip().rstrip("/")
        if not cleaned:
            return ""
        if not cleaned.startswith("http://") and not cleaned.startswith("https://"):
            raise ValueError("The vision API URL must start with http:// or https://.")
        return cleaned


class NtfySettingsIn(BaseModel):
    server_url: str = Field(min_length=8, max_length=300)
    topic: str = Field(default="", max_length=120)
    token: str | None = None
    timezone: str = Field(default="America/New_York", max_length=80)
    enabled: bool = False
    clear_token: bool = False

    @field_validator("server_url")
    @classmethod
    def server_url_http(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not cleaned.startswith("http://") and not cleaned.startswith("https://"):
            raise ValueError("The ntfy server URL must start with http:// or https://.")
        return cleaned


class ReminderPrefsIn(BaseModel):
    dinner_enabled: bool | None = None
    dinner_time: str | None = None
    weekly_enabled: bool | None = None
    weekly_weekday: int | None = Field(default=None, ge=0, le=6)
    weekly_time: str | None = None


class CustomReminderIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    note: str | None = None
    enabled: bool = True
    schedule_kind: str = "once"
    once_at: str | None = None
    time_local: str | None = None
    weekday: int | None = Field(default=None, ge=0, le=6)
    priority: int = Field(default=3, ge=1, le=5)

    @field_validator("schedule_kind")
    @classmethod
    def known_kind(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in {"once", "daily", "weekly"}:
            raise ValueError("Choose a one-time, daily, or weekly reminder.")
        return cleaned


class CustomReminderUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    note: str | None = None
    enabled: bool | None = None
    schedule_kind: str | None = None
    once_at: str | None = None
    time_local: str | None = None
    weekday: int | None = Field(default=None, ge=0, le=6)
    priority: int | None = Field(default=None, ge=1, le=5)
