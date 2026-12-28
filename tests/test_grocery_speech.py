import json
import subprocess
from datetime import date, timedelta
from pathlib import Path

STORES = [
    {"id": 1, "name": "Harris Teeter"},
    {"id": 2, "name": "Whole Foods"},
    {"id": 3, "name": "Trader Joe's"},
    {"id": 4, "name": "Aldi"},
    {"id": 5, "name": "Publix"},
    {"id": 6, "name": "Costco"},
]


def parse_spoken(transcript: str, stores=None):
    script = r"""
const fs = require("fs");
const src = fs.readFileSync("app/static/js/app.js", "utf8");
const compounds = src.match(/const COMPOUND_AND_ITEMS = \[[\s\S]*?\];/);
const start = src.indexOf("function normalizeStoreName");
const end = src.indexOf("function setSpeechStatus");
if (!compounds || start < 0 || end < 0) {
  throw new Error("Could not find spoken grocery parser in app.js");
}
eval(compounds[0] + "\n" + src.slice(start, end));
const payload = JSON.parse(process.argv[1]);
process.stdout.write(JSON.stringify(parseSpokenGroceryRequest(payload.transcript, payload.stores)));
"""
    result = subprocess.run(
        ["node", "-e", script, json.dumps({"transcript": transcript, "stores": stores if stores is not None else STORES})],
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
    assert parse_spoken("  ")["items"] == []


def test_parse_spoken_items_from_costco():
    parsed = parse_spoken("add honey, sauce, and syrup as items from Costco.")
    assert parsed["items"] == ["honey", "sauce", "syrup"]
    assert parsed["store"]["name"] == "Costco"
    trader = parse_spoken("buy oat milk and eggs from Trader Joe's")
    assert trader["items"] == ["oat milk", "eggs"]
    assert trader["store"]["name"] == "Trader Joe's"
    bare = parse_spoken("Honey and spaghetti sauce Costco")
    assert bare["items"] == ["Honey", "spaghetti sauce"]
    assert bare["store"]["name"] == "Costco"
    polite = parse_spoken("Honey and spaghetti sauce from Costco please")
    assert polite["items"] == ["Honey", "spaghetti sauce"]
    assert polite["store"]["name"] == "Costco"
    spaced = parse_spoken("Honey and spaghetti sauce from Cost Co")
    assert spaced["items"] == ["Honey", "spaghetti sauce"]
    assert spaced["store"]["name"] == "Costco"
    leading = parse_spoken("from Costco honey and spaghetti sauce")
    assert leading["items"] == ["honey", "spaghetti sauce"]
    assert leading["store"]["name"] == "Costco"


def test_spoken_costco_phrase_adds_honey_and_spaghetti_sauce(client):
    stores = client.get("/api/stores").json()
    costco = next(store for store in stores if store["name"] == "Costco")
    start = (date.today() - timedelta(days=date.today().weekday())).isoformat()
    parsed = parse_spoken("Honey and spaghetti sauce from Costco")
    assert parsed["items"] == ["Honey", "spaghetti sauce"]
    assert parsed["store"]["name"] == "Costco"
    added = client.post(
        "/api/shopping/manual-batch",
        json={"names": parsed["items"], "week_start": start, "store_id": costco["id"]},
    )
    assert added.status_code == 200
    items = {item["name"]: item for item in added.json()["items"]}
    assert items["Honey"]["store_id"] == costco["id"]
    assert items["spaghetti sauce"]["store_id"] == costco["id"]


def test_costco_add_works_after_deleting_a_previous_manual_item(client):
    stores = client.get("/api/stores").json()
    costco = next(store for store in stores if store["name"] == "Costco")
    start = (date.today() - timedelta(days=date.today().weekday())).isoformat()
    first = client.post(
        "/api/shopping/manual",
        json={"name": "reuse-probe", "week_start": start, "store_id": costco["id"]},
    )
    assert first.status_code == 200
    probe = next(item for item in first.json()["items"] if item["name"] == "reuse-probe")
    deleted = client.delete(f"/api/shopping/manual/{probe['manual_id']}")
    assert deleted.status_code == 200
    added = client.post(
        "/api/shopping/manual-batch",
        json={"names": ["Honey", "spaghetti sauce"], "week_start": start, "store_id": costco["id"]},
    )
    assert added.status_code == 200
    items = {item["name"]: item for item in added.json()["items"]}
    assert items["Honey"]["store_name"] == "Costco"
    assert items["spaghetti sauce"]["store_name"] == "Costco"


def test_manual_item_can_be_added_to_costco(client):
    stores = client.get("/api/stores").json()
    costco = next(store for store in stores if store["name"] == "Costco")
    start = (date.today() - timedelta(days=date.today().weekday())).isoformat()
    added = client.post(
        "/api/shopping/manual",
        json={"name": "honey", "week_start": start, "store_id": costco["id"]},
    )
    assert added.status_code == 200
    honey = next(item for item in added.json()["items"] if item["name"] == "honey")
    assert honey["store_id"] == costco["id"]
    assert honey["store_name"] == "Costco"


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
