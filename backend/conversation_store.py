"""Saves conversations as files, so they survive a server restart and can be reopened or deleted.

One JSON file per conversation, in backend/conversations/ (not saved in Git). Each file holds:
  - api_messages:     the conversation exactly as Claude sees it (needed for follow-up questions)
  - display_messages: what the chat screen shows (answers, tool calls, sources)

There are no user accounts: everyone who opens the app sees every conversation.
"""

import json
import uuid
from datetime import datetime, timezone

import config

CONVERSATIONS_DIR = config.BACKEND_DIR / "conversations"
TITLE_LENGTH = 60


def load(conversation_id: str) -> dict:
    """The saved conversation, or a new empty one."""
    path = _path(conversation_id)
    if path.exists():
        return json.loads(path.read_text())
    now = _now()
    return {"id": conversation_id, "title": "", "created_at": now, "updated_at": now,
            "api_messages": [], "display_messages": []}


def add_exchange(conversation: dict, user_text: str, api_messages: list, reply: dict) -> None:
    """Record one question and its answer, then save the file."""
    conversation["api_messages"] = api_messages
    conversation["display_messages"] += [
        {"id": str(uuid.uuid4()), "role": "user", "content": user_text},
        {"id": str(uuid.uuid4()), "role": "assistant", "content": reply["answer"],
         "tool_calls": reply["tool_calls"], "sources": reply["sources"]},
    ]
    if not conversation["title"]:
        conversation["title"] = user_text[:TITLE_LENGTH] + ("..." if len(user_text) > TITLE_LENGTH else "")
    conversation["updated_at"] = _now()
    CONVERSATIONS_DIR.mkdir(exist_ok=True)
    _path(conversation["id"]).write_text(json.dumps(conversation, default=str))


def list_all() -> list[dict]:
    """Every saved conversation, newest first (without the messages)."""
    conversations = [json.loads(p.read_text()) for p in CONVERSATIONS_DIR.glob("*.json")]
    conversations.sort(key=lambda c: c["updated_at"], reverse=True)
    return [{"id": c["id"], "title": c["title"], "updated_at": c["updated_at"],
             "questions": len(c["display_messages"]) // 2} for c in conversations]


def delete(conversation_id: str) -> bool:
    """Delete a conversation file. Returns False if it did not exist."""
    path = _path(conversation_id)
    if not path.exists():
        return False
    path.unlink()
    return True


def _path(conversation_id: str):
    uuid.UUID(conversation_id)   # only accept real ids, so a request can never point at another file
    return CONVERSATIONS_DIR / f"{conversation_id}.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
