# Real-Time AI Data Analyst

Turn plain-English questions into SQLite SELECT queries, charts, and explanations.

## Stack
Python, Streamlit, LangChain, Groq, SQLAlchemy, Pandas, Plotly, sqlglot, SQLite.

## How it works
1. Schema is loaded from SQLite.
2. LLM writes SQL.
3. Guardrails validate SELECT-only and reject dangerous keywords.
4. Query runs on a read-only DB connection.
5. Chart and explanation are displayed.

## Why read-only DB layer
Keyword filters alone can fail; read-only connection ensures data cannot be modified.

## Run
pip install streamlit langchain langchain-groq sqlalchemy pandas plotly sqlglot python-dotenv
python setup_db.py
python -m streamlit run app.py