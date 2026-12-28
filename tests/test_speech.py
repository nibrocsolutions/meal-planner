from pathlib import Path


def test_transcribe_rejects_empty_recording(client):
    response = client.post(
        "/api/speech/transcribe",
        files={"file": ("talk.mp4", b"", "audio/mp4")},
    )
    assert response.status_code == 422
    assert "didn't hear" in response.json()["detail"].lower()


def test_transcribe_rejects_unsupported_type(client):
    response = client.post(
        "/api/speech/transcribe",
        files={"file": ("talk.txt", b"not audio", "text/plain")},
    )
    assert response.status_code == 422
    assert "format" in response.json()["detail"].lower()


def test_transcribe_returns_text(client, monkeypatch):
    monkeypatch.setattr("app.main.transcribe_audio", lambda data, content_type=None: "honey and spaghetti sauce from costco")
    response = client.post(
        "/api/speech/transcribe",
        files={"file": ("talk.mp4", b"fake-audio", "audio/mp4")},
    )
    assert response.status_code == 200
    assert response.json()["text"] == "honey and spaghetti sauce from costco"


def test_talk_button_records_on_iphone():
    js = Path("app/static/js/app.js").read_text(encoding="utf-8")
    assert "function usesRecordedGroceryTalk" in js
    assert "startRecordedGroceryTalk" in js
    assert "/api/speech/transcribe" in js
