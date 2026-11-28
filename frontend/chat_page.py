"""The chat screen. Start it from the frontend folder:  .venv/bin/streamlit run chat_page.py

How a question is handled (two steps, so the screen never shows old content while waiting):
  1. The user sends a question: we add it to the screen's message list and redraw at once.
  2. On that redraw, the last message is a question with no answer yet, so we ask the backend
     (showing "Analyzing..."), add the answer and redraw again.
"""

import uuid

import streamlit as st

import backend_client
from ui_components import conversation_list, message_bubble, page_style, text_direction, voice_input

EXAMPLE_QUESTIONS = [
    "Which airports in New England are strong candidates for terminal expansion?",
    "Compare LA and Santa Ana airport congestion levels.",
    "What is the percentage of long haul flights out of Anchorage airport?",
    "What is the unmet flight demand in SFO airport and why?",
]

st.set_page_config(page_title="Airport Investment Agent", page_icon="✈️")
text_direction.apply_styles()
page_style.apply()


def start_new_conversation() -> None:
    st.session_state.conversation_id = str(uuid.uuid4())
    st.session_state.messages = []


def open_conversation(conversation_id: str) -> None:
    st.session_state.conversation_id = conversation_id
    st.session_state.messages = backend_client.get_conversation(conversation_id)["messages"]


def ask(question: str) -> None:
    st.session_state.messages.append({"id": str(uuid.uuid4()), "role": "user", "content": question})


if "conversation_id" not in st.session_state:
    start_new_conversation()

# --- Sidebar: new conversation, previous conversations, data freshness ---
with st.sidebar:
    st.header("✈️ Airport Investment Agent")
    st.caption("Ranks US airports for terminal expansion, using public FAA, BTS and OpenStreetMap data "
               "and a deterministic scoring method.")
    st.button("New conversation", on_click=start_new_conversation, use_container_width=True)
    health = backend_client.get_health()
    if health is None:
        st.error("Backend is not running.")
    else:
        conversation_list.show(st.session_state.conversation_id, on_open=open_conversation,
                               on_deleted_current=start_new_conversation)
        st.subheader("Data")
        for name, info in health["snapshot"].items():
            stale = " ⚠️" if info.get("stale") else ""
            st.caption(f"**{name}**: {info.get('period') or 'current'} (downloaded {info['fetched_at'][:10]}){stale}")

# --- The conversation ---
st.title("Airport Investment Agent")
for message in st.session_state.messages:
    message_bubble.show(message)

# Example questions only before the conversation starts.
# They sit in one container, so the first message replaces them in one piece (no grey leftovers while waiting).
if not st.session_state.messages:
    with st.container():
        st.caption("Try one of these:")
        for question in EXAMPLE_QUESTIONS:
            st.button(question, on_click=ask, args=(question,), use_container_width=True)

# Step 2: the last message is an unanswered question, so get the answer
messages = st.session_state.messages
if messages and messages[-1]["role"] == "user":
    with st.chat_message("assistant"), st.spinner("Analyzing..."):
        try:
            reply = backend_client.send_message(st.session_state.conversation_id, messages[-1]["content"])
            answer = {"id": str(uuid.uuid4()), "role": "assistant", "content": reply["answer"],
                      "tool_calls": reply["tool_calls"], "sources": reply["sources"]}
        except backend_client.BackendError as error:
            answer = {"id": str(uuid.uuid4()), "role": "assistant", "content": f"⚠️ {error}"}
    messages.append(answer)
    st.rerun()

# Step 1: a new question, typed or recorded (the microphone button is inside the chat box).
# A recording is turned into text and put back into the box for editing; only a typed submit is sent.
# While a recording is being transcribed, the chat box itself says so and is disabled.
voice_input.prefill_chat_box()
transcribing = voice_input.is_transcribing()
chat_value = st.chat_input("Transcribing your recording..." if transcribing
                           else "Ask about US airports, or record your question...",
                           accept_audio=True, key=voice_input.CHAT_BOX_KEY, disabled=transcribing)
if transcribing:
    voice_input.finish_transcription()
elif question := voice_input.question_from(chat_value):
    ask(question)
    st.rerun()
