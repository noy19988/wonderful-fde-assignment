"""The only file that talks to the backend: sends a message, gets the answer."""

import os

import httpx

BACKEND_URL = os.environ.get("BACKEND_URL", "http://127.0.0.1:8010")
TIMEOUT_SECONDS = 180   # the agent may call several tools before it answers


class BackendError(Exception):
    pass


def send_message(conversation_id: str, message: str) -> dict:
    """Returns {"answer", "tool_calls", "sources"} - see ChatResponse in backend/routes.py."""
    try:
        response = httpx.post(f"{BACKEND_URL}/chat", timeout=TIMEOUT_SECONDS,
                              json={"conversation_id": conversation_id, "message": message})
    except httpx.HTTPError:
        raise BackendError(f"Could not reach the backend at {BACKEND_URL}. Is it running?")
    if response.status_code != 200:
        raise BackendError(response.json().get("detail", f"Backend error {response.status_code}"))
    return response.json()


def get_health() -> dict | None:
    """Server status and data freshness, or None if the backend is down."""
    try:
        return httpx.get(f"{BACKEND_URL}/health", timeout=5).json()
    except httpx.HTTPError:
        return None


def list_conversations() -> list[dict]:
    """Saved conversations, newest first: id, title, updated_at, questions."""
    return _get("/conversations")


def get_conversation(conversation_id: str) -> dict:
    """{"id", "title", "messages"} - the messages in the same shape the chat screen shows."""
    return _get(f"/conversations/{conversation_id}")


def delete_conversation(conversation_id: str) -> None:
    try:
        httpx.delete(f"{BACKEND_URL}/conversations/{conversation_id}", timeout=10).raise_for_status()
    except httpx.HTTPError:
        raise BackendError("Could not delete the conversation.")


def _get(path: str):
    try:
        response = httpx.get(f"{BACKEND_URL}{path}", timeout=10)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPError:
        raise BackendError(f"Could not load {path} from the backend.")


def transcribe(audio_bytes: bytes) -> str:
    """Sends a voice recording to the backend and returns the text."""
    try:
        response = httpx.post(f"{BACKEND_URL}/transcribe", content=audio_bytes, timeout=120)
    except httpx.HTTPError:
        raise BackendError(f"Could not reach the backend at {BACKEND_URL}. Is it running?")
    if response.status_code != 200:
        raise BackendError(response.json().get("detail", f"Backend error {response.status_code}"))
    return response.json()["text"]
