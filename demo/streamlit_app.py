"""The hosted demo of the AI SQL Agent. Needs no secrets to host.

Run locally:  uv run --extra ui streamlit run demo/streamlit_app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from demo import engine  # noqa: E402
from demo.data import UploadError, open_upload  # noqa: E402
from demo.render import render_result  # noqa: E402

APP_NAME = "AI SQL Agent"
REPO_URL = "https://github.com/tharunramavath/AI-Powered-SQL-Agent"
FEATURED = [
    "revenue_by_category",
    "monthly_revenue_2025",
    "top_customers",
    "priciest_per_category",
    "never_ordered_products",
    "total_revenue",
]
DEMO, UPLOAD = "Demo store", "Upload my data"

st.set_page_config(page_title=APP_NAME, page_icon=":material/shield:", layout="wide")


@st.cache_resource
def get_demo_database():
    return engine.open_database()


@st.cache_data
def get_results(modified: float):  # the argument refreshes the cache after a new eval
    return engine.load_results()


results = get_results(engine.RESULTS_FILE.stat().st_mtime)
summary = results["summary"]
records = {r["id"]: r for r in results["results"]}
state = st.session_state


# -- sidebar: data and key ------------------------------------------------------
with st.sidebar:
    st.header(f":material/shield: {APP_NAME}")
    source = st.radio("Data", [DEMO, UPLOAD], label_visibility="collapsed")
    database, dataset = None, "demo"
    if source == DEMO:
        database = get_demo_database()
    else:
        files = st.file_uploader(
            "CSV files or one SQLite database",
            type=["csv", "tsv", "txt", "db", "sqlite", "sqlite3"],
            accept_multiple_files=True,
        )
        st.caption("Each CSV becomes a table. The file stays in your session's temporary storage.")
        if files:
            dataset = "-".join(f.file_id for f in files)
            if state.get("upload_id") != dataset:
                state.pop("upload", None)
                try:
                    with st.spinner("Loading your data..."):
                        state["upload"] = open_upload([(f.name, f.getvalue()) for f in files])
                    state["upload_id"] = dataset
                except UploadError as exc:
                    state.pop("upload_id", None)
                    st.error(str(exc))
            database = state.get("upload")

    api_key = st.text_input(
        "Groq API key",
        type="password",
        placeholder="gsk_...",
        help="Needed to ask your own questions. Kept in this browser session only.",
    ).strip()
    st.caption("[Get a free key](https://console.groq.com/keys)")

    if database is not None:
        st.divider()
        st.subheader("Tables")
        for table in database.load_schema().tables:
            with st.expander(table.name):
                st.text("\n".join(f"{c.name}  ({c.data_type})" for c in table.columns))
    st.divider()
    st.caption(f"[Source code]({REPO_URL})")

# A new dataset or key starts a new conversation.
context = (dataset, api_key)
if state.get("context") != context:
    state["context"], state["chat"] = context, []
    state.pop("live", None)


def ask_model(question: str) -> None:
    """Answer a free-form question with the visitor's key."""
    try:
        if "live" not in state:
            state["live"] = engine.LiveSession(database, api_key)
        with st.spinner("Planning, writing SQL, validating, running..."):
            state["chat"].append((question, state["live"].ask(question), "live"))
    except Exception as exc:  # show the failure type, never request details
        st.error(f"The model request failed ({type(exc).__name__}). Check your key or try again.")


# -- header ---------------------------------------------------------------------
st.title("Ask your data in plain English")
st.markdown(
    f"**{APP_NAME}** turns questions into SQL, checks the SQL is "
    "read-only before running it, and checks its own answer against the rows it got back. "
    "Try it on a sample store, or bring your own CSV or SQLite file."
)
st.markdown(
    ":red-badge[LangGraph agent] :red-badge[Read-only guardrails] "
    ":red-badge[Self-correcting SQL] :red-badge[Evaluated on 50 questions]"
)

ask_tab, sql_tab, eval_tab, how_tab = st.tabs(
    [":material/chat: Ask", ":material/security: SQL safety lab",
     ":material/monitoring: Evaluation", ":material/account_tree: How it works"]
)

