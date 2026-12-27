import os
import re
import sqlite3
import time
import requests
import sqlglot
import pandas as pd
import plotly.express as px
import streamlit as st
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
from sqlalchemy import create_engine, text
from langchain_groq import ChatGroq
from dotenv import load_dotenv

load_dotenv()

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
DB_PATH = "analyst.db"
MODEL_NAME = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

llm = ChatGroq(temperature=0, model_name=MODEL_NAME, api_key=GROQ_API_KEY)
READONLY_ENGINE = create_engine(f"sqlite:///file:{DB_PATH}?mode=ro&uri=true")


def get_schema() -> str:
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    conn.close()
    return "\n\n".join(r[0] for r in rows if r[0])


def get_stats():
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    out = []
    for (t,) in rows:
        c = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        out.append({"table": t, "rows": c})
    conn.close()
    return out


def cleanup_duplicates():
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.execute("""
            DELETE FROM live_data
            WHERE rowid NOT IN (
                SELECT MAX(rowid) FROM live_data
                GROUP BY LOWER(town), source
            )
        """)
        conn.commit()
        conn.close()
    except Exception:
        pass


SCHEMA = get_schema()
STATS = get_stats()
TOTAL_ROWS = sum(s["rows"] for s in STATS)


def fetch_live_city(town: str):
    try:
        geo = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": town, "count": 1, "countryCode": "IN"},
            timeout=12,
        )
        geo.raise_for_status()
        res = geo.json().get("results", [])
        if not res:
            return None

        lat, lon = res[0]["latitude"], res[0]["longitude"]
        district = res[0].get("admin1", "Unknown")
        name = res[0].get("name", town)

        w = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,precipitation",
                "timezone": "Asia/Kolkata",
            },
            timeout=12,
        )
        w.raise_for_status()
        cur = w.json().get("current", {})

        aqi_val = pm25_val = pm10_val = None
        try:
            a = requests.get(
                "https://air-quality-api.open-meteo.com/v1/air-quality",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "us_aqi,pm2_5,pm10",
                    "timezone": "Asia/Kolkata",
                },
                timeout=12,
            )
            a.raise_for_status()
            ac = a.json().get("current", {})
            aqi_val, pm25_val, pm10_val = (
                ac.get("us_aqi"),
                ac.get("pm2_5"),
                ac.get("pm10"),
            )
        except Exception:
            pass

        now = datetime.now(timezone.utc).isoformat()
        rows = [
            {
                "town": name,
                "district": district,
                "state": "Tamil Nadu",
                "latitude": lat,
                "longitude": lon,
                "source": "weather",
                "data_time": cur.get("time"),
                "fetched_at_utc": now,
                "temperature_c": cur.get("temperature_2m"),
                "humidity_pct": cur.get("relative_humidity_2m"),
                "wind_speed_kmh": cur.get("wind_speed_10m"),
                "precipitation_mm": cur.get("precipitation"),
                "us_aqi": None,
                "pm2_5": None,
                "pm10": None,
            },
            {
                "town": name,
                "district": district,
                "state": "Tamil Nadu",
                "latitude": lat,
                "longitude": lon,
                "source": "air_quality",
                "data_time": cur.get("time"),
                "fetched_at_utc": now,
                "temperature_c": None,
                "humidity_pct": None,
                "wind_speed_kmh": None,
                "precipitation_mm": None,
                "us_aqi": aqi_val,
                "pm2_5": pm25_val,
                "pm10": pm10_val,
            },
        ]
        conn = sqlite3.connect(DB_PATH)
        pd.DataFrame(rows).to_sql("live_data", conn, if_exists="append", index=False)
        conn.close()
        cleanup_duplicates()
        return rows[0]
    except Exception:
        return None


def refresh_multi_cities(cities, progress_cb=None):
    results = []
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = {ex.submit(fetch_live_city, c): c for c in cities}
        for i, fut in enumerate(as_completed(futs), 1):
            r = fut.result()
            results.append(r)
            if progress_cb:
                progress_cb(i, len(cities), futs[fut])
    return results


