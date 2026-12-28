# Meal Planner

A phone-friendly weekly dinner planner for a Raspberry Pi. Plan the week's dinners, keep a recipe library, shop from an aggregated grocery list, and send reminders to your phone with ntfy. Open it in the phone's browser. There is no app store install.

Built the same way as Daily: one Python container, SQLite on a Docker volume, and a page served by that same container.

Meal Planner listens on **port 8097**. The other apps already use 8000, 8081, 8083, 8085, 8088, 8092, 8095, and 8096.

## Quick start (Raspberry Pi or any Docker host)

```bash
git clone https://github.com/nibrocsolutions/meal-planner.git
cd meal-planner
docker compose up -d --build
```

On the Pi, open [http://127.0.0.1:8097/](http://127.0.0.1:8097/). From a phone on the same network, open `http://<pi-lan-ip>:8097/`.

Add it to the home screen (Safari: Share → Add to Home Screen, Chrome: menu → Add to Home screen) and it opens like an app.

### Useful commands

```bash
docker compose logs -f
git pull && docker compose up -d --build
docker compose down
```

`docker compose down` keeps the `meal-planner-data` volume. Add `-v` only when you mean to erase the planner.

### Port

```bash
PORT=8097 docker compose up -d --build
```

`PORT` changes the host port. The container still serves the app on 8097.

## What you can do

- See a Monday–Sunday dinner week, move to the previous or next week, and jump back to This Week
- Add a dinner from the recipe library, from an online search, or as a quick custom name
- Mark a night as Dinner Out / Takeout, with the restaurant name, dine-in / takeout / delivery, an optional time or pickup note, and an optional menu link
- Save favorite restaurants and takeout spots in the Dinner Out section, then assign one to a night in one tap
- Move, copy, or remove a dinner
- Search TheMealDB from the Recipes tab or while picking a dinner
- Paste a recipe page URL and import schema.org/Recipe JSON-LD
- Add a custom recipe
- Save, edit, and delete recipes in the local library
- Keep one running grocery list. Added items stay on the list from week to week. The week's home-cooked dinners still add their ingredients, with duplicates combined and grouped by aisle. Dinner Out nights add nothing to the list
- Check off items you already have for the current week, hide checked items, add items such as paper towels, talk to add items, and copy the list
- Turn on dinner, weekly, and custom phone reminders
- Send the unchecked grocery list to your phone in one tap

The first start seeds five starter recipes. The week itself stays blank. Anyone who can open the page can change the plan. Meal Planner is meant for a trusted home network.

## Admin

Open `/admin` from the discreet Admin button. That page holds ntfy settings, so the daily tabs stay focused on dinners, recipes, the grocery list, and reminders.

On Admin you can set the ntfy server URL, topic, optional token, timezone, and on/off switch, then tap **Send Test Notification**.

## ntfy

Reminders use [ntfy](https://ntfy.sh) or a self-hosted ntfy server. Defaults can come from the environment the first time the database is empty of those settings:

| Variable | Default | Purpose |
| --- | --- | --- |
| `NTFY_SERVER_URL` | `https://ntfy.sh` | ntfy server |
| `NTFY_TOPIC` | empty | Topic name |
| `NTFY_TOKEN` | empty | Optional Bearer token |
| `TZ` or `TIMEZONE` | `America/New_York` | Local time for reminders |

After that, Admin is the place to change them. Saved SQLite settings win over the environment.

The dinner reminder defaults to 16:00 and sends tonight's dinner when one is planned. The weekly reminder defaults to Sunday 09:00 and sends the upcoming week's dinners plus the unchecked shopping count. Last-sent stamps live in SQLite, so a container restart does not send the same alert twice.

## Local development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
mkdir -p data
DATA_DIR=./data uvicorn app.main:app --reload --host 0.0.0.0 --port 8097
```

Tests:

```bash
pytest
```

## API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Health check |
| GET | `/api/week?start=&meal_type=dinner` | Seven-day dinner plan |
| PUT | `/api/week/{date}` | Add or change a meal |
| DELETE | `/api/week/{date}` | Remove a meal |
| POST | `/api/week/{date}/move` | Move or copy a meal |
| POST | `/api/week/{date}/from-online` | Save an online recipe and assign it |
| DELETE | `/api/week?start=` | Clear a week's dinners |
| GET, POST | `/api/dinner-out` | Saved restaurants and takeout spots |
| PATCH, DELETE | `/api/dinner-out/{id}` | Change or remove a Dinner Out spot |
| GET, POST | `/api/recipes` | Recipe library |
| GET, PATCH, DELETE | `/api/recipes/{id}` | One recipe |
| GET | `/api/recipes/search?q=` | Online recipe search |
| POST | `/api/recipes/import` | Import a recipe URL |
| GET | `/api/shopping?start=` | Running grocery list, with this week's dinner ingredients and check-offs |
| PUT | `/api/shopping/check` | Mark an item as already on hand for that week |
| POST | `/api/shopping/manual` | Add an item to the running list |
| POST | `/api/shopping/manual-batch` | Add several items to the running list |
| DELETE | `/api/shopping/manual/{id}` | Remove an item from the running list |
| POST | `/api/shopping/send-ntfy` | Push the unchecked list to ntfy |
| GET, PUT | `/api/admin/ntfy` | ntfy settings |
| POST | `/api/admin/ntfy/test` | Send a test notification |
| GET | `/api/reminders` | Reminder prefs and custom reminders |
| PUT | `/api/reminders/prefs` | Dinner and weekly reminder times |
| POST | `/api/reminders/custom` | Add a custom reminder |
| PATCH, DELETE | `/api/reminders/custom/{id}` | Change or delete a custom reminder |
| GET | `/admin` | Admin page |

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATA_DIR` | `./data` locally, `/data` in Docker | SQLite directory |
| `PORT` | `8097` | Host port in Compose |
| `DATABASE_URL` | `sqlite:///{DATA_DIR}/meal-planner.db` | Override the database |
| `NTFY_SERVER_URL` | `https://ntfy.sh` | Default ntfy server |
| `NTFY_TOPIC` | empty | Default topic |
| `NTFY_TOKEN` | empty | Default Bearer token |
| `TZ` / `TIMEZONE` | `America/New_York` | Default timezone |

## Notes

- The schema stores `meal_type` on each planned meal and defaults to `dinner`, so breakfast, lunch, and snacks can be added later.
- Dinner Out nights store `plan_kind=out` and do not add grocery items.
- Online search uses TheMealDB and needs no API key.
- Grocery List has **Talk to add items**, which uses the phone microphone. That needs HTTPS or localhost, plus microphone permission. The browser asks to allow the microphone the first time for that site, then remembers the choice. On iPhone, Meal Planner records the phrase and transcribes it on the Pi, because Safari speech recognition often hears only the first try in a tab.
- Added grocery items stay on the list after the week changes. Checking an item means you already have it for the week you are viewing.
- The image is the multi-arch `python:3.12-slim` image, so it runs on a 64-bit Raspberry Pi and on a normal PC.

## Project layout

```
├── Dockerfile
├── docker-compose.yml
├── app/
│   ├── main.py
│   ├── models.py
│   ├── service.py
│   └── static/
└── tests/
```
