from __future__ import annotations

import asyncio
import base64
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Base, SessionLocal, engine, get_db
from app.models import Store
from app.ntfy import NtfyError, publish
from app.online import RecipeFetchError, import_recipe_from_url, search_online_recipes
from app.recipe_scan import MAX_IMAGE_BYTES, RecipeScanError, extract_recipe_from_image
from app.speech import MAX_AUDIO_BYTES, SpeechError, accept_audio_chunk, load_model, transcribe_audio
from app.reminders import (
    create_custom,
    delete_custom,
    list_custom,
    reminder_loop,
    send_configured,
    update_custom,
)
from app.schemas import (
    AssignStoreIn,
    CheckIn,
    CustomReminderIn,
    CustomReminderUpdate,
    DinnerOutSpotIn,
    DinnerOutSpotUpdate,
    ImportUrl,
    ManualItemIn,
    ManualItemsIn,
    MealMove,
    MealWrite,
    NtfySettingsIn,
    OnlineAssign,
    RecipeIn,
    RecipeUpdate,
    ReminderPrefsIn,
    StoreCheckIn,
    StoreIn,
    StoreUpdate,
    VisionSettingsIn,
)
from app.seed import seed_if_empty
from app.service import (
    add_manual_item,
    add_manual_items,
    assign_store,
    clear_week,
    create_recipe,
    create_spot,
    create_store,
    delete_manual_item,
    delete_meal,
    delete_recipe,
    delete_spot,
    delete_store,
    get_recipe,
    list_recipes,
    list_spots,
    list_stores,
    move_meal,
    recipe_out,
    save_online_recipe,
    set_check,
    shopping_list,
    shopping_ntfy_message,
    update_recipe,
    update_spot,
    update_store,
    week_plan,
    week_start_for,
    write_meal,
)
from app.settings_store import (
    get_setting,
    ntfy_config,
    reminder_prefs,
    set_setting,
    vision_config,
    vision_credentials,
)
from app.stores import check_store_search

STATIC_DIR = Path(__file__).resolve().parent / "static"


class FreshStaticFiles(StaticFiles):
    def file_response(self, full_path, stat_result, scope, status_code=200):
        response = super().file_response(full_path, stat_result, scope, status_code)
        response.headers["Cache-Control"] = "no-cache"
        return response


def _warm_speech_model() -> None:
    try:
        load_model()
    except Exception:
        # The first Talk to add request will try again and report a clear error.
        pass


def index_html() -> str:
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    for asset in ("css/app.css", "js/app.js"):
        stamp = int((STATIC_DIR / asset).stat().st_mtime)
        html = html.replace(f"/static/{asset}", f"/static/{asset}?v={stamp}", 1)
    return html


def _plain_error(exc: RequestValidationError) -> str:
    messages = []
    for err in exc.errors():
        msg = str(err.get("msg") or "Check that entry.")
        if msg.startswith("Value error, "):
            msg = msg[len("Value error, ") :]
        if msg not in messages:
            messages.append(msg)
    return messages[0] if len(messages) == 1 else " ".join(messages)


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_if_empty(db)
    finally:
        db.close()
    stop = asyncio.Event()
    task = asyncio.create_task(reminder_loop(stop))
    asyncio.create_task(asyncio.to_thread(_warm_speech_model))
    yield
    stop.set()
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.mount("/static", FreshStaticFiles(directory=STATIC_DIR), name="static")


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": _plain_error(exc)})