FORBIDDEN = [
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "TRUNCATE",
    "CREATE", "REPLACE", "ATTACH", "DETACH", "VACUUM", "PRAGMA",
]


def sanitize_sql(raw: str) -> str:
    m = re.search(r"```(?:sql)?\s*(.*?)```", raw, re.DOTALL | re.IGNORECASE)
    sql = m.group(1).strip() if m else raw.strip()
    sql = re.sub(r"^\s*(here\s+is\s+the\s+query\s*:?\s*)", "", sql, flags=re.IGNORECASE)
    sql = re.sub(r"^\s*(SQL|Query)\s*:\s*", "", sql, flags=re.IGNORECASE)
    m2 = re.search(r"\bSELECT\b.*", sql, flags=re.DOTALL | re.IGNORECASE)
    if m2 and not sql.upper().startswith("SELECT"):
        sql = m2.group(0)
    return sql.rstrip(";").strip()


def validate_sql(sql: str):
    if not sql:
        return False, "Empty query."
    if not re.match(r"^\s*SELECT\b", sql, re.IGNORECASE):
        return False, "Only SELECT queries are allowed."
    for kw in FORBIDDEN:
        if re.search(rf"\b{kw}\b", sql, re.IGNORECASE):
            return False, f"Forbidden keyword detected: {kw}"
    if "--" in sql or "/*" in sql:
        return False, "SQL comments are not allowed."
    if ";" in sql:
        return False, "Multiple statements are not allowed."
    try:
        tree = sqlglot.parse_one(sql, read="sqlite")
    except Exception as e:
        return False, f"SQL parse error: {e}"
    if not isinstance(tree, sqlglot.exp.Select):
        return False, "Not a SELECT statement."
    return True, "OK"


def call_llm(prompt: str) -> str:
    return llm.invoke(prompt).content


