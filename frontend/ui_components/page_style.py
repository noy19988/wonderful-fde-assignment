"""Small layout fixes for the Streamlit page."""

import streamlit as st


def apply() -> None:
    """Remove the empty space Streamlit keeps at the top of the sidebar for a logo we don't use."""
    st.markdown("""<style>
        [data-testid="stLogoSpacer"] { display: none; }
        [data-testid="stSidebarHeader"] { height: 2.5rem; padding-top: 0.5rem; padding-bottom: 0; }
        [data-testid="stSidebarUserContent"] { padding-top: 0; }
        [data-testid="stSidebarUserContent"] h2 { padding-top: 0; }
        </style>""", unsafe_allow_html=True)
