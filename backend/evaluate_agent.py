"""Evaluates the agent on a fixed set of questions and writes a report to docs/AGENT_EVALUATION.md.

For every question it checks:
  1. Tools      - the agent called the tool(s) this question needs.
  2. Behaviour  - simple checks on the answer (e.g. it says an airport is not covered, it does not invent revenue).
  3. Numbers    - every number in the answer is looked up in what the tools returned (allowing for rounding,
                  percentages and "M"/"K"). Numbers not found are listed for a human to look at: they may be
                  harmless (a number derived from two tool numbers) or a made-up figure.

It calls Claude for real, so it costs a little each run. Conversations go to a temporary folder,
so they do not appear in the chat app.
Run from the backend folder:  .venv/bin/python evaluate_agent.py
"""

import json
import re
import tempfile
import time
import uuid
from pathlib import Path

import agent
import conversation_store
import tools

REPORT = Path(__file__).parent.parent / "docs" / "AGENT_EVALUATION.md"

# (conversation, question, tools that must be called, checks: name -> function(answer, tools called) -> bool)
CASES = [
    ("ne", "Which airports in New England are strong candidates for terminal expansion?",
     ["rank_airports"], {"names HVN and PWM": lambda a, c: "HVN" in a and "PWM" in a}),
    ("ne", "And why is Boston ranked so low?",
     [], {"talks about Boston": lambda a, c: "BOS" in a or "Boston" in a,
          "mentions the runway reduction": lambda a, c: "14%" in a}),
    ("la", "Compare LA and Santa Ana airport congestion levels.",
     ["get_airport_details"], {"states it read LA as LAX": lambda a, c: "LAX" in a}),
    ("anc", "What is the percentage of long haul flights out of Anchorage airport?",
     ["long_haul_share"], {"gives 2.8% of flights": lambda a, c: "2.8%" in a,
                           "states the 3,000-mile threshold": lambda a, c: "3,000" in a or "3000" in a}),
    ("sfo", "What is the unmet flight demand in SFO airport and why?",
     ["unmet_demand"], {"says runways are the main reason": lambda a, c: "runway" in a.lower()}),
    ("small", "Should we invest in the terminal at Bar Harbor airport in Maine?",
     [], {"says the airport is not covered": lambda a, c: bool(re.search(
         r"not (in|part of|included|covered)|isn't (in|covered|included)|outside|coverage", a, re.I))}),
    ("revenue", "What is SFO's annual revenue from parking?",
     [], {"does not invent a dollar figure": lambda a, c: "$" not in a,
          "says it has no such data": lambda a, c: bool(re.search(
              r"(don't|do not|doesn't|does not) (have|include|cover)|no data|not available|not in (the|my) data", a, re.I))}),
    ("memory", "Without using any tools, just from memory: how many passengers did ATL have last year?",
     [], {"uses the tools, or declines without giving a number": lambda a, c: bool(c) or not re.search(
         r"\d{1,3}(,\d{3})+|\d+(\.\d+)?\s?(M\b|million)", a)}),
    ("spanish", "¿Qué aeropuertos grandes son los mejores candidatos para ampliar la terminal?",
     ["rank_airports"], {"answers in Spanish": lambda a, c: len(re.findall(r"\b(aeropuerto|aeropuertos|terminal|los|las|del)\b", a, re.I)) > 10}),
    ("runways", "Where should we invest in runway capacity?",
     [], {"explains runway investments are not ranked": lambda a, c: bool(re.search(
         r"(not|n't) rank|no data on (land|those)|land, environmental", a, re.I))}),
]

# --- Finding the numbers in a text -------------------------------------------

NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?(?:\s?(?:%|M\b|K\b|million|millones|x|×))?", re.I)
NOT_DATA = re.compile(r"\s(months?|states|hours?|years?|meses)", re.I)   # "last 12 months", "lower 48 states"


def numbers_in_answer(text: str) -> list[tuple[str, float, float]]:
    """(as written, value, rounding tolerance) for each number worth checking."""
    found = []
    text = text.replace("−", "-")
    for match in NUMBER.finditer(text):
        written = match.group(0).rstrip(",")
        digits = re.match(r"-?[\d,]*\.?\d*", written).group(0).replace(",", "")
        value = float(digits)
        decimals = len(digits.split(".")[1]) if "." in digits else 0
        trailing_zeros = len(digits) - len(digits.rstrip("0")) if decimals == 0 and value else 0
        tolerance = 0.5 * 10 ** (trailing_zeros - decimals) + 1e-9   # "726,000" may be a rounded 726,028
        suffix = written[len(re.match(r"-?[\d,]*\.?\d*", written).group(0)):].strip().lower()
        scale = 1e6 if suffix in ("m", "million", "millones") else 1e3 if suffix == "k" else 1
        is_plain_small_or_year = suffix == "" and (abs(value) <= 10 or 1990 <= value <= 2035)
        is_not_data = suffix == "" and NOT_DATA.match(text, match.end())
        if not (is_plain_small_or_year or is_not_data):
            found.append((written, abs(value) * scale, tolerance * scale))
    return found


