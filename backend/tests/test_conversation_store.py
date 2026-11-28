"""Tests that conversations are saved, listed and deleted correctly (no LLM, uses a temporary folder)."""

import uuid

import pytest

import conversation_store


@pytest.fixture(autouse=True)
def temporary_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(conversation_store, "CONVERSATIONS_DIR", tmp_path)


def test_save_list_and_reopen():
    cid = str(uuid.uuid4())
    conversation = conversation_store.load(cid)
    reply = {"answer": "HVN and PWM.", "tool_calls": [], "sources": []}
    conversation_store.add_exchange(conversation, "Which New England airports?", [{"role": "user", "content": "x"}], reply)

    listed = conversation_store.list_all()
    assert listed[0]["id"] == cid and listed[0]["title"] == "Which New England airports?" and listed[0]["questions"] == 1
    reopened = conversation_store.load(cid)
    assert [m["role"] for m in reopened["display_messages"]] == ["user", "assistant"]
    assert reopened["api_messages"] == [{"role": "user", "content": "x"}]


def test_delete():
    cid = str(uuid.uuid4())
    conversation_store.add_exchange(conversation_store.load(cid), "q", [], {"answer": "a", "tool_calls": [], "sources": []})
    assert conversation_store.delete(cid) is True
    assert conversation_store.delete(cid) is False
    assert conversation_store.list_all() == []


def test_only_uuid_ids_are_accepted():
    with pytest.raises(ValueError):
        conversation_store.load("../config")
