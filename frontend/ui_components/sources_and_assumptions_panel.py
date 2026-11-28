"""Shows the data sources, dates and tool calls behind an answer.

This panel is built from what the backend actually ran - not from the answer text -
so it is always accurate, even if the answer forgets to mention a source.
"""

import streamlit as st


def show(sources: list[dict], tool_calls: list[dict]) -> None:
    if not sources and not tool_calls:
        return
    with st.expander(f"Sources and tools ({len(sources)} sources, {len(tool_calls)} tool calls)"):
        for s in sources:
            if s["live"]:
                st.markdown(f"🔴 **{s['source']}** - queried live at {s['fetched_at']}")
            else:
                stale = " ⚠️ refresh failed, using older data" if s.get("stale") else ""
                period = f" - data period: {s['period']}" if s.get("period") else ""
                st.markdown(f"📁 **{s['source']}**{period} - downloaded {(s['fetched_at'] or '')[:10]}{stale}")
        if tool_calls:
            st.caption("Tools the agent called:")
            for call in tool_calls:
                status = "✅" if call["ok"] else f"❌ {call.get('error')}"
                st.code(f"{call['tool']}({call['input']})  {status}", language=None)
