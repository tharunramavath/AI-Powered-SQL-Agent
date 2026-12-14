"""Shared Streamlit rendering of an ``AgentResult`` dict, used by both UIs."""

from __future__ import annotations

import csv
import io
import re
from typing import Any

import streamlit as st


def _field(name: str) -> str:
    """Escape a column name; Vega reads ``.`` and ``[]`` as nested access."""
    return re.sub(r"([.\[\]])", r"\\\1", name)


def _chart_spec(spec: dict[str, Any]) -> dict[str, Any]:
    encoding = {
        channel: {**value, "field": _field(value["field"]), "title": value["field"]}
        for channel, value in spec.get("encoding", {}).items()
    }
    return {**spec, "encoding": encoding}


def _to_csv(rows: list[dict[str, Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0]))
    writer.writeheader()
    for row in rows:
        # Stop spreadsheet apps from running a cell that looks like a formula.
        writer.writerow(
            {
                k: f"'{v}" if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) else v
                for k, v in row.items()
            }
        )
    return buffer.getvalue()


def render_result(res: dict[str, Any], *, key: str = "result") -> None:
    """Render an AgentResult: answer first, then the data, then how it was made."""
    if res.get("error"):
        st.error(res["error"])
        if res.get("sql"):
            st.code(res["sql"], language="sql")
        return

    if res.get("needs_approval"):
        st.warning("This query needs approval: POST /api/v1/query/approve with its thread_id.")

    if res.get("summary"):
        # Escape "$" so two prices in one answer aren't read as LaTeX.
        st.markdown(res["summary"].replace("$", "\\$"))

    rows: list[dict[str, Any]] = res.get("rows") or []
    charts = [c for c in res.get("charts") or [] if c.get("vega_lite")]
    if len(rows) == 1 and len(rows[0]) == 1:
        label, value = next(iter(rows[0].items()))
        if isinstance(value, (int, float)):
            value = f"{value:,.2f}" if isinstance(value, float) else f"{value:,}"
        st.metric(label.replace("_", " ").capitalize(), str(value))
    elif charts and len(rows) > 1:
        for column, chart in zip(st.columns(len(charts)), charts, strict=True):
            with column:
                st.vega_lite_chart(rows, spec=_chart_spec(chart["vega_lite"]), width="stretch")

    stats = res.get("execution_stats") or {}
    steps = ["Guardrail passed", "SQL validated as read-only"]
    if res.get("retries"):
        steps.append(f"self-corrected {res['retries']}x")
    steps.append(f"{len(rows)} rows in {stats.get('execution_time_ms', 0.0):.1f} ms")
    st.caption(" → ".join(steps))

    data_tab, sql_tab, plan_tab = st.tabs(["Data", "SQL", "Agent plan"])
    with data_tab:
        if rows:
            st.dataframe(rows, width="stretch", hide_index=True)
            st.download_button(
                "Download CSV", _to_csv(rows), "result.csv", "text/csv", key=f"{key}-csv"
            )
        else:
            st.write("The query returned no rows.")
    with sql_tab:
        st.code(res.get("sql") or "", language="sql", wrap_lines=True)
    with plan_tab:
        plan = res.get("plan") or {}
        st.write(f"**Intent:** {plan.get('intent') or '—'}")
        if plan.get("explanation"):
            st.write(plan["explanation"])
        for label in ("tables", "metrics", "joins", "filters"):
            st.write(f"**{label.title()}:** {', '.join(map(str, plan.get(label) or [])) or '—'}")

    if res.get("data_truncated"):
        st.warning("Results were truncated at the row limit.")
