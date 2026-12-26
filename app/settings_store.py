"""SQLite-backed app settings with environment-variable defaults."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import settings
from app.models import AppSetting

DEFAULTS = {
    "ntfy_server_url": lambda: settings.ntfy_server_url or "https://ntfy.sh",
    "ntfy_topic": lambda: settings.ntfy_topic or "",
    "ntfy_token": lambda: settings.ntfy_token or "",
    "timezone": lambda: settings.resolved_timezone or "America/New_York",
    "ntfy_enabled": lambda: "1" if (settings.ntfy_topic or "").strip() else "0",
    "dinner_reminder_enabled": lambda: "0",
    "dinner_reminder_time": lambda: "16:00",
    "weekly_reminder_enabled": lambda: "0",
    "weekly_reminder_weekday": lambda: "6",
    "weekly_reminder_time": lambda: "09:00",
    "dinner_reminder_last_sent": lambda: "",
    "weekly_reminder_last_sent": lambda: "",
    "vision_api_base_url": lambda: settings.vision_api_base_url or "",
    "vision_api_key": lambda: settings.vision_api_key or "",
    "vision_model": lambda: settings.vision_model or "",
}


def get_setting(db: Session, key: str) -> str:
    row = db.get(AppSetting, key)
    if row is not None:
        return row.value
    factory = DEFAULTS.get(key)
    return factory() if factory else ""


def set_setting(db: Session, key: str, value: str) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


def ntfy_config(db: Session) -> dict:
    token = get_setting(db, "ntfy_token")
    return {
        "server_url": get_setting(db, "ntfy_server_url") or "https://ntfy.sh",
        "topic": get_setting(db, "ntfy_topic"),
        "token_set": bool(token),
        "timezone": get_setting(db, "timezone") or "America/New_York",
        "enabled": get_setting(db, "ntfy_enabled") == "1",
    }


def vision_config(db: Session) -> dict:
    key = get_setting(db, "vision_api_key")
    base_url = get_setting(db, "vision_api_base_url")
    model = get_setting(db, "vision_model")
    return {
        "base_url": base_url,
        "model": model,
        "vision_api_key_set": bool(key),
        "configured": bool(base_url and key),
    }


def vision_credentials(db: Session) -> dict[str, str]:
    return {
        "base_url": get_setting(db, "vision_api_base_url"),
        "api_key": get_setting(db, "vision_api_key"),
        "model": get_setting(db, "vision_model"),
    }


def reminder_prefs(db: Session) -> dict:
    return {
        "dinner_enabled": get_setting(db, "dinner_reminder_enabled") == "1",
        "dinner_time": get_setting(db, "dinner_reminder_time") or "16:00",
        "weekly_enabled": get_setting(db, "weekly_reminder_enabled") == "1",
        "weekly_weekday": int(get_setting(db, "weekly_reminder_weekday") or "6"),
        "weekly_time": get_setting(db, "weekly_reminder_time") or "09:00",
        "dinner_last_sent": get_setting(db, "dinner_reminder_last_sent"),
        "weekly_last_sent": get_setting(db, "weekly_reminder_last_sent"),
    }
