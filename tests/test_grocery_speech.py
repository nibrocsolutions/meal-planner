import json
import subprocess
from datetime import date, timedelta
from pathlib import Path


def parse_spoken(transcript: str):
    script = r"""
const fs = require("fs");
const src = fs.readFileSync("app/static/js/app.js", "utf8");
const compounds = src.match(/const COMPOUND_AND_ITEMS = \[[\s\S]*?\];/);
const start = src.indexOf("function parseSpokenGroceryItems");
const end = src.indexOf("function setSpeechStatus");
if (!compounds || start < 0 || end < 0) {
  throw new Error("Could not find spoken grocery parser in app.js");
}
eval(compounds[0] + "\n" + src.slice(start, end));
const payload = JSON.parse(process.argv[1]);
process.stdout.write(JSON.stringify(parseSpokenGroceryRequest(payload.transcript)));
"""
    result = subprocess.run(
        ["node", "-e", script, json.dumps({"transcript": transcript})],
        check=True,
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parents[1],
    )
    return json.loads(result.stdout)


def test_parse_spoken_grocery_items_from_natural_speech():
    assert parse_spoken("paper towels")["items"] == ["paper towels"]
    assert parse_spoken("Please add milk, eggs, and bread to the list.")["items"] == ["milk", "eggs", "bread"]
    assert parse_spoken("milk and eggs")["items"] == ["milk", "eggs"]
    assert parse_spoken("mac and cheese")["items"] == ["mac and cheese"]
    assert parse_spoken("salt and pepper")["items"] == ["salt and pepper"]
    assert parse_spoken("paper towels and dish soap")["items"] == ["paper towels", "dish soap"]
    assert parse_spoken("add honey, sauce, and syrup as items")["items"] == ["honey", "sauce", "syrup"]
    assert parse_spoken("  ")["items"] == []


def test_spoken_phrase_adds_honey_and_spaghetti_sauce(client):
    start = (date.today() - timedelta(days=date.today().weekday())).isoformat()
    parsed = parse_spoken("Honey and spaghetti sauce")
    assert parsed["items"] == ["Honey", "spaghetti sauce"]
    added = client.post(
        "/api/shopping/manual-batch",
        json={"names": parsed["items"], "week_start": start},
    )
    assert added.status_code == 200
    items = {item["name"]: item for item in added.json()["items"]}
    assert items["Honey"]["manual"] is True
    assert items["spaghetti sauce"]["manual"] is True
    assert "store_id" not in items["Honey"]


def test_add_works_after_deleting_a_previous_manual_item(client):
    start = (date.today() - timedelta(days=date.today().weekday())).isoformat()
    first = client.post(
        "/api/shopping/manual",
        json={"name": "reuse-probe", "week_start": start},
    )
    assert first.status_code == 200
    probe = next(item for item in first.json()["items"] if item["name"] == "reuse-probe")
    deleted = client.delete(f"/api/shopping/manual/{probe['manual_id']}?start={start}")
    assert deleted.status_code == 200
    added = client.post(
        "/api/shopping/manual-batch",
        json={"names": ["Honey", "spaghetti sauce"], "week_start": start},
    )
    assert added.status_code == 200
    items = {item["name"]: item for item in added.json()["items"]}
    assert items["Honey"]["checked"] is False
    assert items["spaghetti sauce"]["checked"] is False


def test_shopping_list_has_talk_to_add_button():
    js = Path("app/static/js/app.js").read_text(encoding="utf-8")
    assert "Talk to add items" in js
    assert 'id="talk-add"' in js
    assert "webkitSpeechRecognition" in js
    assert "SpeechRecognition" in js
    assert "/api/shopping/manual" in js
    assert "continuous = true" in js
    assert "restartGroceryTalk" in js
    assert "Listening… speak now. Tap to stop." in js
    assert "onspeechend" not in js
    assert "banner-close" in js
    assert "dismissBanner" in js
    assert "disposeGroceryRecognition" in js
    assert "heardGroceryTranscript" in js
    assert "groceryInterim" in js
    assert "usesRecordedGroceryTalk" in js
    assert "MediaRecorder" in js
    assert "/api/speech/transcribe" in js
    readme = Path("README.md").read_text(encoding="utf-8")
    assert "Talk to add items" in readme
