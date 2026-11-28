"""Right-to-left support: show Hebrew, Arabic, Persian and other RTL text from right to left.

The interface itself stays in English. Only the text people write and read is affected:
  - Chat messages: we count the letters. If enough of them belong to an RTL script, the message
    is shown right to left. Python's unicodedata knows the direction of every letter, so this
    works for every RTL language, not only Hebrew.
  - The input box: it gets dir="auto", the standard browser setting that picks the direction
    from the first letter typed, so typing Hebrew starts on the right.
"""

import unicodedata

import streamlit as st
import streamlit.components.v1 as components

RTL_SHARE_THRESHOLD = 0.3   # a message is RTL if at least 30% of its letters are RTL
                            # (RTL answers often contain English airport codes and terms)


def direction(text: str) -> str:
    """'rtl' or 'ltr' for a piece of text."""
    rtl = ltr = 0
    for char in text:
        kind = unicodedata.bidirectional(char)
        if kind in ("R", "AL"):   # R = Hebrew and similar, AL = Arabic letters
            rtl += 1
        elif kind == "L":
            ltr += 1
    letters = rtl + ltr
    return "rtl" if letters and rtl / letters >= RTL_SHARE_THRESHOLD else "ltr"


def show_markdown(text: str, message_id: str) -> None:
    """Show Markdown text in the right direction.

    The text goes in a container whose key starts with "rtl-" or "ltr-". Streamlit turns the key
    into a CSS class, and the style in apply_styles() sets the direction for that class.
    """
    with st.container(key=f"{direction(text)}-{message_id}"):
        st.markdown(text)


def apply_styles() -> None:
    """Call once per page: direction styles for messages, and dir="auto" for the input box."""
    st.markdown("""<style>
        [class*="st-key-rtl-"] { direction: rtl; text-align: right; }
        [class*="st-key-rtl-"] :is(p, li, td, th, h1, h2, h3, h4) { text-align: right; }
        </style>""", unsafe_allow_html=True)
    # Streamlit does not let us set attributes on its input box, so a tiny script sets dir="auto"
    # on it (and again whenever Streamlit redraws the page).
    components.html("""<script>
        const doc = window.parent.document;
        const setAuto = () => doc.querySelectorAll('[data-testid="stChatInput"] textarea')
                                 .forEach(box => box.setAttribute("dir", "auto"));
        setAuto();
        new MutationObserver(setAuto).observe(doc.body, {childList: true, subtree: true});
        </script>""", height=0)
