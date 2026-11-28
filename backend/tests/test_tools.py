"""Tests that each tool returns the right data for known inputs (no LLM, uses the local snapshot)."""

import pytest

import tools


def test_every_defined_tool_has_a_function():
    assert {t["name"] for t in tools.TOOL_DEFINITIONS} == set(tools._TOOLS)


def test_rank_new_england_returns_its_seven_airports_with_sources():
    result, sources = tools.run_tool("rank_airports", {"region": "New England"})
    assert result["airports_in_group"] == 7
    assert {r["state"] for r in result["ranking"]} <= {"ME", "NH", "VT", "MA", "RI", "CT"}
    assert all(s["fetched_at"] for s in sources)   # every number can be traced to a dated source


def test_lowercase_codes_are_accepted():
    result, _ = tools.run_tool("get_airport_details", {"airports": ["sfo"]})
    assert result["airports"][0]["airport"] == "SFO"


def test_unknown_airport_gives_a_clear_error():
    with pytest.raises(tools.ToolError, match="Not in coverage"):
        tools.run_tool("unmet_demand", {"airport": "XYZ"})


def test_long_haul_threshold_can_be_changed():
    default, _ = tools.run_tool("long_haul_share", {"airport": "ANC"})
    lower, _ = tools.run_tool("long_haul_share", {"airport": "ANC", "min_miles": 1500})
    assert lower["share_of_flights"] > default["share_of_flights"]
