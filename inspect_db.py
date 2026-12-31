import sqlite3
from pathlib import Path

for db_path in Path(".").rglob("*.db"):
    if "venv" in str(db_path) or ".venv" in str(db_path):
        continue

    print("\n" + "=" * 60)
    print("DATABASE:", db_path.resolve())
    print("SIZE:", db_path.stat().st_size, "bytes")

    try:
        conn = sqlite3.connect(str(db_path))
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()

        print("TABLES:", [row[0] for row in tables])

        if "order" in [row[0] for row in tables]:
            print("ORDER COLUMNS:")
            for col in conn.execute('PRAGMA table_info("order")'):
                print(col[1])

        conn.close()
    except Exception as e:
        print("ERROR:", e)
