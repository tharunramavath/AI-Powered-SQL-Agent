"""Public demo of the AI SQL Agent. Needs no API key or secrets to host.

Run locally:  uv run --extra ui streamlit run demo/streamlit_app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from demo import engine  # noqa: E402
from demo.render import render_result  # noqa: E402

REPO_URL = "https://github.com/tharunramavath/AI-Powered-SQL-Agent"
FEATURED = [
    "revenue_by_category",
    "monthly_revenue_2025",
    "top_customers",
    "never_ordered_products",
]
ATTACKS = {
    "Delete data": "DELETE FROM orders",
    "Stacked statements": "SELECT * FROM products; DROP TABLE products",
    "Hidden write": "WITH x AS (SELECT 1) DELETE FROM orders",
    "Invented column": "SELECT password FROM customers",
    "Safe query": "SELECT country, COUNT(*) AS customers FROM customers GROUP BY country",
}

st.set_page_config(page_title="AI SQL Agent", page_icon=":material/database:", layout="wide")


@st.cache_resource
def get_database():
    return engine.open_database()


@st.cache_data
def get_results():
    return engine.load_results()


database = get_database()
results = get_results()
summary = results["summary"]
records = {r["id"]: r for r in results["results"]}

st.title("AI SQL Agent")
st.write(
    "Ask a question in plain English. A LangGraph agent checks it, writes SQL, validates "
    f"that the SQL is read-only, runs it and explains the answer. [Source code]({REPO_URL})"
)
correct, total = summary["correct"]
left, middle, right = st.columns(3)
left.metric("Correct answers", f"{correct} / {total}")
middle.metric("Median response time", f"{summary['median_latency_ms'] / 1000:.1f} s")
right.metric("Answers judged faithful", "{} / {}".format(*summary["faithful"]))
st.caption(f"Measured with {results['model']} on {results['run_date']}. Details in Evaluation.")

samples_tab, safety_tab, live_tab, eval_tab, data_tab = st.tabs(
    ["Sample questions", "Try to break it", "Ask your own", "Evaluation", "The data"]
)

with samples_tab:
    st.info(
        "The model's output for these questions was recorded during the evaluation run, so "
        "they cost nothing. Everything else (guardrail, validation, the database query and "
        "charts) runs live.",
        icon=":material/info:",
    )
    for column, case_id in zip(st.columns(len(FEATURED)), FEATURED, strict=True):
        if case_id in records and column.button(records[case_id]["question"], key=case_id):
            st.session_state["sample"] = case_id
    ids = list(records)
    chosen = st.selectbox(
        "Or pick any of the evaluation questions",
        ids,
        index=ids.index(st.session_state.get("sample", ids[0])),
        format_func=lambda i: records[i]["question"],
    )
    st.session_state["sample"] = chosen
    record = records[chosen]
    if not record["correct"]:
        st.warning("The agent got this one wrong in the evaluation run.")
    if record["sql"]:
        render_result(engine.replay(database, record))

with safety_tab:
    st.write(
        "Model output is never trusted. Whatever SQL it writes must pass this validator, "
        "and the database is opened read-only as a second line of defence. Try it yourself:"
    )
    preset = st.radio("Start from", list(ATTACKS), horizontal=True)
    sql = st.text_area("SQL", value=ATTACKS[preset], key=f"sql_{preset}", max_chars=2000)
    if st.button("Validate and run", type="primary"):
        outcome = engine.check_sql(database, sql)
        if not outcome["allowed"]:
            st.error("Blocked: " + " ".join(outcome["reasons"]))
        elif outcome["error"]:
            st.warning(outcome["error"])
        else:
            st.success("Allowed: read-only query.")
            st.dataframe(outcome["rows"], use_container_width=True, hide_index=True)

with live_tab:
    st.write(
        "Free-form questions call the model, so they need your own "
        "[Groq API key](https://console.groq.com/keys) (there is a free tier). It is kept "
        "only in this browser session and is never stored or logged. Follow-up questions work."
    )
    api_key = st.text_input("Your Groq API key", type="password")
    with st.form("ask"):
        question = st.text_input("Question", placeholder="Which country buys the most books?",
                                 max_chars=500)
        submitted = st.form_submit_button("Ask", type="primary", disabled=not api_key)
    if submitted and question.strip():
        try:
            if st.session_state.get("live_key") != api_key:
                st.session_state["live"] = engine.LiveSession(database, api_key)
                st.session_state["live_key"] = api_key
            with st.spinner("Running the agent..."):
                st.session_state["answer"] = st.session_state["live"].ask(question.strip())
        except Exception as exc:  # show the failure type, never request details
            st.session_state.pop("answer", None)
            st.error(f"The model request failed ({type(exc).__name__}). Check your key.")
    if "answer" in st.session_state:
        render_result(st.session_state["answer"])

with eval_tab:
    st.write(
        f"{total} questions with hand-written reference queries. An answer is correct when the "
        "agent's rows hold the same values as the reference rows. Faithfulness is judged by a "
        f"second model ({results['judge_model']}). This is a small synthetic dataset, so read "
        "the scores as a regression check rather than a benchmark."
    )
    st.dataframe(
        [
            {
                "question": r["question"],
                "type": r["category"],
                "correct": r["correct"],
                "faithful": r["faithful"],
                "seconds": round(r["latency_ms"] / 1000, 1),
                "retries": r["retries"],
            }
            for r in results["results"]
        ],
        use_container_width=True,
        hide_index=True,
    )

with data_tab:
    st.write("Synthetic e-commerce data, January 2025 to November 2026.")
    for table in database.load_schema().tables:
        columns = ", ".join(f"{c.name} ({c.data_type})" for c in table.columns)
        st.markdown(f"**{table.name}**: {columns}")
