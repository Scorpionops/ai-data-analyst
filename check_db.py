import sqlite3

conn = sqlite3.connect("ev_charging.db")
rows = conn.execute(
    "SELECT name, sql FROM sqlite_master WHERE type='table'"
).fetchall()
conn.close()

if not rows:
    print("[!] No tables found. Run setup_db.py first.")
else:
    for name, sql in rows:
        print(f"TABLE: {name}")
        print(sql)
        print("-" * 40)