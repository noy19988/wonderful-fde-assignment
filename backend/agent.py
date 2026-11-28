"""The agent: sends the conversation to Claude, runs the tools it asks for, and repeats until it answers.

The loop, in plain words:
  1. Send Claude the conversation so far, the instructions (system prompt) and the tool list.
  2. If Claude asks for tools, run them and send back the results.
  3. Repeat until Claude writes a final answer (or we hit the safety limit).

Conversation memory is saved to files by conversation_store.py.
Claude does not remember anything by itself; we send it the whole conversation every time.
"""

import json
import logging
from pathlib import Path

import anthropic
from dotenv import load_dotenv

import config
import conversation_store
import scoring
import tools

log = logging.getLogger(__name__)

load_dotenv(config.BACKEND_DIR.parent / ".env")   # puts ANTHROPIC_API_KEY from the .env file into the environment
client = anthropic.Anthropic()                      # reads ANTHROPIC_API_KEY from the environment


def _build_system_prompt() -> str:
    """The instructions, with the method filled in from config.py, so the explanation always matches the code."""
    template = (Path(__file__).parent / "system_prompt.md").read_text()
    return template.format(
        airport_count=len(scoring.score_all_airports()),
        method=tools.method_summary(),
        long_haul_miles=f"{config.LONG_HAUL_MIN_MILES:,}",
    )


SYSTEM_PROMPT = _build_system_prompt()   # built once, so it stays identical and can be cached


def chat(conversation_id: str, user_message: str) -> dict:
    """Answer one user message. Returns the answer text, the tools that ran, and the sources they used.

    The conversation is saved only after a complete answer, so a failed call never leaves half a turn behind.
    """
    conversation = conversation_store.load(conversation_id)
    messages = conversation["api_messages"] + [{"role": "user", "content": user_message}]
    reply = _answer(messages)
    conversation_store.add_exchange(conversation, user_message, messages, reply)
    return reply


def _answer(messages: list) -> dict:
    """The tool-use loop. Adds Claude's replies and the tool results to `messages`."""
    tool_calls, sources = [], []

    for _ in range(config.MAX_TOOL_ROUNDS):
        response = client.beta.messages.create(
            model=config.MODEL,
            max_tokens=config.MAX_TOKENS,
            system=SYSTEM_PROMPT,
            tools=tools.TOOL_DEFINITIONS,
            messages=messages,
            output_config={"effort": config.EFFORT},
            cache_control={"type": "ephemeral"},            # reuse the unchanged start of the request (cheaper, faster)
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",                            # if the model declines, the API retries on a fallback model
        )
        # Keep Claude's whole reply (text, tool requests and thinking blocks) exactly as it came back,
        # as plain dicts so it can be saved to a file.
        messages.append({"role": "assistant", "content": [block.to_dict() for block in response.content]})

        if response.stop_reason == "tool_use":
            results = []
            for block in response.content:
                if block.type == "tool_use":
                    results.append(_run_one_tool(block, tool_calls, sources))
            messages.append({"role": "user", "content": results})   # all results go back in one message
            continue

        if response.stop_reason == "pause_turn":   # the API paused a long turn; send it back to continue
            continue

        return _final_answer(response, tool_calls, sources)

    return {"answer": "I could not finish this answer within the tool-call limit. Please try a narrower question.",
            "tool_calls": tool_calls, "sources": _unique(sources)}


def _run_one_tool(block, tool_calls: list, sources: list) -> dict:
    """Run the tool Claude asked for. Errors go back to Claude as an error result, so it can correct itself."""
    try:
        result, used_sources = tools.run_tool(block.name, block.input)
        sources.extend(used_sources)
        tool_calls.append({"tool": block.name, "input": block.input, "ok": True, "result": result})
        return {"type": "tool_result", "tool_use_id": block.id, "content": json.dumps(result, default=str)}
    except Exception as error:
        log.warning("Tool %s failed: %s", block.name, error)
        tool_calls.append({"tool": block.name, "input": block.input, "ok": False, "error": str(error)})
        return {"type": "tool_result", "tool_use_id": block.id, "content": str(error), "is_error": True}


def _final_answer(response, tool_calls: list, sources: list) -> dict:
    text = "\n".join(block.text for block in response.content if block.type == "text").strip()
    if response.stop_reason == "refusal":
        text = "I can't help with that request."
    elif response.stop_reason == "max_tokens":
        text += "\n\n(The answer was cut off because it reached the length limit.)"
    return {"answer": text, "tool_calls": tool_calls, "sources": _unique(sources)}


def _unique(sources: list[dict]) -> list[dict]:
    """The same dataset may be used by several tools; list it once."""
    seen, unique = set(), []
    for source in sources:
        key = (source["source"], source["live"])
        if key not in seen:
            seen.add(key)
            unique.append(source)
    return unique
