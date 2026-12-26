from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from app.database import SessionLocal
from app.ntfy import NtfyError, publish
from app.reminders import tick
from app.settings_store import set_setting


class FakeResponse:
    def __init__(self, status_code=200, text='{"id":"abc"}'):
        self.status_code = status_code
        self.text = text
        self.reason_phrase = "OK" if status_code < 400 else "Forbidden"

    def json(self):
        return {"id": "abc"}


def test_ntfy_publish_sends_headers():
    captured = {}

    def fake_post(url, content=None, headers=None, timeout=None):
        captured["url"] = url
        captured["content"] = content
        captured["headers"] = headers
        return FakeResponse()

    with patch("app.ntfy.httpx.post", side_effect=fake_post):
        result = publish(
            "https://ntfy.example/",
            "meal-topic",
            "Dinner is ready",
            title="Tonight",
            priority=4,
            tags=["fork_and_knife"],
            token="secret",
        )
    assert result["ok"] is True
    assert captured["url"] == "https://ntfy.example/meal-topic"
    assert captured["headers"]["Title"] == "Tonight"
    assert captured["headers"]["Priority"] == "4"
    assert captured["headers"]["Tags"] == "fork_and_knife"
    assert captured["headers"]["Authorization"] == "Bearer secret"


def test_ntfy_publish_reports_http_error():
    with patch("app.ntfy.httpx.post", return_value=FakeResponse(403, "forbidden")):
        try:
            publish("https://ntfy.sh", "meal-topic", "hello")
            assert False, "expected NtfyError"
        except NtfyError as exc:
            assert exc.status_code == 403
            assert "403" in exc.message


def test_admin_ntfy_settings_and_test_button(client):
    saved = client.put(
        "/api/admin/ntfy",
        json={
            "server_url": "https://ntfy.example",
            "topic": "rob-meals",
            "token": "abc",
            "timezone": "America/New_York",
            "enabled": True,
        },
    )
    assert saved.status_code == 200
    assert saved.json()["topic"] == "rob-meals"
    assert saved.json()["token_set"] is True
    assert "token" not in saved.json()

    missing = client.put(
        "/api/admin/ntfy",
        json={
            "server_url": "https://ntfy.example",
            "topic": "",
            "timezone": "America/New_York",
            "enabled": True,
        },
    )
    assert missing.status_code == 200
    empty = client.post("/api/admin/ntfy/test")
    assert empty.status_code == 422
    assert "topic" in empty.json()["detail"].lower()

    client.put(
        "/api/admin/ntfy",
        json={
            "server_url": "https://ntfy.example",
            "topic": "rob-meals",
            "token": "abc",
            "timezone": "America/New_York",
            "enabled": True,
        },
    )
    with patch("app.main.publish", return_value={"ok": True, "status_code": 200}) as mocked:
        test = client.post("/api/admin/ntfy/test")
    assert test.status_code == 200
    assert test.json()["ok"] is True
    mocked.assert_called_once()

    with patch("app.main.publish", side_effect=NtfyError("ntfy returned HTTP 403: forbidden", 403)):
        failed = client.post("/api/admin/ntfy/test")
    assert failed.status_code == 403
    assert "403" in failed.json()["detail"]


def test_send_shopping_list_to_ntfy(client):
    client.put(
        "/api/admin/ntfy",
        json={
            "server_url": "https://ntfy.sh",
            "topic": "rob-meals",
            "timezone": "America/New_York",
            "enabled": True,
        },
    )
    start = client.get("/api/week").json()["start"]
    client.post("/api/shopping/manual", json={"name": "Paper towels", "week_start": start})
    with patch("app.reminders.publish", return_value={"ok": True}) as mocked:
        sent = client.post(f"/api/shopping/send-ntfy?start={start}")
    assert sent.status_code == 200
    assert "Paper towels" in sent.json()["message"]
    mocked.assert_called_once()


def test_reminder_scheduler_sends_once(client):
    db = SessionLocal()
    try:
        set_setting(db, "ntfy_enabled", "1")
        set_setting(db, "ntfy_topic", "rob-meals")
        set_setting(db, "ntfy_server_url", "https://ntfy.sh")
        set_setting(db, "timezone", "America/New_York")
        set_setting(db, "dinner_reminder_enabled", "1")
        set_setting(db, "dinner_reminder_time", "16:00")
        db.commit()
    finally:
        db.close()

    today = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    client.put(f"/api/week/{today}", json={"title": "Tacos", "meal_type": "dinner", "notes": "Warm the shells."})

    now = datetime(2026, 12, 26, 16, 0, tzinfo=ZoneInfo("America/New_York"))
    # Use today's date so the planned dinner matches.
    local_today = datetime.now(ZoneInfo("America/New_York")).date()
    now = datetime(local_today.year, local_today.month, local_today.day, 16, 0, tzinfo=ZoneInfo("America/New_York"))

    sent_messages = []

    def fake_sender(db, message, **kwargs):
        sent_messages.append(message)
        return {"ok": True}

    db = SessionLocal()
    try:
        first = tick(db, now=now, sender=fake_sender)
        second = tick(db, now=now, sender=fake_sender)
    finally:
        db.close()
    assert len(first) == 1
    assert first[0]["kind"] == "dinner"
    assert "Tacos" in sent_messages[0]
    assert second == []


def test_custom_reminder_crud_and_due_send(client):
    created = client.post(
        "/api/reminders/custom",
        json={
            "title": "Thaw chicken for Tuesday dinner",
            "note": "Move it to the fridge.",
            "schedule_kind": "daily",
            "time_local": "08:00",
            "priority": 4,
        },
    )
    assert created.status_code == 201
    reminder_id = created.json()["id"]
    listed = client.get("/api/reminders").json()
    assert any(item["id"] == reminder_id for item in listed["custom"])

    db = SessionLocal()
    try:
        set_setting(db, "ntfy_enabled", "1")
        set_setting(db, "ntfy_topic", "rob-meals")
        db.commit()
        local_today = datetime.now(ZoneInfo("America/New_York")).date()
        now = datetime(local_today.year, local_today.month, local_today.day, 8, 0, tzinfo=ZoneInfo("America/New_York"))
        sent = []

        def fake_sender(db, message, **kwargs):
            sent.append(message)
            return {"ok": True}

        first = tick(db, now=now, sender=fake_sender)
        second = tick(db, now=now, sender=fake_sender)
    finally:
        db.close()
    assert any(item["kind"] == "custom" for item in first)
    assert second == []
    assert "Thaw chicken" in sent[0]

    off = client.patch(f"/api/reminders/custom/{reminder_id}", json={"enabled": False})
    assert off.json()["enabled"] is False
    deleted = client.delete(f"/api/reminders/custom/{reminder_id}")
    assert deleted.status_code == 204
