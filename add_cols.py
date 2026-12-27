"""Safely add payment columns to the application's instance database."""
from datetime import datetime
from pathlib import Path
import shutil
import sqlite3

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "instance" / "shop.db"

if not DB_PATH.exists():
    raise FileNotFoundError(f"Application database not found: {DB_PATH}")

with sqlite3.connect(DB_PATH) as conn:
    tables = {row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}
    if "order" not in tables:
        raise RuntimeError(f"The expected 'order' table is missing from {DB_PATH}")

    columns = {row[1] for row in conn.execute('PRAGMA table_info("order")')}
    missing = {"payment_method", "payment_ref"} - columns

    if missing:
        backup = DB_PATH.with_name(
            f"shop_backup_before_payment_migration_{datetime.now():%Y%m%d_%H%M%S}.db"
        )
        shutil.copy2(DB_PATH, backup)
        if "payment_method" not in columns:
            conn.execute('ALTER TABLE "order" ADD COLUMN payment_method VARCHAR(50) DEFAULT \'COD\'')
        if "payment_ref" not in columns:
            conn.execute('ALTER TABLE "order" ADD COLUMN payment_ref VARCHAR(120)')
        print(f"Backup created: {backup}")
    else:
        print("Payment columns already exist; no migration required.")

print(f"Database checked: {DB_PATH}")