st.set_page_config(page_title="AXIOMIQ — Live Intelligence Console", layout="wide", page_icon="🛰️")

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;600&display=swap');
html, body, [class*="css"] { font-family: 'Inter', sans-serif; }
.stApp {
    background: radial-gradient(circle at 20% 0%, #121225 0%, #090910 50%, #030305 100%);
    color: #eaeaf5;
}
section[data-testid="stSidebar"] {
    background: rgba(14,14,26,0.85) !important;
    backdrop-filter: blur(24px);
    border-right: 1px solid rgba(255,255,255,0.06);
}
div[data-testid="stVerticalBlockBorderWrapper"] {
    background: rgba(255,255,255,0.035);
    backdrop-filter: blur(18px);
    border: 1px solid rgba(255,255,255,0.08);
    border-radius: 16px;
    padding: 1rem;
    box-shadow: 0 8px 32px rgba(0,0,0,0.45);
}
.kpi-card {
    background: rgba(255,255,255,0.04);
    border: 1px solid rgba(255,255,255,0.09);
    border-radius: 14px;
    padding: 14px 18px;
    backdrop-filter: blur(16px);
}
.kpi-label { font-size: 0.72rem; text-transform: uppercase; letter-spacing: 1.5px; color: #8a8aa5; font-weight: 600; }
.kpi-value { font-size: 1.65rem; font-weight: 800; color: #fff; margin-top: 2px; }
.kpi-sub { font-size: 0.75rem; color: #00d4ff; margin-top: 2px; }
.ticker-wrap {
    width: 100%;
    overflow: hidden;
    background: rgba(124,92,255,0.08);
    border: 1px solid rgba(124,92,255,0.25);
    border-radius: 12px;
    padding: 8px 0;
    margin-bottom: 12px;
}
.ticker {
    display: inline-block;
    white-space: nowrap;
    animation: ticker 35s linear infinite;
    font-family: 'JetBrains Mono', monospace;
    font-size: 0.85rem;
    color: #d8d8f0;
}
@keyframes ticker {
    0% { transform: translateX(0); }
    100% { transform: translateX(-50%); }
}
.pulse-dot {
    display: inline-block;
    width: 8px; height: 8px;
    background: #00ffaa;
    border-radius: 50%;
    margin-right: 6px;
    box-shadow: 0 0 10px #00ffaa;
    animation: pulse 1.5s infinite;
}
@keyframes pulse {
    0%,100% { opacity: 1; transform: scale(1); }
    50% { opacity: 0.4; transform: scale(1.3); }
}
.stTextInput > div > div > input {
    background: rgba(255,255,255,0.05) !important;
    border: 1px solid rgba(255,255,255,0.15) !important;
    border-radius: 12px !important;
    color: #fff !important;
    font-family: 'JetBrains Mono', monospace !important;
}
.stButton > button {
    background: linear-gradient(135deg, #7c5cff, #00d4ff) !important;
    color: #fff !important; border: none !important;
    border-radius: 12px !important; font-weight: 700 !important;
    box-shadow: 0 4px 18px rgba(124,92,255,0.45);
}
code, pre, .stCodeBlock {
    background: rgba(6,6,14,0.9) !important;
    border: 1px solid rgba(124,92,255,0.25) !important;
    border-radius: 10px !important;
    color: #9ef0ff !important;
    font-family: 'JetBrains Mono', monospace !important;
}
</style>
""", unsafe_allow_html=True)

st.markdown(f"""
<div style="display:flex; justify-content:space-between; align-items:center;
background:rgba(255,255,255,0.03); border:1px solid rgba(255,255,255,0.08);
border-radius:18px; padding:18px 26px; margin-bottom:14px; backdrop-filter:blur(20px);">
  <div>
    <div style="font-size:0.72rem; letter-spacing:2px; color:#00d4ff; font-weight:700;">
      ARIX GROUPS · AXIOMIQ · LIVE INTELLIGENCE CONSOLE
    </div>
    <div style="font-size:1.85rem; font-weight:800; margin-top:2px;
    background:linear-gradient(90deg,#7c5cff,#00d4ff,#00ffaa);
    -webkit-background-clip:text; -webkit-text-fill-color:transparent;">
      AXIOMIQ — Tamil Nadu Real-Time Sensing
    </div>
  </div>
  <div style="text-align:right; font-size:0.78rem; color:#9a9ab0;">
    <span class="pulse-dot"></span> <b style="color:#00ffaa;">LIVE FEED ACTIVE</b><br>
    Base: Thiruthuraipoondi · Tamil Nadu<br>
    DB: READ-ONLY (`mode=ro`) · Guardrails: 3-Layer
  </div>
</div>
""", unsafe_allow_html=True)

try:
    conn_t = sqlite3.connect(DB_PATH)
    df_ticker = pd.read_sql("""
        SELECT town, temperature_c, humidity_pct
        FROM live_data
        WHERE source='weather' AND temperature_c IS NOT NULL
        GROUP BY LOWER(town)
        ORDER BY fetched_at_utc DESC LIMIT 12
    """, conn_t)
    conn_t.close()
    if not df_ticker.empty:
        items = []
        for _, r in df_ticker.iterrows():
            t = r["temperature_c"]
            items.append(f"🌡️ {r['town']}: {t:.1f}°C · 💧 {r['humidity_pct'] or '--'}%")
        ticker_text = "  ·  ".join(items)
        st.markdown(f"""
        <div class="ticker-wrap">
          <div class="ticker">📡 LIVE: {ticker_text} &nbsp;&nbsp;&nbsp; 📡 LIVE: {ticker_text}</div>
        </div>
        """, unsafe_allow_html=True)
except Exception:
    pass

conn_k = sqlite3.connect(DB_PATH)
df_hot = pd.read_sql(
    "SELECT town, temperature_c FROM live_data WHERE source='weather' AND temperature_c IS NOT NULL ORDER BY temperature_c DESC LIMIT 1",
    conn_k,
)
df_aqi = pd.read_sql(
    "SELECT MAX(us_aqi) as max_aqi FROM live_data WHERE source='air_quality' AND us_aqi IS NOT NULL",
    conn_k,
)
conn_k.close()

hot_town = df_hot.iloc[0]["town"] if not df_hot.empty else "N/A"
hot_temp = df_hot.iloc[0]["temperature_c"] if not df_hot.empty else 0
max_aqi = int(df_aqi.iloc[0]["max_aqi"]) if not df_aqi.empty and pd.notna(df_aqi.iloc[0]["max_aqi"]) else 0

k1, k2, k3, k4 = st.columns(4)
with k1:
    st.markdown(f'<div class="kpi-card"><div class="kpi-label">Live Rows</div><div class="kpi-value">{TOTAL_ROWS:,}</div><div class="kpi-sub">38 Districts · 94+ Towns</div></div>', unsafe_allow_html=True)
with k2:
    st.markdown(f'<div class="kpi-card"><div class="kpi-label">Hottest Town</div><div class="kpi-value">{hot_temp:.1f}°C</div><div class="kpi-sub">{hot_town}</div></div>', unsafe_allow_html=True)
with k3:
    st.markdown(f'<div class="kpi-card"><div class="kpi-label">Peak AQI</div><div class="kpi-value">{max_aqi}</div><div class="kpi-sub">US AQI Scale</div></div>', unsafe_allow_html=True)
with k4:
    st.markdown('<div class="kpi-card"><div class="kpi-label">Security Mode</div><div class="kpi-value">LOCKED</div><div class="kpi-sub">SELECT-Only · sqlglot AST</div></div>', unsafe_allow_html=True)

with st.sidebar:
    st.markdown("### 🛰️ Live Refresh")
    cities_input = st.text_input("Batch fetch cities (comma separated):", "Chennai, Madurai, Coimbatore, Tiruchirappalli, Salem")
    if st.button("⚡ Fetch Live Batch"):
        city_list = [c.strip() for c in cities_input.split(",") if c.strip()]
        prog = st.progress(0.0)
        def cb(i, total, city):
            prog.progress(i / total)
        res = refresh_multi_cities(city_list, cb)
        st.success(f"Fetched {sum(1 for r in res if r)}/{len(city_list)} cities live!")
        st.rerun()

    st.divider()
    st.markdown("### 🛡️ Attack Simulator")
    if st.button("Run 3 Guardrail Attacks"):
        attacks = [
            ("DELETE Attack", "DELETE FROM live_data;"),
            ("DROP Attack", "DROP TABLE live_data;"),
            ("Invented Column", "SELECT rainfall_profit FROM live_data LIMIT 1;"),
        ]
        for name, sql in attacks:
            ok, msg = validate_sql(sanitize_sql(sql))
            if not ok:
                st.error(f"🛑 {name} → BLOCKED: {msg}")
            else:
                st.success(f"✅ {name} → Allowed")

    st.divider()
    st.markdown("### 🗺️ District Filter (Map)")
    try:
        conn_d = sqlite3.connect(DB_PATH)
        districts = [r[0] for r in conn_d.execute(
            "SELECT DISTINCT district FROM live_data WHERE district IS NOT NULL ORDER BY district"
        ).fetchall()]
        conn_d.close()
        selected_district = st.selectbox("Filter map by district:", ["All"] + districts)
    except Exception:
        selected_district = "All"

    st.divider()
    st.markdown("### 🗄️ Schema")
    st.code(SCHEMA if SCHEMA else "-- EMPTY --", language="sql")

col_map, col_insights = st.columns([2.2, 1])

with col_map:
    st.markdown("#### 🗺️ Live Tamil Nadu Temperature Radar")
    try:
        conn_m = sqlite3.connect(DB_PATH)
        df_map = pd.read_sql("""
            SELECT town, district, latitude, longitude, temperature_c
            FROM live_data
            WHERE source='weather' AND temperature_c IS NOT NULL
            GROUP BY LOWER(town)
        """, conn_m)
        conn_m.close()

        if selected_district != "All":
            df_map = df_map[df_map["district"].str.lower() == selected_district.lower()]

        if df_map.empty:
            st.info("No weather data for this selection.")
        else:
            fig = px.scatter_map(
                df_map,
                lat="latitude",
                lon="longitude",
                color="temperature_c",
                size_max=14,
                hover_name="town",
                hover_data=["district", "temperature_c"],
                color_continuous_scale="Inferno",
                zoom=5.5,
                center={"lat": 11.1271, "lon": 78.6569},
                map_style="carto-darkmatter",
                height=460,
            )
            fig.update_layout(
                margin={"r": 0, "t": 0, "l": 0, "b": 0},
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                font_color="#e0e0f0",
                coloraxis_colorbar=dict(title="°C", thickness=10),
            )
            st.plotly_chart(fig, use_container_width=True)
    except Exception as e:
        st.error(f"Map error: {e}")

with col_insights:
    st.markdown("#### 🧠 AI Intelligence Insights")
    conn_i = sqlite3.connect(DB_PATH)
    df_top = pd.read_sql("""
        SELECT town, district, temperature_c, humidity_pct, wind_speed_kmh, precipitation_mm
        FROM live_data
        WHERE source='weather' AND temperature_c IS NOT NULL
        GROUP BY LOWER(town)
        ORDER BY temperature_c DESC LIMIT 3
    """, conn_i)
    df_cool = pd.read_sql("""
        SELECT town, district, temperature_c
        FROM live_data
        WHERE source='weather' AND temperature_c IS NOT NULL
        GROUP BY LOWER(town)
        ORDER BY temperature_c ASC LIMIT 2
    """, conn_i)
    conn_i.close()

    avg_temp = df_top["temperature_c"].mean() if not df_top.empty else 0
    st.markdown(
        f'<div style="font-size:0.82rem;color:#00d4ff;margin-bottom:8px;">'
        f'📊 Top 3 avg: {avg_temp:.1f}°C · Total rows: {TOTAL_ROWS:,} · Live sync active'
        f'</div>',
        unsafe_allow_html=True,
    )

    for _, row in df_top.iterrows():
        st.markdown(f"""
        <div class="kpi-card" style="margin-bottom:10px;">
          <div style="font-weight:700; color:#ff6b6b;">🔥 {row['town']} ({row['district']})</div>
          <div style="font-size:1.4rem; font-weight:800;">{row['temperature_c']:.1f}°C</div>
          <div style="font-size:0.78rem; color:#9a9ab0;">
            Humidity {row['humidity_pct'] or '--'}% · Wind {row['wind_speed_kmh'] or '--'} km/h · Rain {row['precipitation_mm'] or 0}mm
          </div>
        </div>
        """, unsafe_allow_html=True)

    for _, row in df_cool.iterrows():
        st.markdown(f"""
        <div class="kpi-card" style="margin-bottom:10px; border-color:rgba(0,212,255,0.3);">
          <div style="font-weight:700; color:#00d4ff;">❄️ {row['town']} ({row['district']})</div>
          <div style="font-size:1.2rem; font-weight:800;">{row['temperature_c']:.1f}°C</div>
        </div>
        """, unsafe_allow_html=True)

st.markdown("---")
st.markdown("#### ⌨️ Natural-Language Command Bar")
q = st.text_input(
    "command_bar",
    placeholder="Ask anything: 'What is the latest temperature in Chennai?' or 'Show all temperatures from highest to lowest'",
    label_visibility="collapsed",
)

if st.button("🚀 Execute Intelligence Query") and q:
    town_match = re.search(r"\b(?:in|for|at|of)\s+([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)?)", q)
    if town_match:
        town_name = town_match.group(1)
        with st.spinner(f"Fetching live data for {town_name}..."):
            fetched = fetch_live_city(town_name)
            if fetched:
                st.toast(f"Live fetched {town_name}: {fetched.get('temperature_c')}°C", icon="📡")

    sql_prompt = f"""You are a SQLite expert. Write ONE SELECT query for the schema below.
Use only tables and columns that exist in the schema.
Use SQLite syntax.

Important rules:
- For temperature/humidity/wind/precipitation queries, ALWAYS filter: WHERE source = 'weather'.
- For AQI/PM2.5/PM10 queries, ALWAYS filter: WHERE source = 'air_quality'.
- Exclude NULLs for the metric you query (e.g., temperature_c IS NOT NULL).
- Deduplicate towns: use GROUP BY LOWER(town) so each town appears once.
- For latest single-town reading: filter LOWER(town) = LOWER('value'), ORDER BY fetched_at_utc DESC LIMIT 1.
- Use case-insensitive text matching everywhere: LOWER(column) = LOWER('value').
- No markdown, no explanations. Return ONLY SQL.

Schema:
{SCHEMA}

Question: {q}

SQL:"""

    with st.spinner("Generating SQL..."):
        raw_sql = call_llm(sql_prompt)
    sql = sanitize_sql(raw_sql)
    ok, msg = validate_sql(sql)

    c_sql, c_meta = st.columns([4, 1])
    with c_sql:
        with st.expander("🧾 Generated SQL", expanded=True):
            st.code(sql or "(empty)", language="sql")
    with c_meta:
        st.markdown("**Execution Info**")
        st.caption(f"Status: {'✅ Valid' if ok else '🛑 Blocked'}")
        st.caption(f"Length: {len(sql)} chars")

    if not ok:
        st.error(f"🛡️ Guardrail blocked: {msg}")
    else:
        try:
            t0 = time.time()
            with READONLY_ENGINE.connect() as conn:
                df = pd.read_sql(text(sql), conn)
            elapsed = time.time() - t0

            if df.empty:
                st.warning("Query ran, but returned no rows.")
            else:
                if len(df) > 500:
                    df = df.head(500)
                    st.caption("⚠️ Capped to 500 rows for safety.")

                st.success(f"✅ Executed in {elapsed*1000:.1f} ms · {len(df)} rows returned")

                csv_bytes = df.to_csv(index=False).encode("utf-8")
                st.download_button(
                    label="📥 Download CSV Report",
                    data=csv_bytes,
                    file_name=f"axiomiq_report_{time.strftime('%Y%m%d_%H%M%S')}.csv",
                    mime="text/csv",
                )

                c1, c2 = st.columns([3, 2])
                with c1:
                    st.dataframe(df, use_container_width=True, height=260)
                with c2:
                    num_cols = df.select_dtypes(include="number").columns.tolist()
                    if len(df.columns) >= 2 and num_cols:
                        x_col, y_col = df.columns[0], num_cols[0]
                        if x_col != y_col:
                            fig2 = px.bar(
                                df.head(15),
                                x=x_col,
                                y=y_col,
                                color_discrete_sequence=["#00d4ff"],
                            )
                            fig2.update_layout(
                                paper_bgcolor="rgba(0,0,0,0)",
                                plot_bgcolor="rgba(0,0,0,0)",
                                font_color="#e0e0f0",
                            )
                            st.plotly_chart(fig2, use_container_width=True)

                exp_prompt = f"""Explain this result in 2 sharp sentences for an operations leader.
No SQL. Question: {q}
Result:
{df.head(5).to_string(index=False)}
Explanation:"""
                with st.spinner("Generating insight..."):
                    explanation = call_llm(exp_prompt)
                st.info(f"💡 **AI Insight:** {explanation}")
        except Exception as e:
            err = str(e).lower()
            if "no such column" in err or "no such table" in err:
                st.error("🛡️ Guardrail: Model referenced a non-existent column/table.")
            else:
                st.error(f"Execution error: {e}")