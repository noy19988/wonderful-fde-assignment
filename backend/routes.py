"""Every HTTP route the frontend calls, and the exact shape of each request and response."""

import uuid

import anthropic
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import agent
import config
import conversation_store
import data_store
import speech_to_text

router = APIRouter()


# --- Request and response shapes ---------------------------------------------

class ChatRequest(BaseModel):
    conversation_id: uuid.UUID = Field(description="A UUID the frontend picks; a new id starts a new conversation.")
    message: str = Field(min_length=1, max_length=4000)


class ToolCall(BaseModel):
    tool: str
    input: dict
    ok: bool
    result: dict | None = None   # the tool's output, for the score table in the frontend
    error: str | None = None


class Source(BaseModel):
    source: str | None
    period: str | None = None
    fetched_at: str | None = None
    live: bool = False
    stale: bool = False


class ChatResponse(BaseModel):
    answer: str
    tool_calls: list[ToolCall]
    sources: list[Source]   # built from the tools that ran, not written by the LLM


# --- Routes ------------------------------------------------------------------

@router.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> dict:
    """Send one message to the agent and get its answer."""
    try:
        return agent.chat(str(request.conversation_id), request.message)
    except anthropic.APIStatusError as error:
        raise HTTPException(status_code=502, detail=f"The language model returned an error: {error.message}")
    except anthropic.APIConnectionError:
        raise HTTPException(status_code=502, detail="Could not reach the language model. Check the internet connection.")


@router.get("/health")
def health() -> dict:
    """Is the server up, and how fresh is each dataset in the snapshot."""
    return {"status": "ok", "snapshot": data_store.snapshot_info()}


@router.get("/conversations")
def list_conversations() -> list[dict]:
    """Every saved conversation, newest first: id, title, last update, number of questions."""
    return conversation_store.list_all()


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str) -> dict:
    """One saved conversation, as the chat screen shows it."""
    conversation = _load_existing(conversation_id)
    return {"id": conversation["id"], "title": conversation["title"], "messages": conversation["display_messages"]}


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str) -> dict:
    """Delete one saved conversation. This cannot be undone."""
    _load_existing(conversation_id)
    conversation_store.delete(conversation_id)
    return {"deleted": conversation_id}


def _load_existing(conversation_id: str) -> dict:
    try:
        conversation = conversation_store.load(conversation_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Conversation ids are UUIDs.")
    if not conversation["display_messages"]:
        raise HTTPException(status_code=404, detail="No such conversation.")
    return conversation


@router.post("/transcribe")
async def transcribe(request: Request) -> dict:
    """Voice input: the body is a recording (e.g. WAV); returns {"text", "language"}."""
    audio = await request.body()
    if not audio:
        raise HTTPException(status_code=400, detail="No audio received.")
    if len(audio) > config.MAX_AUDIO_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"Recordings are limited to {config.MAX_AUDIO_MB} MB.")
    try:
        return speech_to_text.transcribe(audio)
    except speech_to_text.AudioError as error:
        raise HTTPException(status_code=400, detail=str(error))
