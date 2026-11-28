"""Voice input (bonus): the chat box has a microphone button; a recording is turned into text by the backend."""

import streamlit as st

import backend_client


def question_from(chat_value) -> str | None:
    """The question from the chat box: the typed text, or the transcribed recording."""
    if chat_value is None:
        return None
    if chat_value.audio is not None:
        with st.spinner("Listening..."):
            try:
                text = backend_client.transcribe(chat_value.audio.getvalue())
            except backend_client.BackendError as error:
                st.toast(f"Voice input failed: {error}")
                return None
        if not text:
            st.toast("I didn't catch that. Please try again.")
            return None
        return text
    return chat_value.text.strip() or None
