"""Displays one chat message, with its sources and score breakdown under assistant answers."""

import streamlit as st

from ui_components import score_breakdown_table, sources_and_assumptions_panel, text_direction


def show(message: dict) -> None:
    with st.chat_message(message["role"]):
        text_direction.show_markdown(message["content"], message.get("id", str(id(message))))   # right to left for Hebrew, Arabic, etc.
        if message["role"] == "assistant":
            score_breakdown_table.show(message.get("tool_calls", []))
            sources_and_assumptions_panel.show(message.get("sources", []), message.get("tool_calls", []))
