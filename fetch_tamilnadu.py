import requests
import pandas as pd
import sqlite3
from datetime import datetime, timezone

# All 38 districts of Tamil Nadu + major towns (district headquarters & key towns)
TN_LOCATIONS = [
    # (city/town, district, lat, lon)
    ("Chennai", "Chennai", 13.0827, 80.2707),
    ("Ariyalur", "Ariyalur", 11.1400, 79.0700),
    ("Chengalpattu", "Chengalpattu", 12.6920, 79.9760),
    ("Maraimalai Nagar", "Chengalpattu", 12.7840, 80.0230),
    ("Coimbatore", "Coimbatore", 11.0168, 76.9558),
    ("Pollachi", "Coimbatore", 10.6570, 77.0080),
    ("Mettupalayam", "Coimbatore", 11.2980, 76.9360),
    ("Cuddalore", "Cuddalore", 11.7480, 79.7714),
    ("Chidambaram", "Cuddalore", 11.3990, 79.6910),
    ("Dharmapuri", "Dharmapuri", 12.1211, 78.1583),
    ("Harur", "Dharmapuri", 12.0670, 78.5010),
    ("Dindigul", "Dindigul", 10.3624, 77.9695),
    ("Palani", "Dindigul", 10.4500, 77.5210),
    ("Kodaikanal", "Dindigul", 10.2381, 77.4894),
    ("Erode", "Erode", 11.3410, 77.7172),
    ("Bhavani", "Erode", 11.4460, 77.6810),
    ("Gobichettipalayam", "Erode", 11.4540, 77.4380),
    ("Kallakurichi", "Kallakurichi", 11.7385, 78.9596),
    ("Kancheepuram", "Kancheepuram", 12.8342, 79.7036),
    ("Kanyakumari", "Kanyakumari", 8.0883, 77.5385),
    ("Nagercoil", "Kanyakumari", 8.1833, 77.4300),
    ("Karur", "Karur", 10.9601, 78.0766),
    ("Kulithalai", "Karur", 10.9360, 78.4160),
    ("Krishnagiri", "Krishnagiri", 12.5186, 78.2137),
    ("Hosur", "Krishnagiri", 12.7409, 77.8253),
    ("Madurai", "Madurai", 9.9252, 78.1198),
    ("Melur", "Madurai", 10.0460, 78.3380),
    ("Usilampatti", "Madurai", 9.9710, 77.7860),
    ("Nagapattinam", "Nagapattinam", 10.7672, 79.8449),
    ("Mayiladuthurai", "Mayiladuthurai", 11.1018, 79.6525),
    ("Namakkal", "Namakkal", 11.2189, 78.1677),
    ("Tiruchengode", "Namakkal", 11.3800, 77.8950),
    ("Perambalur", "Perambalur", 11.2340, 78.8810),
    ("Pudukkottai", "Pudukkottai", 10.3813, 78.8214),
    ("Aranthangi", "Pudukkottai", 10.1720, 78.9950),
    ("Ramanathapuram", "Ramanathapuram", 9.3639, 78.8395),
    ("Rameswaram", "Ramanathapuram", 9.2876, 79.3129),
    ("Ranipet", "Ranipet", 12.9249, 79.3300),
    ("Arakkonam", "Ranipet", 13.0840, 79.6710),
    ("Salem", "Salem", 11.6643, 78.1460),
    ("Attur", "Salem", 11.5940, 78.5950),
    ("Mettur", "Salem", 11.7880, 77.8010),
    ("Sivaganga", "Sivaganga", 9.8470, 78.4800),
    ("Karaikudi", "Sivaganga", 10.0710, 78.7710),
    ("Tenkasi", "Tenkasi", 8.9594, 77.3152),
    ("Sankarankovil", "Tenkasi", 9.1700, 77.5500),
    ("Thanjavur", "Thanjavur", 10.7870, 79.1378),
    ("Kumbakonam", "Thanjavur", 10.9600, 79.3780),
    ("Theni", "Theni", 10.0104, 77.4768),
    ("Bodinayakanur", "Theni", 10.0100, 77.3500),
    ("Thoothukudi", "Thoothukudi", 8.7642, 78.1348),
    ("Tiruchirappalli", "Tiruchirappalli", 10.7905, 78.7047),
    ("Srirangam", "Tiruchirappalli", 10.8620, 78.6900),
    ("Tirunelveli", "Tirunelveli", 8.7139, 77.7567),
    ("Nanguneri", "Tirunelveli", 8.4890, 77.6540),
    ("Tirupathur", "Tirupathur", 12.4950, 78.5670),
    ("Tiruvallur", "Tiruvallur", 13.1439, 79.9086),
    ("Avadi", "Tiruvallur", 13.1150, 80.1000),
    ("Tiruvannamalai", "Tiruvannamalai", 12.2253, 79.0747),
    ("Arani", "Tiruvannamalai", 12.6700, 79.2850),
    ("Tiruvarur", "Tiruvarur", 10.7724, 79.6368),
    ("Thiruthuraipoondi", "Tiruvarur", 10.7700, 79.6300),
    ("Vellore", "Vellore", 12.9165, 79.1325),
    ("Ambur", "Vellore", 12.7900, 78.7160),
    ("Viluppuram", "Viluppuram", 11.9401, 79.4861),
    ("Tindivanam", "Viluppuram", 12.2340, 79.6550),
    ("Virudhunagar", "Virudhunagar", 9.5851, 77.9624),
    ("Sivakasi", "Virudhunagar", 9.4530, 77.7980),
    ("Rajapalayam", "Virudhunagar", 9.4500, 77.5500),
    # Additional major towns / taluk headquarters
    ("Tambaram", "Chengalpattu", 12.9249, 80.1000),
    ("Poonamallee", "Tiruvallur", 13.0470, 80.0950),
    ("Guduvancheri", "Chengalpattu", 12.8450, 80.0600),
    ("Sriperumbudur", "Kancheepuram", 12.9670, 79.9420),
    ("Cheyyar", "Tiruvannamalai", 12.6600, 79.5450),
    ("Arakkonam", "Ranipet", 13.0840, 79.6710),
    ("Vaniyambadi", "Tirupathur", 12.6820, 78.6200),
    ("Dharmapuri", "Dharmapuri", 12.1211, 78.1583),
    ("Pennagaram", "Dharmapuri", 12.1300, 77.8900),
    ("Omalur", "Salem", 11.7430, 78.0450),
    ("Rasipuram", "Namakkal", 11.4700, 78.1800),
    ("Sathyamangalam", "Erode", 11.5060, 77.2380),
    ("Dharapuram", "Tiruppur", 10.7300, 77.5200),
    ("Tiruppur", "Tiruppur", 11.1085, 77.3411),
    ("Avinashi", "Tiruppur", 11.1930, 77.2690),
    ("Udumalaipettai", "Tiruppur", 10.5880, 77.2460),
    ("Coonoor", "Nilgiris", 11.3530, 76.7950),
    ("Ooty", "Nilgiris", 11.4102, 76.6950),
    ("Gudalur", "Nilgiris", 11.5010, 76.4930),
    ("Aruppukottai", "Virudhunagar", 9.5120, 78.0990),
    ("Paramakudi", "Ramanathapuram", 9.5440, 78.5910),
    ("Tiruchendur", "Thoothukudi", 8.4960, 78.1190),
    ("Ambasamudram", "Tirunelveli", 8.7020, 77.4530),
    ("Kovilpatti", "Thoothukudi", 9.1720, 77.8690),
    ("Pattukkottai", "Thanjavur", 10.4250, 79.3200),
    ("Peravurani", "Thanjavur", 10.2860, 79.2010),
    ("Mannargudi", "Tiruvarur", 10.4880, 79.4510),
    ("Vedaranyam", "Nagapattinam", 10.3750, 79.8510),
    ("Sirkazhi", "Mayiladuthurai", 11.2370, 79.7350),
]


