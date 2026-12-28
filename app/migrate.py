"""Bring an existing SQLite database up to the current grocery-list schema."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine


def _table_names(connection) -> set[str]:
    rows = connection.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).all()
    return {row[0] for row in rows}


def _columns(connection, table: str) -> set[str]:
    rows = connection.execute(text(f"PRAGMA table_info({table})")).all()
    return {row[1] for row in rows}


def _remap_manual_checks(connection, remap: dict[int, int]) -> None:
    if not remap or "shopping_checks" not in _table_names(connection):
        return
    for old_id, new_id in remap.items():
        old_key = f"manual:{old_id}"
        new_key = f"manual:{new_id}"
        old_rows = connection.execute(
            text("SELECT id, week_start, checked FROM shopping_checks WHERE item_key = :key"),
            {"key": old_key},
        ).all()
        for check_id, week_start, checked in old_rows:
            existing = connection.execute(
                text(
                    "SELECT id, checked FROM shopping_checks "
                    "WHERE week_start = :week_start AND item_key = :key"
                ),
                {"week_start": week_start, "key": new_key},
            ).first()
            if existing is None:
                connection.execute(
                    text("UPDATE shopping_checks SET item_key = :new_key WHERE id = :id"),
                    {"new_key": new_key, "id": check_id},
                )
            else:
                if checked and not existing[1]:
                    connection.execute(
                        text("UPDATE shopping_checks SET checked = 1 WHERE id = :id"),
                        {"id": existing[0]},
                    )
                connection.execute(text("DELETE FROM shopping_checks WHERE id = :id"), {"id": check_id})


def _rebuild_manual_items(connection) -> None:
    columns = _columns(connection, "shopping_manual_items")
    if "week_start" not in columns and "checked" not in columns:
        return
    rows = connection.execute(
        text("SELECT id, name, created_at FROM shopping_manual_items ORDER BY id")
    ).all()
    kept: dict[str, int] = {}
    remap: dict[int, int] = {}
    survivors: list[tuple[int, str, object]] = []
    for item_id, name, created_at in rows:
        key = (name or "").strip().lower()
        if not key:
            continue
        if key in kept:
            remap[item_id] = kept[key]
            continue
        kept[key] = item_id
        survivors.append((item_id, name.strip(), created_at))
    _remap_manual_checks(connection, remap)
    connection.execute(text("DROP TABLE IF EXISTS shopping_manual_items_new"))
    connection.execute(
        text(
            """
            CREATE TABLE shopping_manual_items_new (
                id INTEGER NOT NULL PRIMARY KEY,
                name VARCHAR(200) NOT NULL,
                created_at DATETIME NOT NULL
            )
            """
        )
    )
    for item_id, name, created_at in survivors:
        connection.execute(
            text(
                "INSERT INTO shopping_manual_items_new (id, name, created_at) "
                "VALUES (:id, :name, :created_at)"
            ),
            {"id": item_id, "name": name, "created_at": created_at},
        )
    connection.execute(text("DROP TABLE shopping_manual_items"))
    connection.execute(text("ALTER TABLE shopping_manual_items_new RENAME TO shopping_manual_items"))
    if remap and "shopping_checks" in _table_names(connection):
        dropped = [f"manual:{item_id}" for item_id in remap]
        for key in dropped:
            connection.execute(text("DELETE FROM shopping_checks WHERE item_key = :key"), {"key": key})


def migrate_schema(engine: Engine) -> None:
    if not str(engine.url).startswith("sqlite"):
        return
    with engine.begin() as connection:
        tables = _table_names(connection)
        if "shopping_manual_items" in tables:
            _rebuild_manual_items(connection)
        connection.execute(text("DROP TABLE IF EXISTS shopping_assignments"))
        connection.execute(text("DROP TABLE IF EXISTS stores"))
