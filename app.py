import os
import re
import sqlite3
import pandas as pd
import plotly.express as px
import streamlit as st
import sqlglot
from sqlalchemy import create_engine, text
from langchain_groq import ChatGroq
from dotenv import load_dotenv

load_dotenv()

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
DB_PATH = "ev_charging.db"
MODEL_NAME = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

llm = ChatGroq(temperature=0, model_name=MODEL_NAME, api_key=GROQ_API_KEY)

# Second layer of defense: read-only SQLite URI mode
READONLY_ENGINE = create_engine(f"sqlite:///file:{DB_PATH}?mode=ro&uri=true")


def build_schema(db_path: str) -> str:
    conn = sqlite3.connect(db_path)
    rows = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    conn.close()
    return "\n\n".join(ddl for _, ddl in rows if ddl)


SCHEMA = build_schema(DB_PATH)

FORBIDDEN = [
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "TRUNCATE",
    "CREATE", "REPLACE", "ATTACH", "DETACH", "VACUUM", "PRAGMA"
]


def sanitize_sql(raw: str) -> str:
    """Strip markdown fences and conversational wrapper around SQL."""
    m = re.search(r"```(?:sql)?\s*(.*?)```", raw, re.DOTALL | re.IGNORECASE)
    sql = m.group(1).strip() if m else raw.strip()
    sql = re.sub(r"^\s*(SQL|Query)\s*:\s*", "", sql, flags=re.IGNORECASE)
    return sql.rstrip(";").strip()


def validate_sql(sql: str):
    """Layer 1: keyword filter + syntax/AST check."""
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


st.set_page_config(page_title="AI Data Analyst", layout="wide")

with st.sidebar:
    st.subheader("Database Schema")
    st.code(SCHEMA if SCHEMA else "-- EMPTY DB --", language="sql")
    st.caption(f"Model: {MODEL_NAME}")

st.title("Real-Time AI Data Analyst")
st.caption("Ask a plain-English question. The app generates SQL, validates it, runs it read-only, and charts the result.")

q = st.text_input(
    "Ask a question:",
    placeholder="e.g., Which city had the highest total revenue?",
)

if st.button("Run Analysis") and q:
    sql_prompt = f"""You are a SQLite expert. Write ONE SELECT query for the schema below.
Use only tables and columns that exist in the schema.
Use SQLite syntax.
Do not include markdown, explanations, or comments. Return only the SQL query.

Schema:
{SCHEMA}

Question: {q}

SQL:"""

    with st.spinner("Generating SQL..."):
        raw_sql = call_llm(sql_prompt)

    sql = sanitize_sql(raw_sql)
    st.subheader("Generated SQL")
    st.code(sql or "(empty)", language="sql")

    ok, msg = validate_sql(sql)
    if not ok:
        st.error(f"Guardrail blocked the query: {msg}")
    else:
        try:
            with READONLY_ENGINE.connect() as conn:
                df = pd.read_sql(text(sql), conn)

            if df.empty:
                st.warning("Query ran, but returned no rows.")
            else:
                st.success(f"Query validated and executed. {len(df)} rows returned.")
                st.subheader("Result")
                st.dataframe(df)

                num_cols = df.select_dtypes(include="number").columns.tolist()
                if len(df.columns) >= 2 and num_cols:
                    x_col = df.columns[0]
                    y_col = num_cols[0]
                    if x_col != y_col:
                        fig = px.bar(df.head(20), x=x_col, y=y_col, title="Result Chart")
                        st.plotly_chart(fig, use_container_width=True)

                exp_prompt = f"""Explain this query result in 2 simple sentences for a non-technical business user.
Do not include SQL.
Question: {q}
Result preview:
{df.head(5).to_string(index=False)}
Explanation:"""

                with st.spinner("Writing explanation..."):
                    explanation = call_llm(exp_prompt)

                st.subheader("Explanation")
                st.info(explanation)
        except Exception as e:
            st.error(f"Execution error: {e}")