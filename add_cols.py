import os
import sqlite3

candidates = ["instance/shop.db", "shop.db"]
db_path = None

for path in candidates:
    if os.path.exists(path):
        conn = sqlite3.connect(path)
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        conn.close()
        print(f"Checked {path} -> tables: {tables}")
        if "order" in tables:
            db_path = path
            break

if not db_path:
    print("Error: 'order' table not found in shop.db or instance/shop.db")
else:
    print("Updating DB:", db_path)
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cols = [row[1] for row in cur.execute('PRAGMA table_info("order")')]

    if "payment_method" not in cols:
        cur.execute("""ALTER TABLE "order" ADD COLUMN payment_method VARCHAR(50) DEFAULT 'COD'""")
        print("Added payment_method")

    if "payment_ref" not in cols:
        cur.execute("""ALTER TABLE "order" ADD COLUMN payment_ref VARCHAR(120)""")
        print("Added payment_ref")

    conn.commit()
    conn.close()
    print("Done!")