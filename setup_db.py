import sqlite3
import pandas as pd
import numpy as np

np.random.seed(42)
n = 500

df = pd.DataFrame({
    "station_id": range(1, n + 1),
    "station_name": np.random.choice(["Hero Charge", "hero charge", "HeroCharge ", "EV Point"], n),
    "city": np.random.choice(["Bengaluru", "bengaluru", "Delhi", "Mumbai", None], n),
    "charger_type": np.random.choice(["AC", "DC", "dc", "Type-2", None], n),
    "power_kw": np.random.choice([7.2, 11, 22, 50, 150, -1], n),
    "session_kwh": np.random.uniform(5, 80, n).round(2),
    "revenue_inr": np.random.uniform(100, 1500, n).round(2),
    "session_date": pd.date_range("2025-01-01", periods=n, freq="D").strftime("%Y-%m-%d"),
})

df = pd.concat([df, df.sample(20)], ignore_index=True)

conn = sqlite3.connect("ev_charging.db")
df.to_sql("charging_sessions", conn, if_exists="replace", index=False)
conn.close()
print("[OK] ev_charging.db created")