import json
import subprocess
from pathlib import Path


def parse_spoken(transcript: str) -> list[str]:
    script = r"""
const fs = require("fs");
const src = fs.readFileSync("app/static/js/app.js", "utf8");
const compounds = src.match(/const COMPOUND_AND_ITEMS = \[[\s\S]*?\];/);
const parser = src.match(/function parseSpokenGroceryItems\(transcript\) \{[\s\S]*?\n\}/);
if (!compounds || !parser) {
  throw new Error("Could not find spoken grocery parser in app.js");
}
eval(compounds[0] + "\n" + parser[0]);
const transcript = JSON.parse(process.argv[1]);
process.stdout.write(JSON.stringify(parseSpokenGroceryItems(transcript)));
"""
    result = subprocess.run(
        ["node", "-e", script, json.dumps(transcript)],
        check=True,
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parents[1],
    )
    return json.loads(result.stdout)


def test_parse_spoken_grocery_items_from_natural_speech():
    assert parse_spoken("paper towels") == ["paper towels"]
    assert parse_spoken("Please add milk, eggs, and bread to the list.") == ["milk", "eggs", "bread"]
    assert parse_spoken("milk and eggs") == ["milk", "eggs"]
    assert parse_spoken("mac and cheese") == ["mac and cheese"]
    assert parse_spoken("salt and pepper") == ["salt and pepper"]
    assert parse_spoken("paper towels and dish soap") == ["paper towels", "dish soap"]
    assert parse_spoken("  ") == []


def test_shopping_list_has_talk_to_add_button():
    js = Path("app/static/js/app.js").read_text(encoding="utf-8")
    assert "Talk to add items" in js
    assert 'id="talk-add"' in js
    assert "webkitSpeechRecognition" in js
    assert "SpeechRecognition" in js
    assert "/api/shopping/manual" in js
    readme = Path("README.md").read_text(encoding="utf-8")
    assert "Talk to add items" in readme
