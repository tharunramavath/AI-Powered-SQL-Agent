"""Simple Streamlit UI for the AI SQL Agent.

Talks to the FastAPI backend over its HTTP API, consuming the live
Server-Sent Events stream from ``POST /api/v1/query/stream`` so the user
sees the agent progress (schema -> plan -> SQL -> execute -> answer) as it
happens, then renders the final SQL, charts, data table, and summary.

Usage (backend must already be running on :8000):
    uv run streamlit run streamlit_app.py      # open http://localhost:8501
"""

from __future__ import annotations

import json
import os
import uuid
from typing import Any

import httpx
import streamlit as st

from demo.render import render_result

API_BASE = os.getenv("AI_SQL_AGENT_API", "http://localhost:8000/api/v1")
API_KEY = os.getenv("AI_SQL_AGENT_API_KEY", "")
MAX_TIMEOUT_SECONDS = 300

st.set_page_config(page_title="AI SQL Agent", page_icon=":material/database:", layout="wide")


# -- API helpers -----------------------------------------------------------

def _headers() -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    api_key = st.session_state.get("api_key") or API_KEY
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


@st.cache_data(ttl=30, show_spinner=False)
def fetch_datasources(base_url: str, api_key: str = "") -> list[dict[str, Any]]:
    """Return the registered datasource summaries from the backend."""
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    resp = httpx.get(f"{base_url}/datasources", headers=headers, timeout=10)
    resp.raise_for_status()
    return resp.json()


@st.cache_data(ttl=15, show_spinner=False)
def fetch_health(base_url: str) -> dict[str, Any] | None:
    """Return backend health info, or None when unreachable."""
    try:
        resp = httpx.get(f"{base_url}/health", timeout=5)
        resp.raise_for_status()
        return resp.json()
    except httpx.HTTPError:
        return None


def _stage_label(snapshot: dict[str, Any]) -> str:
    """Map the latest agent state snapshot to a human-readable stage label."""
    if snapshot.get("columns") or snapshot.get("result") is not None:
        return "Executing query & formatting answer..."
    if snapshot.get("sql"):
        return "Generating & validating SQL..."
    if snapshot.get("plan"):
        return "Understanding the question..."
    if snapshot.get("schema"):
        return "Loading database schema..."
    return "Working..."


def stream_query(
    question: str,
    datasource_id: str,
    thread_id: str,
    base_url: str,
    status: Any,
) -> dict[str, Any]:
    """Run one streaming query and return the final AgentResult dict.

    Args:
        question: The user's natural-language question.
        datasource_id: Datasource to query.
        thread_id: Conversation thread id (kept stable per browser session).
        base_url: Backend API base URL.
        status: An ``st.status`` container updated live with progress.

    Returns:
        The parsed ``AgentResult`` JSON dict.

    Raises:
        httpx.HTTPError: On transport-level failures.
        RuntimeError: When the backend reports an ``event: error``.
    """
    payload = {
        "query": question,
        "datasource_id": datasource_id,
        "thread_id": thread_id,
    }
    with httpx.stream(
        "POST",
        f"{base_url}/query/stream",
        json=payload,
        headers=_headers(),
        timeout=MAX_TIMEOUT_SECONDS,
    ) as resp:
        resp.raise_for_status()

        frame_lines: list[str] = []
        for line in resp.iter_lines():
            if line == "":
                event, data = _parse_frame(frame_lines)
                frame_lines = []
                if data is None:
                    continue
                if event == "result":
                    return json.loads(data)
                if event == "error":
                    detail = json.loads(data).get("detail", data)
                    raise RuntimeError(f"Backend error: {detail}")
                # A state snapshot (default event name).
                status.update(label=_stage_label(json.loads(data)))
            else:
                frame_lines.append(line)
        raise RuntimeError("Stream ended without a result event.")


def _parse_frame(lines: list[str]) -> tuple[str, str | None]:
    """Parse one SSE frame into (event_name, data_payload)."""
    event = "message"
    data_parts: list[str] = []
    for raw in lines:
        line = raw.rstrip("\r")
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data_parts.append(line[5:].strip())
    return event, "\n".join(data_parts) if data_parts else None


# -- rendering -------------------------------------------------------------

def render_exchange(question: str, result: dict[str, Any] | None, error: str | None = None) -> None:
    """Render one question/answer exchange in the chat history."""
    st.markdown(f"**You:** {question}")
    if error:
        st.error(error)
    elif result is not None:
        render_result(result)


def run_query(question: str, datasource_id: str) -> None:
    """Stream one query, append the exchange to history, and refresh."""
    thread_id = st.session_state["thread_id"]
    try:
        with st.status("Running agent...", expanded=False) as status:
            result = stream_query(question, datasource_id, thread_id, st.session_state["base_url"], status)
        st.session_state["history"].append({"question": question, "result": result, "error": None})
    except httpx.HTTPError as exc:
        st.session_state["history"].append(
            {"question": question, "result": None, "error": f"Backend unreachable: {exc}"}
        )
    except (RuntimeError, ValueError) as exc:
        st.session_state["history"].append({"question": question, "result": None, "error": str(exc)})
    st.rerun()


# -- sidebar ---------------------------------------------------------------

with st.sidebar:
    st.header("Settings")
    base_url = st.text_input("API base URL", value=API_BASE)
    api_key = st.text_input("API key (optional)", value=API_KEY, type="password")
    health = fetch_health(base_url)
    if health:
        st.success(f"Backend healthy · {health.get('service', 'unknown')}")
    else:
        st.error("Backend unreachable — start it with `uv run ai-sql-agent`.")

    st.divider()
    datasources = []
    try:
        datasources = fetch_datasources(base_url, api_key)
    except httpx.HTTPError:
        st.warning("Could not load datasources.")
    if datasources:
        datasource_map = {f"{d['display_name']} ({d['id']})": d["id"] for d in datasources}
        selected = st.selectbox(
            "Datasource",
            options=list(datasource_map.keys()),
            index=0,
        )
        datasource_id = datasource_map[selected]
    else:
        datasource_id = "default"

st.session_state.setdefault("base_url", base_url)
st.session_state.setdefault("api_key", api_key)
st.session_state.setdefault("thread_id", uuid.uuid4().hex)
st.session_state.setdefault("history", [])

# -- main ------------------------------------------------------------------

st.title("AI SQL Agent")
st.caption("Ask questions in natural language; get answers from your SQL database.")

if st.sidebar.button("New conversation"):
    st.session_state["thread_id"] = uuid.uuid4().hex
    st.session_state["history"] = []
    st.rerun()

for item in st.session_state["history"]:
    render_exchange(item["question"], item["result"], item.get("error"))

with st.form("ask", clear_on_submit=True):
    question = st.text_area(
        "Your question",
        placeholder='e.g. "What is the total revenue by category?"',
        max_chars=4000,
    )
    submitted = st.form_submit_button("Ask", type="primary")

if submitted and question.strip():
    run_query(question.strip(), datasource_id)
elif submitted:
    st.toast("Please enter a question.")
