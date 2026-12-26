import os
import sqlite3

candidates = ["instance/shop.db", "shop.db"]
db_path = next((p for p in candidates if os.path.exists(p)), None)

if not db_path:
    raise FileNotFoundError("shop.db ဖိုင်ကို instance/shop.db သို့မဟုတ် shop.db နေရာမှာ မတွေ့ပါ။")

conn = sqlite3.connect(db_path)
cur = conn.cursor()

cols = [row[1] for row in cur.execute('PRAGMA table_info("order")').fetchall()]
if "phone" not in cols:
    cur.execute('ALTER TABLE "order" ADD COLUMN phone VARCHAR(30)')
if "shipping_address" not in cols:
    cur.execute('ALTER TABLE "order" ADD COLUMN shipping_address TEXT')

conn.commit()
conn.close()
print("DONE! Updated:", db_path)