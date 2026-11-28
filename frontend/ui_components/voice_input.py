"""Voice input (bonus): the chat box has a microphone button.

After a recording, the backend turns it into text and the text is put back into the chat box,
so the analyst can check or edit it before pressing Enter. Nothing is sent automatically.

How the text gets into the box: Streamlit lets code set the chat box text through session state,
but only before the box is drawn. So it takes two steps:
  1. A recording arrives: transcribe it, keep the text aside, and redraw the page.
  2. On the redraw, before the chat box is drawn, put the text into it (prefill_chat_box).
"""

import streamlit as st

import backend_client

CHAT_BOX_KEY = "chat_box"
_TRANSCRIBED = "transcribed_text"


def prefill_chat_box() -> None:
    """Call right before st.chat_input: puts a fresh transcription into the chat box for editing."""
    if _TRANSCRIBED in st.session_state:
        st.session_state[CHAT_BOX_KEY] = st.session_state.pop(_TRANSCRIBED)


def question_from(chat_value) -> str | None:
    """The typed question to send, or None. A recording is transcribed into the chat box instead of being sent."""
    if chat_value is None:
        return None
    if chat_value.audio is not None:
        with st.spinner("Transcribing..."):
            try:
                text = backend_client.transcribe(chat_value.audio.getvalue())
            except backend_client.BackendError as error:
                st.toast(f"Voice input failed: {error}")
                return None
        if not text:
            st.toast("I didn't catch that. Please try again.")
            return None
        st.session_state[_TRANSCRIBED] = text
        st.toast("Check or edit the text, then press Enter to send.")
        st.rerun()
    return chat_value.text.strip() or None
