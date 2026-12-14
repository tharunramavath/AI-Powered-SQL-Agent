"""Shared Streamlit rendering of an ``AgentResult`` dict, used by both UIs."""

from __future__ import annotations

from typing import Any

import streamlit as st


def render_result(res: dict[str, Any], *, show_stats: bool = True) -> None:
    """Render a full AgentResult dict (error, answer, SQL, plan, charts, table)."""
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

    if res.get("sql"):
        with st.expander("Generated SQL", expanded=True):
            st.code(res["sql"], language="sql")

    plan = res.get("plan")
    if plan:
        with st.expander("Agent plan"):
            st.write(f"**Intent:** {plan.get('intent') or '—'}")
            if plan.get("explanation"):
                st.write(plan["explanation"])
            left, right = st.columns(2)
            left.write(f"**Tables:** {', '.join(plan.get('tables') or []) or '—'}")
            left.write(f"**Metrics:** {', '.join(plan.get('metrics') or []) or '—'}")
            right.write(f"**Joins:** {', '.join(plan.get('joins') or []) or '—'}")
            right.write(f"**Filters:** {', '.join(map(str, plan.get('filters') or [])) or '—'}")

    rows: list[dict[str, Any]] = res.get("rows") or []
    charts = [c for c in res.get("charts") or [] if c.get("vega_lite")]
    if charts and len(rows) > 1:
        for column, chart in zip(st.columns(len(charts)), charts, strict=True):
            with column:
                st.vega_lite_chart(rows, spec=chart["vega_lite"], use_container_width=True)
    if rows:
        st.dataframe(rows, use_container_width=True, hide_index=True)

    if show_stats:
        stats = res.get("execution_stats") or {}
        parts = [f"{len(rows)} rows", f"query ran in {stats.get('execution_time_ms', 0.0):.1f} ms"]
        if res.get("retries"):
            parts.append(f"{res['retries']} retries")
        if res.get("cached"):
            parts.append("cached")
        st.caption(" · ".join(parts))
    if res.get("data_truncated"):
        st.warning("Results were truncated at the row limit.")
