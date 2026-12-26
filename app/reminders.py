"""Scheduled dinner, shopping, and custom ntfy reminders."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import CustomReminder, MealPlan
from app.ntfy import NtfyError, publish
from app.service import shopping_list, week_plan, week_start_for
from app.settings_store import get_setting, ntfy_config, reminder_prefs, set_setting

logger = logging.getLogger("meal-planner.reminders")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def local_now(db: Session, now: datetime | None = None) -> datetime:
    tz_name = get_setting(db, "timezone") or "America/New_York"
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("America/New_York")
    if now is None:
        return datetime.now(tz)
    if now.tzinfo is None:
        return now.replace(tzinfo=tz)
    return now.astimezone(tz)


def parse_hhmm(value: str) -> tuple[int, int]:
    try:
        hour_s, minute_s = value.split(":", 1)
        hour, minute = int(hour_s), int(minute_s)
    except (ValueError, AttributeError) as exc:
        raise ValueError("Use a time like 16:00.") from exc
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Use a time like 16:00.")
    return hour, minute


def _same_minute(now: datetime, hhmm: str) -> bool:
    hour, minute = parse_hhmm(hhmm)
    return now.hour == hour and now.minute == minute


def send_configured(db: Session, message: str, *, title: str, priority: int = 3, tags: str = "fork_and_knife") -> dict:
    config = ntfy_config(db)
    if not config["enabled"]:
        raise NtfyError("Turn ntfy reminders on in Admin first.")
    return publish(
        config["server_url"],
        config["topic"],
        message,
        title=title,
        priority=priority,
        tags=tags,
        token=get_setting(db, "ntfy_token") or None,
    )


def dinner_message(db: Session, today: date) -> str | None:
    meal = db.scalar(
        select(MealPlan).where(MealPlan.plan_date == today, MealPlan.meal_type == "dinner")
    )
    if meal is None:
        return None
    if meal.plan_kind == "out":
        style = (meal.dining_style or "takeout").replace("-", " ").title().replace("Dine In", "Dine-in")
        if meal.dining_style == "dine-in":
            style = "Dine-in"
        elif meal.dining_style == "delivery":
            style = "Delivery"
        else:
            style = "Takeout"
        lines = [f"Tonight: Dinner Out — {meal.title} ({style})"]
        if meal.reservation_note:
            lines.append(meal.reservation_note)
        if meal.notes:
            lines.append(meal.notes)
        if meal.menu_url:
            lines.append(meal.menu_url)
        return "\n".join(lines)
    lines = [f"Tonight's dinner: {meal.title}"]
    if meal.notes:
        lines.append(meal.notes)
    if meal.recipe and meal.recipe.notes and meal.recipe.notes != meal.notes:
        lines.append(meal.recipe.notes)
    if meal.recipe and meal.recipe.instructions:
        first = meal.recipe.instructions.strip().splitlines()[0]
        lines.append(first)
    return "\n".join(lines)


def weekly_message(db: Session, today: date) -> str:
    upcoming = today + timedelta(days=1) if today.weekday() == 6 else today
    plan = week_plan(db, upcoming, "dinner")
    shopping = shopping_list(db, week_start_for(upcoming), "dinner")
    lines = [f"Dinners for the week of {plan['start']}:"]
    for day in plan["days"]:
        if day["meal"] and day["meal"].get("plan_kind") == "out":
            style = day["meal"].get("dining_style") or "takeout"
            title = f"Dinner Out — {day['meal']['title']} ({style})"
        else:
            title = day["meal"]["title"] if day["meal"] else "No dinner planned"
        lines.append(f"- {day['weekday']}: {title}")
    lines.append("")
    lines.append(f"{shopping['unchecked_count']} shopping item(s) still unchecked.")
    return "\n".join(lines)


def custom_out(reminder: CustomReminder) -> dict:
    return {
        "id": reminder.id,
        "title": reminder.title,
        "note": reminder.note,
        "enabled": reminder.enabled,
        "schedule_kind": reminder.schedule_kind,
        "once_at": reminder.once_at.isoformat(timespec="minutes") if reminder.once_at else None,
        "time_local": reminder.time_local,
        "weekday": reminder.weekday,
        "priority": reminder.priority,
        "last_sent_at": reminder.last_sent_at.isoformat(timespec="seconds") if reminder.last_sent_at else None,
    }


def list_custom(db: Session) -> list[dict]:
    rows = db.scalars(select(CustomReminder).order_by(CustomReminder.id)).all()
    return [custom_out(row) for row in rows]


def _parse_once(value: str | None) -> datetime | None:
    if not value:
        return None
    cleaned = value.replace("Z", "")
    try:
        return datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError("Use a date and time like 2026-12-29T16:00.") from exc


def create_custom(db: Session, payload) -> dict:
    reminder = CustomReminder(
        title=payload.title.strip(),
        note=payload.note,
        enabled=payload.enabled,
        schedule_kind=payload.schedule_kind,
        once_at=_parse_once(payload.once_at),
        time_local=payload.time_local,
        weekday=payload.weekday,
        priority=payload.priority,
    )
    _validate_custom(reminder)
    db.add(reminder)
    db.commit()
    db.refresh(reminder)
    return custom_out(reminder)


def update_custom(db: Session, reminder_id: int, payload) -> dict:
    reminder = db.get(CustomReminder, reminder_id)
    if reminder is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="That reminder is not saved.")
    data = payload.model_dump(exclude_unset=True)
    if "once_at" in data:
        reminder.once_at = _parse_once(data.pop("once_at"))
    for key, value in data.items():
        setattr(reminder, key, value)
    _validate_custom(reminder)
    db.commit()
    db.refresh(reminder)
    return custom_out(reminder)


def delete_custom(db: Session, reminder_id: int) -> None:
    reminder = db.get(CustomReminder, reminder_id)
    if reminder is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="That reminder is not saved.")
    db.delete(reminder)
    db.commit()


def _validate_custom(reminder: CustomReminder) -> None:
    if reminder.schedule_kind == "once" and reminder.once_at is None:
        raise ValueError("A one-time reminder needs a date and time.")
    if reminder.schedule_kind in {"daily", "weekly"}:
        if not reminder.time_local:
            raise ValueError("Daily and weekly reminders need a time.")
        parse_hhmm(reminder.time_local)
    if reminder.schedule_kind == "weekly" and reminder.weekday is None:
        raise ValueError("A weekly reminder needs a day of the week.")


def _already_sent(last: str, stamp: str) -> bool:
    return bool(last) and last == stamp


def tick(db: Session, now: datetime | None = None, sender=send_configured) -> list[dict]:
    """Send any reminders due in the current local minute. Safe to call twice."""
    current = local_now(db, now)
    sent: list[dict] = []
    prefs = reminder_prefs(db)
    config = ntfy_config(db)
    if not config["enabled"] or not config["topic"]:
        return sent

    if prefs["dinner_enabled"] and _same_minute(current, prefs["dinner_time"]):
        stamp = current.date().isoformat()
        if not _already_sent(prefs["dinner_last_sent"], stamp):
            message = dinner_message(db, current.date())
            if message:
                sender(db, message, title="Tonight's dinner", tags="fork_and_knife")
                set_setting(db, "dinner_reminder_last_sent", stamp)
                sent.append({"kind": "dinner", "stamp": stamp})

    if prefs["weekly_enabled"] and current.weekday() == prefs["weekly_weekday"] and _same_minute(current, prefs["weekly_time"]):
        stamp = f"{current.isocalendar().year}-W{current.isocalendar().week:02d}"
        if not _already_sent(prefs["weekly_last_sent"], stamp):
            sender(db, weekly_message(db, current.date()), title="Plan the week and shop", tags="shopping_cart")
            set_setting(db, "weekly_reminder_last_sent", stamp)
            sent.append({"kind": "weekly", "stamp": stamp})

    for reminder in db.scalars(select(CustomReminder).where(CustomReminder.enabled.is_(True))).all():
        due = False
        stamp = ""
        if reminder.schedule_kind == "once" and reminder.once_at is not None:
            due_at = reminder.once_at
            due = (
                current.year == due_at.year
                and current.month == due_at.month
                and current.day == due_at.day
                and current.hour == due_at.hour
                and current.minute == due_at.minute
            )
            stamp = due_at.strftime("%Y-%m-%dT%H:%M")
        elif reminder.schedule_kind == "daily" and reminder.time_local and _same_minute(current, reminder.time_local):
            due = True
            stamp = current.date().isoformat()
        elif (
            reminder.schedule_kind == "weekly"
            and reminder.time_local
            and reminder.weekday == current.weekday()
            and _same_minute(current, reminder.time_local)
        ):
            due = True
            stamp = f"{current.isocalendar().year}-W{current.isocalendar().week:02d}"
        if not due:
            continue
        last = reminder.last_sent_at.strftime("%Y-%m-%dT%H:%M") if reminder.last_sent_at and reminder.schedule_kind == "once" else (
            reminder.last_sent_at.date().isoformat()
            if reminder.last_sent_at and reminder.schedule_kind == "daily"
            else (
                f"{reminder.last_sent_at.isocalendar().year}-W{reminder.last_sent_at.isocalendar().week:02d}"
                if reminder.last_sent_at and reminder.schedule_kind == "weekly"
                else ""
            )
        )
        if reminder.schedule_kind == "once" and reminder.last_sent_at is not None:
            continue
        if last == stamp:
            continue
        body = reminder.title if not reminder.note else f"{reminder.title}\n{reminder.note}"
        sender(db, body, title=reminder.title, priority=reminder.priority, tags="bell")
        reminder.last_sent_at = current.replace(tzinfo=None)
        sent.append({"kind": "custom", "id": reminder.id, "stamp": stamp})

    db.commit()
    return sent


async def reminder_loop(stop: asyncio.Event) -> None:
    while not stop.is_set():
        db = SessionLocal()
        try:
            tick(db)
        except Exception:
            logger.exception("Reminder check failed")
            db.rollback()
        finally:
            db.close()
        try:
            await asyncio.wait_for(stop.wait(), timeout=60)
        except TimeoutError:
            continue