@app.exception_handler(RecipeFetchError)
async def recipe_fetch_error(_: Request, exc: RecipeFetchError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


@app.exception_handler(RecipeScanError)
async def recipe_scan_error(_: Request, exc: RecipeScanError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


@app.exception_handler(SpeechError)
async def speech_error(_: Request, exc: SpeechError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


@app.exception_handler(NtfyError)
async def ntfy_error(_: Request, exc: NtfyError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code or 422, content={"detail": exc.message})


MANIFEST = {
    "name": "Meal Planner",
    "short_name": "Meals",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "background_color": "#f4efe4",
    "theme_color": "#9a4a24",
    "icons": [
        {"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
    ],
}


@app.get("/manifest.webmanifest")
def manifest() -> JSONResponse:
    return JSONResponse(MANIFEST, media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})


@app.get("/sw.js")
def service_worker() -> Response:
    body = (STATIC_DIR / "sw.js").read_text(encoding="utf-8")
    return Response(body, media_type="application/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/")
def index() -> HTMLResponse:
    return HTMLResponse(index_html(), headers={"Cache-Control": "no-cache"})


@app.get("/admin")
@app.get("/admin/")
def admin_page() -> HTMLResponse:
    return HTMLResponse(index_html(), headers={"Cache-Control": "no-cache"})


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "app": "Meal Planner"}


@app.get("/api/week")
def api_week(
    start: date | None = None,
    meal_type: str = "dinner",
    db: Session = Depends(get_db),
) -> dict:
    return week_plan(db, start or date.today(), meal_type)


@app.put("/api/week/{plan_date}")
def api_write_meal(plan_date: date, payload: MealWrite, db: Session = Depends(get_db)) -> dict:
    return write_meal(db, plan_date, payload)


@app.delete("/api/week/{plan_date}")
def api_delete_meal(plan_date: date, meal_type: str = "dinner", db: Session = Depends(get_db)) -> dict:
    delete_meal(db, plan_date, meal_type)
    return {"ok": True}


@app.post("/api/week/{plan_date}/move")
def api_move_meal(plan_date: date, payload: MealMove, db: Session = Depends(get_db)) -> dict:
    return move_meal(db, plan_date, payload)


@app.post("/api/week/{plan_date}/from-online")
def api_assign_online(plan_date: date, payload: OnlineAssign, db: Session = Depends(get_db)) -> dict:
    recipe = save_online_recipe(db, payload.recipe)
    meal = MealWrite(meal_type=payload.meal_type, recipe_id=recipe.id, title=recipe.title)
    return write_meal(db, plan_date, meal)


@app.delete("/api/week")
def api_clear_week(start: date | None = None, meal_type: str = "dinner", db: Session = Depends(get_db)) -> dict:
    return clear_week(db, start or date.today(), meal_type)


@app.get("/api/dinner-out")
def api_list_spots(db: Session = Depends(get_db)) -> list[dict]:
    return list_spots(db)


@app.post("/api/dinner-out", status_code=201)
def api_create_spot(payload: DinnerOutSpotIn, db: Session = Depends(get_db)) -> dict:
    return create_spot(db, payload)


@app.patch("/api/dinner-out/{spot_id}")
def api_update_spot(spot_id: int, payload: DinnerOutSpotUpdate, db: Session = Depends(get_db)) -> dict:
    return update_spot(db, spot_id, payload)


@app.delete("/api/dinner-out/{spot_id}", status_code=204)
def api_delete_spot(spot_id: int, db: Session = Depends(get_db)) -> Response:
    delete_spot(db, spot_id)
    return Response(status_code=204)


@app.get("/api/recipes")
def api_list_recipes(db: Session = Depends(get_db)) -> list[dict]:
    return list_recipes(db)


@app.post("/api/recipes", status_code=201)
def api_create_recipe(payload: RecipeIn, db: Session = Depends(get_db)) -> dict:
    return create_recipe(db, payload)


@app.get("/api/recipes/search")
def api_search_recipes(q: str = Query(min_length=1)) -> dict:
    return {"query": q, "results": search_online_recipes(q)}


@app.post("/api/recipes/import")
def api_import_recipe(payload: ImportUrl) -> dict:
    return import_recipe_from_url(payload.url)


@app.post("/api/recipes/scrape-image")
async def api_scrape_recipe_image(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> dict:
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise RecipeScanError("That image is too large. Use a photo under 15 MB.")
    return extract_recipe_from_image(data, file.content_type, vision_credentials(db))


@app.get("/api/recipes/{recipe_id}")
def api_get_recipe(recipe_id: int, db: Session = Depends(get_db)) -> dict:
    return recipe_out(get_recipe(db, recipe_id))


@app.patch("/api/recipes/{recipe_id}")
def api_update_recipe(recipe_id: int, payload: RecipeUpdate, db: Session = Depends(get_db)) -> dict:
    return update_recipe(db, recipe_id, payload)


@app.delete("/api/recipes/{recipe_id}", status_code=204)
def api_delete_recipe(recipe_id: int, db: Session = Depends(get_db)) -> Response:
    delete_recipe(db, recipe_id)
    return Response(status_code=204)


@app.post("/api/speech/chunk")
async def api_speech_chunk(request: Request) -> dict:
    payload = await request.json()
    assembled = accept_audio_chunk(
        str((payload or {}).get("upload_id") or ""),
        int((payload or {}).get("index") or 0),
        int((payload or {}).get("total") or 0),
        str((payload or {}).get("chunk") or ""),
        str((payload or {}).get("content_type") or "application/octet-stream"),
    )
    if assembled is None:
        return {"ok": True}
    if len(assembled) > MAX_AUDIO_BYTES:
        raise SpeechError("That recording is too long. Try a shorter grocery phrase.")
    text = await asyncio.to_thread(
        transcribe_audio,
        assembled,
        str((payload or {}).get("content_type") or "application/octet-stream"),
    )
    return {"text": text}


@app.post("/api/speech/transcribe")
async def api_transcribe_speech(request: Request) -> dict:
    content_type = request.headers.get("content-type", "")
    if content_type.lower().startswith("application/json"):
        payload = await request.json()
        encoded = str((payload or {}).get("audio_base64") or "")
        try:
            data = base64.b64decode(encoded, validate=True)
        except Exception as exc:
            raise SpeechError("I didn't hear anything. Tap Talk to add items and try again.") from exc
        content_type = str((payload or {}).get("content_type") or "application/octet-stream")
    elif content_type.lower().startswith("multipart/"):
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise SpeechError("I didn't hear anything. Tap Talk to add items and try again.")
        data = await upload.read(MAX_AUDIO_BYTES + 1)
        content_type = getattr(upload, "content_type", None) or content_type
    else:
        data = await request.body()
    if len(data) > MAX_AUDIO_BYTES:
        raise SpeechError("That recording is too long. Try a shorter grocery phrase.")
    text = await asyncio.to_thread(transcribe_audio, data, content_type)
    return {"text": text}


@app.get("/api/shopping")
def api_shopping(
    start: date | None = None,
    meal_type: str = "dinner",
    store_id: int | None = None,
    db: Session = Depends(get_db),
) -> dict:
    return shopping_list(db, start or date.today(), meal_type, store_id)


@app.put("/api/shopping/check")
def api_check_item(payload: CheckIn, db: Session = Depends(get_db)) -> dict:
    return set_check(db, payload.week_start, payload.item_key, payload.checked)


@app.post("/api/shopping/manual")
def api_add_manual(payload: ManualItemIn, db: Session = Depends(get_db)) -> dict:
    return add_manual_item(db, payload.week_start or date.today(), payload.name, payload.store_id)


@app.post("/api/shopping/manual-batch")
def api_add_manual_batch(payload: ManualItemsIn, db: Session = Depends(get_db)) -> dict:
    return add_manual_items(db, payload.week_start or date.today(), payload.names, payload.store_id)


@app.delete("/api/shopping/manual/{item_id}")
def api_delete_manual(item_id: int, db: Session = Depends(get_db)) -> dict:
    return delete_manual_item(db, item_id)


@app.put("/api/shopping/assign")
def api_assign_store(payload: AssignStoreIn, db: Session = Depends(get_db)) -> dict:
    return assign_store(db, payload.week_start, payload.item_key, payload.store_id)


@app.post("/api/shopping/send-ntfy")
def api_send_shopping(
    start: date | None = None,
    meal_type: str = "dinner",
    db: Session = Depends(get_db),
) -> dict:
    payload = shopping_list(db, start or date.today(), meal_type)
    message = shopping_ntfy_message(payload)
    result = send_configured(db, message, title="Shopping list", tags="shopping_cart")
    return {"ok": True, "message": message, "ntfy": result}


@app.get("/api/stores")
def api_stores(enabled_only: bool = False, db: Session = Depends(get_db)) -> list[dict]:
    return list_stores(db, enabled_only=enabled_only)


@app.post("/api/stores", status_code=201)
def api_create_store(payload: StoreIn, db: Session = Depends(get_db)) -> dict:
    return create_store(db, payload)


@app.patch("/api/stores/{store_id}")
def api_update_store(store_id: int, payload: StoreUpdate, db: Session = Depends(get_db)) -> dict:
    return update_store(db, store_id, payload)


@app.delete("/api/stores/{store_id}", status_code=204)
def api_delete_store(store_id: int, db: Session = Depends(get_db)) -> Response:
    delete_store(db, store_id)
    return Response(status_code=204)


@app.post("/api/stores/check")
def api_check_store(payload: StoreCheckIn, db: Session = Depends(get_db)) -> dict:
    store = db.get(Store, payload.store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="That store is not saved.")
    return check_store_search(
        {
            "id": store.id,
            "name": store.name,
            "search_url_template": store.search_url_template,
        },
        payload.item_name,
    )


@app.get("/api/admin/vision")
def api_get_vision(db: Session = Depends(get_db)) -> dict:
    return vision_config(db)


@app.put("/api/admin/vision")
def api_put_vision(payload: VisionSettingsIn, db: Session = Depends(get_db)) -> dict:
    set_setting(db, "vision_api_base_url", payload.base_url)
    set_setting(db, "vision_model", payload.model.strip())
    if payload.clear_api_key:
        set_setting(db, "vision_api_key", "")
    elif payload.api_key:
        set_setting(db, "vision_api_key", payload.api_key.strip())
    db.commit()
    return vision_config(db)


@app.get("/api/admin/ntfy")
def api_get_ntfy(db: Session = Depends(get_db)) -> dict:
    return ntfy_config(db)


@app.put("/api/admin/ntfy")
def api_put_ntfy(payload: NtfySettingsIn, db: Session = Depends(get_db)) -> dict:
    set_setting(db, "ntfy_server_url", payload.server_url)
    set_setting(db, "ntfy_topic", payload.topic.strip())
    set_setting(db, "timezone", payload.timezone.strip() or "America/New_York")
    set_setting(db, "ntfy_enabled", "1" if payload.enabled else "0")
    if payload.clear_token:
        set_setting(db, "ntfy_token", "")
    elif payload.token:
        set_setting(db, "ntfy_token", payload.token.strip())
    db.commit()
    return ntfy_config(db)


@app.post("/api/admin/ntfy/test")
def api_test_ntfy(db: Session = Depends(get_db)) -> dict:
    config = ntfy_config(db)
    result = publish(
        config["server_url"],
        config["topic"],
        "Meal Planner can send reminders to this topic.",
        title="Meal Planner test",
        priority=3,
        tags="white_check_mark",
        token=get_setting(db, "ntfy_token") or None,
    )
    return {"ok": True, "detail": "Test notification sent.", "ntfy": result}


@app.get("/api/reminders")
def api_reminders(db: Session = Depends(get_db)) -> dict:
    return {"prefs": reminder_prefs(db), "custom": list_custom(db), "ntfy": ntfy_config(db)}


@app.put("/api/reminders/prefs")
def api_reminder_prefs(payload: ReminderPrefsIn, db: Session = Depends(get_db)) -> dict:
    from app.reminders import parse_hhmm

    data = payload.model_dump(exclude_unset=True)
    mapping = {
        "dinner_enabled": "dinner_reminder_enabled",
        "dinner_time": "dinner_reminder_time",
        "weekly_enabled": "weekly_reminder_enabled",
        "weekly_weekday": "weekly_reminder_weekday",
        "weekly_time": "weekly_reminder_time",
    }
    for field, key in mapping.items():
        if field not in data or data[field] is None:
            continue
        value = data[field]
        if field.endswith("_time"):
            parse_hhmm(value)
        if field.endswith("_enabled"):
            value = "1" if value else "0"
        set_setting(db, key, str(value))
    db.commit()
    return reminder_prefs(db)


@app.post("/api/reminders/custom", status_code=201)
def api_create_custom(payload: CustomReminderIn, db: Session = Depends(get_db)) -> dict:
    try:
        return create_custom(db, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.patch("/api/reminders/custom/{reminder_id}")
def api_update_custom(reminder_id: int, payload: CustomReminderUpdate, db: Session = Depends(get_db)) -> dict:
    try:
        return update_custom(db, reminder_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.delete("/api/reminders/custom/{reminder_id}", status_code=204)
def api_delete_custom(reminder_id: int, db: Session = Depends(get_db)) -> Response:
    delete_custom(db, reminder_id)
    return Response(status_code=204)