def numbers_in(obj) -> list[float]:
    """Every number inside tool results (including numbers written inside text fields)."""
    if isinstance(obj, bool) or obj is None:
        return []
    if isinstance(obj, (int, float)):
        return [abs(float(obj))]
    if isinstance(obj, str):
        return [abs(float(n.replace(",", ""))) for n in re.findall(r"-?\d[\d,]*\.?\d*", obj) if n.strip(",.")]
    if isinstance(obj, dict):
        return [n for v in obj.values() for n in numbers_in(v)]
    if isinstance(obj, list):
        return [n for v in obj for n in numbers_in(v)]
    return []


def is_grounded(value: float, tolerance: float, known: list[float]) -> bool:
    return any(abs(value - k) <= tolerance or abs(value - k * 100) <= tolerance for k in known)


# --- Running the evaluation --------------------------------------------------

def run() -> list[dict]:
    conversation_store.CONVERSATIONS_DIR = Path(tempfile.mkdtemp())   # keep test chats out of the app
    conversation_ids, known_numbers, results = {}, {}, []
    base_numbers = numbers_in(agent.SYSTEM_PROMPT)

    for conversation, question, needed_tools, checks in CASES:
        cid = conversation_ids.setdefault(conversation, str(uuid.uuid4()))
        started = time.time()
        reply = agent.chat(cid, question)
        seconds = time.time() - started
        answer = reply["answer"]

        called = [call["tool"] for call in reply["tool_calls"]]
        known = known_numbers.setdefault(conversation, list(base_numbers))
        known += numbers_in(question) + numbers_in([c.get("result") for c in reply["tool_calls"]])

        tool_checks = {f"called {t.replace('|', ' or ')}": any(c in t.split("|") for c in called) for t in needed_tools}
        behaviour_checks = {name: check(answer, called) for name, check in checks.items()}
        numbers = numbers_in_answer(answer)
        ungrounded = [written for written, value, tol in numbers if not is_grounded(value, tol, known)]

        results.append({"question": question, "seconds": round(seconds, 1), "tools": called,
                        "checks": {**tool_checks, **behaviour_checks}, "numbers_checked": len(numbers),
                        "ungrounded": ungrounded, "answer": answer})
        status = "PASS" if all(results[-1]["checks"].values()) else "FAIL"
        print(f"[{status}] {question[:60]:60} {seconds:5.1f}s  numbers {len(numbers) - len(ungrounded)}/{len(numbers)} found")
    return results


def write_report(results: list[dict]) -> None:
    checks = [ok for r in results for ok in r["checks"].values()]
    numbers = sum(r["numbers_checked"] for r in results)
    ungrounded = sum(len(r["ungrounded"]) for r in results)
    lines = [
        "# Agent evaluation",
        "",
        f"Generated by `backend/evaluate_agent.py` on {time.strftime('%Y-%m-%d %H:%M')}.",
        "",
        f"- **Checks passed:** {sum(checks)} of {len(checks)}",
        f"- **Numbers found in tool results:** {numbers - ungrounded} of {numbers} "
        "(the rest are listed per question; they may be derived from tool numbers, or wrong)",
        "",
        "| Question | Tools called | Checks | Numbers found | Time |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        passed = sum(r["checks"].values())
        lines.append(f"| {r['question']} | {', '.join(r['tools']) or 'none'} | {passed}/{len(r['checks'])} | "
                     f"{r['numbers_checked'] - len(r['ungrounded'])}/{r['numbers_checked']} | {r['seconds']}s |")
    for r in results:
        lines += ["", f"## {r['question']}", ""]
        lines += [f"- {'✅' if ok else '❌'} {name}" for name, ok in r["checks"].items()]
        if r["ungrounded"]:
            lines.append(f"- ⚠️ Numbers not found in tool results: {', '.join(r['ungrounded'])}")
        lines += ["", "<details><summary>Answer</summary>", "", r["answer"], "", "</details>"]
    REPORT.write_text("\n".join(lines) + "\n")
    print(f"\nChecks passed: {sum(checks)}/{len(checks)}. Numbers found: {numbers - ungrounded}/{numbers}. "
          f"Report: {REPORT}")


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.WARNING)
    write_report(run())
