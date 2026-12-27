import requests
import pandas as pd
import sqlite3
from datetime import datetime, timezone

APIS = [
    {
        "source": "weather",
        "url": "https://api.open-meteo.com/v1/forecast",
        "params": {
            "latitude": 13.08,
            "longitude": 80.27,
            "current": "temperature_2m,relative_humidity_2m,wind_speed_10m"
        }
    },
    {
        "source": "air_quality",
        "url": "https://air-quality-api.open-meteo.com/v1/air-quality",
        "params": {
            "latitude": 13.08,
            "longitude": 80.27,
            "current": "us_aqi,pm2_5,pm10"
        }
    },
    {
        "source": "marine",
        "url": "https://marine-api.open-meteo.com/v1/marine",
        "params": {
            "latitude": 13.1,
            "longitude": 80.4,
            "current": "wave_height,wave_direction,wave_period"
        }
    }
]

def fetch_and_save():
    rows = []
    for api in APIS:
        params = {**api["params"], "timezone": "Asia/Kolkata"}
        try:
            response = requests.get(api["url"], params=params, timeout=20)
            response.raise_for_status()
            data = response.json()
            current = data["current"]

            row = {
                "source": api["source"],
                "latitude": data["latitude"],
                "longitude": data["longitude"],
                "data_time": current["time"],
                "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
                "temperature_c": current.get("temperature_2m"),
                "humidity_pct": current.get("relative_humidity_2m"),
                "wind_speed_kmh": current.get("wind_speed_10m"),
                "us_aqi": current.get("us_aqi"),
                "pm2_5": current.get("pm2_5"),
                "pm10": current.get("pm10"),
                "wave_height_m": current.get("wave_height"),
                "wave_direction_deg": current.get("wave_direction"),
                "wave_period_s": current.get("wave_period")
            }
            rows.append(row)
            print(f"Fetched: {api['source']}")
        except Exception as e:
            print(f"Failed: {api['source']} - {e}")

    if not rows:
        print("No data fetched.")
        return

    df = pd.DataFrame(rows)
    with sqlite3.connect("analyst.db") as conn:
        df.to_sql("live_data", conn, if_exists="append", index=False)

    print(df.to_string(index=False))
    print("Saved to analyst.db -> live_data")

if __name__ == "__main__":
    fetch_and_save()