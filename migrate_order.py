"""Safely add legacy order contact columns to the same DB used by app.py."""
from datetime import datetime
from pathlib import Path
import shutil
import sqlite3

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "instance" / "shop.db"

if not DB_PATH.exists():
    raise FileNotFoundError(
        f"Application database not found: {DB_PATH}. "
        "Check that the project has been started with the expected instance database."
    )

with sqlite3.connect(DB_PATH) as conn:
    tables = {row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}
    if "order" not in tables:
        raise RuntimeError(f"The expected 'order' table is missing from {DB_PATH}")

    columns = {row[1] for row in conn.execute('PRAGMA table_info("order")')}
    missing = {"phone", "shipping_address"} - columns

    if missing:
        backup = DB_PATH.with_name(
            f"shop_backup_before_order_migration_{datetime.now():%Y%m%d_%H%M%S}.db"
        )
        shutil.copy2(DB_PATH, backup)
        if "phone" not in columns:
            conn.execute('ALTER TABLE "order" ADD COLUMN phone VARCHAR(30)')
        if "shipping_address" not in columns:
            conn.execute('ALTER TABLE "order" ADD COLUMN shipping_address TEXT')
        print(f"Backup created: {backup}")
    else:
        print("Order columns already exist; no migration required.")

print(f"Database checked: {DB_PATH}")