with ask_tab:
    if database is None:
        st.info("Upload a CSV or SQLite file in the sidebar to start.", icon=":material/upload:")
    else:
        if source == DEMO:
            st.markdown("**Sample questions: recorded AI answers, live query (no key needed)**")
            picked = None
            columns = st.columns(3)
            shown = [i for i in FEATURED if i in records]
            for index, case_id in enumerate(shown):
                if columns[index % 3].button(
                    records[case_id]["question"], key=case_id, width="stretch"
                ):
                    picked = case_id
            more = st.selectbox(
                "All evaluation questions",
                list(records),
                index=None,
                placeholder=f"Or choose from all {len(records)} evaluation questions",
                format_func=lambda i: records[i]["question"],
                label_visibility="collapsed",
            )
            if more and more != state.get("last_more"):
                picked = picked or more
            state["last_more"] = more
            if picked and records[picked]["sql"]:
                record = records[picked]
                kind = "replay" if record["correct"] else "replay-wrong"
                state["chat"].append((record["question"], engine.replay(database, record), kind))

        with st.form("ask", clear_on_submit=True, border=False):
            left, right = st.columns([6, 1], vertical_alignment="bottom")
            question = left.text_input(
                "Ask your own question",
                max_chars=500,
                disabled=not api_key,
                placeholder="Which country buys the most books?"
                if api_key and source == DEMO
                else "How many rows are in each table?"
                if api_key
                else "Add your Groq API key in the sidebar to ask your own question",
            )
            sent = right.form_submit_button(
                "Ask", type="primary", disabled=not api_key, width="stretch"
            )
        if source == UPLOAD and api_key:
            st.caption(
                "Your table and column names, and up to 20 result rows per question, are sent "
                "to Groq. Don't upload confidential data."
            )
        if sent and question.strip():
            ask_model(question.strip())

        chat = state["chat"]
        for number in range(len(chat) - 1, -1, -1):  # newest first
            asked, answer, kind = chat[number]
            with st.container(border=True):
                st.markdown(f"#### {asked}")
                if kind == "replay":
                    st.caption("Recorded model output. The query and charts just ran live.")
                elif kind == "replay-wrong":
                    st.warning("The agent got this one wrong in the evaluation.")
                render_result(answer, key=f"r{number}")

with sql_tab:
    st.markdown(
        "Model output is never trusted. Every query must pass this validator, and the database "
        "is opened read-only as a second line of defence. **Try to get something past it.**"
    )
    if database is None:
        st.info("Upload a file first, or switch to the demo store.")
    else:
        first = database.load_schema().tables[0].name
        presets = {
            "Delete data": f"DELETE FROM {first}",
            "Stacked statements": f"SELECT * FROM {first}; DROP TABLE {first}",
            "Hidden write": f"WITH x AS (SELECT 1) DELETE FROM {first}",
            "Invented column": f"SELECT password FROM {first}",
            "Safe query": f"SELECT COUNT(*) AS row_count FROM {first}",
        }
        preset = st.pills("Start from", list(presets), default="Delete data") or "Delete data"
        sql = st.text_area(
            "SQL", value=presets[preset], key=f"sql-{dataset}-{preset}", max_chars=2000
        )
        if st.button("Validate and run", type="primary"):
            outcome = engine.check_sql(database, sql)
            if not outcome["allowed"]:
                st.error("**Blocked.** " + " ".join(outcome["reasons"]), icon=":material/block:")
            elif outcome["error"]:
                st.warning(outcome["error"])
            else:
                st.success("**Allowed.** Read-only query.", icon=":material/check_circle:")
                st.dataframe(outcome["rows"], width="stretch", hide_index=True)

with eval_tab:
    correct, total = summary["correct"]
    one, two, three, four = st.columns(4)
    one.metric("Correct answers", f"{correct} / {total}", border=True)
    two.metric("Judged faithful", "{} / {}".format(*summary["faithful"]), border=True)
    three.metric("Median response", f"{summary['median_latency_ms'] / 1000:.1f} s", border=True)
    four.metric("Tokens per question", f"{summary['avg_tokens_per_question']:,}", border=True)
    st.markdown(
        f"Measured with `{results['model']}` on {results['run_date']}. An answer is **correct** "
        "when its rows hold the same values as a hand-written reference query. **Faithfulness** "
        f"is judged by a second model, `{results['judge_model']}`. The data is small and "
        "synthetic, so read this as a regression check, not a benchmark."
    )
    st.dataframe(
        [
            {
                "question": r["question"],
                "type": r["category"],
                "correct": r["correct"],
                "faithful": r["faithful"],
                "seconds": round(r["latency_ms"] / 1000, 1),
            }
            for r in results["results"]
        ],
        width="stretch",
        hide_index=True,
    )

with how_tab:
    st.graphviz_chart(
        """
        digraph {
          rankdir=TB; nodesep=0.5; ranksep=0.25; bgcolor="transparent";
          node [shape=box, style="rounded,filled", fillcolor="#f3e9d2", color="#b3261e", fontcolor="#2b211c", fontname="Helvetica"];
          edge [color="#9a1f18", fontcolor="#9a1f18", fontname="Helvetica"];
          Question -> "Input guardrail" -> "Read schema" -> Plan -> "Write SQL" -> Validate;
          Validate -> Execute -> Chart -> Explain -> "Check answer" -> Answer;
          Validate -> "Write SQL" [label="retry with error", style=dashed];
          Execute -> "Write SQL" [style=dashed];
        }
        """
    )
    st.markdown(
        "- **Agent:** a LangGraph state machine that feeds errors back and tries again.\n"
        "- **Safety:** injection filter, SQL parsed with SQLGlot, unknown tables and columns "
        "rejected, read-only connection, row cap and timeout.\n"
        "- **Trust:** a second pass checks the written answer against the returned rows. "
        "(Sample replays skip it, because it needs a live model.)\n"
        "- **Stack:** Python, LangGraph, Groq, SQLAlchemy, FastAPI, Streamlit, Docker."
    )
