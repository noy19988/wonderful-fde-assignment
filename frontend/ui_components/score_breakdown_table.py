"""Shows how the scores were built, when the agent ranked or looked up airports."""

import pandas as pd
import streamlit as st

COMPONENT_LABELS = {"growth_pct": "Growth %", "passengers_added": "Passengers added",
                    "gate_load": "Passengers per gate", "load_factor": "Full planes"}


def show(tool_calls: list[dict]) -> None:
    rows = {}
    for call in tool_calls:
        result = call.get("result") or {}
        for airport in result.get("ranking", []) + result.get("airports", []):
            if "opportunity_score" in airport:   # find_airports results have no scores
                rows[airport["airport"]] = airport
    if not rows:
        return
    with st.expander(f"Score breakdown ({len(rows)} airports)"):
        table = pd.DataFrame([{
            "Airport": code,
            "Size": a["size"],
            "Opportunity": a["opportunity_score"],
            "Terminal": a["terminal_score"],
            "Runway penalty": f"-{a['airside_penalty_pct']}%" if a["airside_penalty_pct"] else "none",
            **{label: a["component_scores"][key] for key, label in COMPONENT_LABELS.items()},
            # conversations saved before the rename still use "confidence_pct"
            "Data completeness": f"{a.get('data_completeness_pct', a.get('confidence_pct'))}%",
        } for code, a in rows.items()]).sort_values("Opportunity", ascending=False)
        st.dataframe(table, hide_index=True, use_container_width=True)
        st.caption("Each component is 0-100: the share of covered airports this airport beats. "
                   "Opportunity = terminal score, reduced when runways are clearly congested.")
