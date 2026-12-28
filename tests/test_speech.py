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


def test_transcribe_accepts_raw_iphone_audio(client, monkeypatch):
    seen = {}

    def fake_transcribe(data, content_type=None):
        seen["data"] = data
        seen["content_type"] = content_type
        return "honey and spaghetti sauce from costco"

    monkeypatch.setattr("app.main.transcribe_audio", fake_transcribe)
    response = client.post(
        "/api/speech/transcribe",
        content=b"raw-iphone-audio",
        headers={"Content-Type": "audio/mp4"},
    )
    assert response.status_code == 200
    assert response.json()["text"] == "honey and spaghetti sauce from costco"
    assert seen["data"] == b"raw-iphone-audio"
    assert seen["content_type"] == "audio/mp4"


def test_transcribe_accepts_json_audio(client, monkeypatch):
    import base64

    seen = {}

    def fake_transcribe(data, content_type=None):
        seen["data"] = data
        seen["content_type"] = content_type
        return "honey and spaghetti sauce from costco"

    monkeypatch.setattr("app.main.transcribe_audio", fake_transcribe)
    response = client.post(
        "/api/speech/transcribe",
        json={
            "audio_base64": base64.b64encode(b"json-iphone-audio").decode("ascii"),
            "content_type": "audio/mp4",
        },
    )
    assert response.status_code == 200
    assert response.json()["text"] == "honey and spaghetti sauce from costco"
    assert seen["data"] == b"json-iphone-audio"
    assert seen["content_type"] == "audio/mp4"


def test_transcribe_accepts_chunked_audio(client, monkeypatch):
    import base64

    seen = {}

    def fake_transcribe(data, content_type=None):
        seen["data"] = data
        seen["content_type"] = content_type
        return "honey and spaghetti sauce from costco"

    monkeypatch.setattr("app.main.transcribe_audio", fake_transcribe)
    encoded = base64.b64encode(b"chunked-iphone-audio-recording").decode("ascii")
    first = client.post(
        "/api/speech/chunk",
        json={"upload_id": "talk-1", "index": 0, "total": 2, "chunk": encoded[:10], "content_type": "audio/mp4"},
    )
    assert first.status_code == 200
    assert first.json() == {"ok": True}
    second = client.post(
        "/api/speech/chunk",
        json={"upload_id": "talk-1", "index": 1, "total": 2, "chunk": encoded[10:], "content_type": "audio/mp4"},
    )
    assert second.status_code == 200
    assert second.json()["text"] == "honey and spaghetti sauce from costco"
    assert seen["data"] == b"chunked-iphone-audio-recording"
    assert seen["content_type"] == "audio/mp4"
    assert len(first.request.content) < 8192
    assert len(second.request.content) < 8192


def test_talk_button_records_on_iphone():
    js = Path("app/static/js/app.js").read_text(encoding="utf-8")
    assert "function usesRecordedGroceryTalk" in js
    assert "startRecordedGroceryTalk" in js
    assert "/api/speech/chunk" in js
    assert "apiUploadAudio" in js
    assert "arrayBuffer" in js
    assert "upload_id" in js
