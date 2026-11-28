"""Voice input (bonus): the chat box has a microphone button.

After a recording, the backend turns it into text and the text is put back into the chat box,
so the analyst can check or edit it before pressing Enter. Nothing is sent automatically.

Streamlit only lets code change the chat box before it is drawn, so a recording takes three redraws:
  1. The recording arrives (question_from): keep the audio aside and redraw.
  2. The chat box is drawn disabled, saying "Transcribing your recording..." (is_transcribing),
     then the audio is transcribed (finish_transcription), the text is kept aside, and the page is redrawn.
  3. Before the chat box is drawn, the text is put into it (prefill_chat_box), ready to edit and send.
"""

import streamlit as st

import backend_client

CHAT_BOX_KEY = "chat_box"
_AUDIO = "recording_to_transcribe"
_TEXT = "transcribed_text"


def prefill_chat_box() -> None:
    """Call right before st.chat_input: puts a fresh transcription into the chat box for editing."""
    if _TEXT in st.session_state:
        st.session_state[CHAT_BOX_KEY] = st.session_state.pop(_TEXT)


def is_transcribing() -> bool:
    """True while a recording is waiting to be transcribed (the chat box shows this and is disabled)."""
    return _AUDIO in st.session_state


def finish_transcription() -> None:
    """Call after st.chat_input: transcribes the waiting recording and redraws with the text in the chat box."""
    audio = st.session_state.pop(_AUDIO)
    try:
        text = backend_client.transcribe(audio)
    except backend_client.BackendError as error:
        st.toast(f"Voice input failed: {error}")
        text = ""
    if text:
        st.session_state[_TEXT] = text
        st.toast("Check or edit the text, then press Enter to send.")
    elif not st.session_state.get(_TEXT):
        st.toast("I didn't catch that. Please try again.")
    st.rerun()


def question_from(chat_value) -> str | None:
    """The typed question to send, or None. A recording is set aside for transcription instead of being sent."""
    if chat_value is None:
        return None
    if chat_value.audio is not None:
        st.session_state[_AUDIO] = chat_value.audio.getvalue()
        st.rerun()
    return chat_value.text.strip() or None