def fetch_tn():
    rows = []
    print(f"[*] Fetching live weather + AQI for {len(TN_LOCATIONS)} Tamil Nadu locations...")

    for idx, (city, district, lat, lon) in enumerate(TN_LOCATIONS):
        # Weather
        try:
            r = requests.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,precipitation",
                    "timezone": "Asia/Kolkata"
                },
                timeout=15
            )
            r.raise_for_status()
            cur = r.json().get("current", {})

            # Inject realistic messiness: occasional lowercase town name / null humidity
            town_name = city.lower() if idx % 13 == 0 else city
            hum = cur.get("relative_humidity_2m")
            if idx % 29 == 0:
                hum = None

            rows.append({
                "town": town_name,
                "district": district,
                "state": "Tamil Nadu",
                "latitude": lat,
                "longitude": lon,
                "source": "weather",
                "data_time": cur.get("time"),
                "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
                "temperature_c": cur.get("temperature_2m"),
                "humidity_pct": hum,
                "wind_speed_kmh": cur.get("wind_speed_10m"),
                "precipitation_mm": cur.get("precipitation"),
                "us_aqi": None,
                "pm2_5": None,
                "pm10": None,
            })
        except Exception as e:
            print(f"  [!] Weather failed {city}: {e}")

        # Air Quality
        try:
            r = requests.get(
                "https://air-quality-api.open-meteo.com/v1/air-quality",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "us_aqi,pm2_5,pm10",
                    "timezone": "Asia/Kolkata"
                },
                timeout=15
            )
            r.raise_for_status()
            cur = r.json().get("current", {})

            rows.append({
                "town": city,
                "district": district,
                "state": "Tamil Nadu",
                "latitude": lat,
                "longitude": lon,
                "source": "air_quality",
                "data_time": cur.get("time"),
                "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
                "temperature_c": None,
                "humidity_pct": None,
                "wind_speed_kmh": None,
                "precipitation_mm": None,
                "us_aqi": cur.get("us_aqi"),
                "pm2_5": cur.get("pm2_5"),
                "pm10": cur.get("pm10"),
            })
        except Exception as e:
            print(f"  [!] AQI failed {city}: {e}")

    return pd.DataFrame(rows)


if __name__ == "__main__":
    df = fetch_tn()
    if not df.empty:
        conn = sqlite3.connect("analyst.db")
        df.to_sql("live_data", conn, if_exists="replace", index=False)
        conn.close()
        print(f"[OK] Saved {len(df)} live rows across {df['district'].nunique()} districts / {df['town'].nunique()} towns -> analyst.db (table: live_data)")