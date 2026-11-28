"""The tools the agent can call.

Each tool has two parts:
  1. A definition (name, description, input schema) - this is what Claude sees.
  2. A Python function - this is what actually runs. It only calls scoring.py,
     data_store.py or a live data source, so every number comes from code.

run_tool() runs a tool by name and also returns the sources it used, so the
frontend's "sources and assumptions" panel is built from what really ran.
"""

from datetime import datetime, timezone

import pandas as pd

import config
import data_store
import scoring
from data_sources import bts, faa

HUB_SIZES = {"Large": "L", "Medium": "M", "Small": "S"}
CAPPED_GROWTH_WARNING = ("Gates are much busier than at similar airports but growth is slow: growth may be held "
                         "back by the lack of gate capacity, so the growth score may understate demand.")


# --- Tool definitions (what Claude sees) -------------------------------------

_HUB_SIZE_LIST = {"type": "array", "items": {"type": "string", "enum": list(HUB_SIZES)},
                  "description": "Only airports of these sizes (FAA hub classification)."}
_AIRPORT_LIST = {"type": "array", "items": {"type": "string"},
                 "description": "Airport IATA codes, e.g. [\"LAX\", \"SNA\"]."}

TOOL_DEFINITIONS = [
    {
        "name": "find_airports",
        "description": (
            "Find airports in the coverage (US Large, Medium and Small hubs) by name, city, code, "
            "state, region or size. Use it to turn place names into airport codes, or to see which "
            "airports are in an area. Returns code, name, city, state, size and yearly passengers."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Part of a name, city or code, e.g. 'Los Angeles' or 'Santa Ana'."},
                "states": {"type": "array", "items": {"type": "string"}, "description": "Two-letter state codes."},
                "region": {"type": "string", "enum": list(config.REGIONS)},
                "hub_sizes": _HUB_SIZE_LIST,
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "rank_airports",
        "description": (
            "Rank airports by terminal expansion opportunity (0-100, higher is better), using the "
            "deterministic scoring method. Filter by airport codes, region, states and/or size; with no "
            "filter, ranks all airports. Each result includes the score breakdown, the national rank, "
            "the main bottleneck, a recommendation (strong candidate or not) and data completeness."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "airports": _AIRPORT_LIST,
                "region": {"type": "string", "enum": list(config.REGIONS)},
                "states": {"type": "array", "items": {"type": "string"}},
                "hub_sizes": _HUB_SIZE_LIST,
                "main_bottleneck": {"type": "string", "enum": ["terminal", "both", "runways", "none"],
                                    "description": "Only airports with this main bottleneck."},
                "top_n": {"type": "integer", "minimum": 1, "maximum": 50, "description": "How many to return (default 10)."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_airport_details",
        "description": (
            "All metrics and scores for one or more airports, side by side, plus the values of a "
            "typical airport for comparison. Use it to explain a score, compare airports (e.g. "
            "congestion at LAX vs SNA), or answer follow-up questions about an airport."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"airports": {**_AIRPORT_LIST, "minItems": 1, "maxItems": 8}},
            "required": ["airports"],
            "additionalProperties": False,
        },
    },
    {
        "name": "long_haul_share",
        "description": (
            "Share of departing passenger flights (and of passengers) that are long-haul, for one "
            f"airport, from a full year of route data. Default long-haul threshold: "
            f"{config.LONG_HAUL_MIN_MILES} miles. Cargo flights are not counted."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "airport": {"type": "string", "description": "IATA code."},
                "min_miles": {"type": "integer", "minimum": 500, "maximum": 8000,
                              "description": f"Long-haul threshold in miles (default {config.LONG_HAUL_MIN_MILES})."},
            },
            "required": ["airport"],
            "additionalProperties": False,
        },
    },
    {
        "name": "unmet_demand",
        "description": (
            "Unmet demand estimate for one airport: a 0-100 index from three signs (full planes, "
            "congested runways, crowded gates), the signs sorted strongest first, and an estimated "
            "range of missing seats and flights per year."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"airport": {"type": "string", "description": "IATA code."}},
            "required": ["airport"],
            "additionalProperties": False,
        },
    },
    {
        "name": "live_airport_status",
        "description": (
            "Live status from the FAA right now: ground stops, delay programs and closures. Context "
            "only - never part of the score. Leave airport empty to get every current event."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"airport": {"type": "string", "description": "IATA code (optional)."}},
            "additionalProperties": False,
        },
    },
    {
        "name": "live_monthly_traffic",
        "description": (
            "Monthly passengers, seats and departures for one airport, queried live from the BTS API. "
            "Use it for the most recent months or a monthly trend."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "airport": {"type": "string", "description": "IATA code."},
                "months": {"type": "integer", "minimum": 1, "maximum": 36, "description": "How many recent months (default 12)."},
            },
            "required": ["airport"],
            "additionalProperties": False,
        },
    },
]


class ToolError(Exception):
    """A problem the model should see and can fix, e.g. an airport code we do not cover."""


# --- Running a tool ----------------------------------------------------------

def run_tool(name: str, tool_input: dict) -> tuple[dict, list[dict]]:
    """Run one tool. Returns (result for Claude, sources used for the panel)."""
    function, datasets = _TOOLS[name]
    tool_input = dict(tool_input)
    if "airport" in tool_input:   # accept "sfo" as well as "SFO"
        tool_input["airport"] = tool_input["airport"].upper()
    if "airports" in tool_input:
        tool_input["airports"] = [code.upper() for code in tool_input["airports"]]
    result = function(**tool_input)
    sources = [_snapshot_source(dataset) for dataset in datasets]
    if name.startswith("live_"):
        sources.append({"source": result.pop("_live_source"), "live": True,
                        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return result, sources


# --- The tool functions ------------------------------------------------------

def find_airports(text: str | None = None, states: list[str] | None = None,
                  region: str | None = None, hub_sizes: list[str] | None = None) -> dict:
    s = _scores()
    mask = _filter_mask(s, region=region, states=states, hub_sizes=hub_sizes)
    if text:
        t = text.lower()
        mask &= (s.index.str.lower() == t) | s["name"].str.lower().str.contains(t) | s["city"].str.lower().str.contains(t)
    found = s[mask].sort_values("passengers", ascending=False)
    return {
        "count": len(found),
        "airports": [_identity(code, row) for code, row in found.iterrows()],
        "note": "Coverage is the FAA's Large, Medium and Small hubs. Smaller airports are not included.",
    }


def rank_airports(airports: list[str] | None = None, region: str | None = None, states: list[str] | None = None,
                  hub_sizes: list[str] | None = None, main_bottleneck: str | None = None, top_n: int = 10) -> dict:
    s = _scores()
    if airports:
        _check_codes(airports)
    mask = _filter_mask(s, airports=airports, region=region, states=states, hub_sizes=hub_sizes)
    if main_bottleneck:
        mask &= s["main_bottleneck"].str.startswith(main_bottleneck)
    group = s[mask].sort_values("opportunity_score", ascending=False)
    return {
        "period": s.attrs,
        "airports_in_group": len(group),
        "airports_in_coverage": len(s),
        "strong_candidates_in_group": group.index[group["recommendation"] == "strong candidate"].tolist(),
        "ranking": [{"rank_in_group": i + 1, **_score_summary(code, row)}
                    for i, (code, row) in enumerate(group.head(top_n).iterrows())],
        "method": method_summary(),
    }


def get_airport_details(airports: list[str]) -> dict:
    s = _scores()
    _check_codes(airports)
    typical = {column: _round(s[column].median(), 4) for column in
               ["growth_pct_per_year", "load_factor", "passengers_per_gate", "nas_delay_rate",
                "delay_rate", "cancellation_rate"]}
    return {
        "period": s.attrs,
        "airports": [_details(code, s.loc[code]) for code in airports],
        "typical_airport_median": typical,
        "method": method_summary(),
    }


def long_haul_share(airport: str, min_miles: int = config.LONG_HAUL_MIN_MILES) -> dict:
    _check_codes([airport])
    result = scoring.long_haul_share(data_store.load("routes"), airport, min_miles)
    if "error" in result:
        raise ToolError(result["error"])
    for key in ["share_of_flights", "share_of_passengers"]:
        result[key] = round(result[key], 4)
    result["counted"] = ("Departing passenger flights (scheduled and charter) and their departing passengers. "
                         "Cargo flights excluded.")
    return result


def unmet_demand(airport: str) -> dict:
    _check_codes([airport])
    return scoring.unmet_demand(_scores(), data_store.load("routes"), airport)


def live_airport_status(airport: str | None = None) -> dict:
    status = faa.fetch_live_status()
    events = status["events"]
    if airport:
        events = [e for e in events if e["airport"] == airport.upper()]
    return {
        "updated": status["updated"],
        "events": events,
        "note": ("Closures are often partial notices, e.g. closed only to private (general aviation) planes. "
                 "Live status is context only and never part of the score."),
        "_live_source": "FAA NAS Status API (live)",
    }


def live_monthly_traffic(airport: str, months: int = 12) -> dict:
    _check_codes([airport])
    first_year = datetime.now(timezone.utc).year - (months // 12) - 1
    df = bts.fetch_monthly_traffic([airport], first_year).tail(months)
    df["load_factor"] = (df["passengers"] / df["seats"]).round(3)
    return {
        "airport": airport,
        "months": df[["month", "passengers", "seats", "departures", "load_factor"]].to_dict("records"),
        "note": "Departing flights only. Departures include cargo flights; passengers and seats do not.",
        "_live_source": "BTS T-100 Segment Summary By Origin Airport (Socrata API, live)",
    }


_TOOLS = {   # tool name -> (function, snapshot datasets it reads)
    "find_airports": (find_airports, ["airports"]),
    "rank_airports": (rank_airports, ["airports", "monthly_traffic", "delays", "gates"]),
    "get_airport_details": (get_airport_details, ["airports", "monthly_traffic", "delays", "gates"]),
    "long_haul_share": (long_haul_share, ["routes"]),
    "unmet_demand": (unmet_demand, ["monthly_traffic", "delays", "gates", "routes"]),
    "live_airport_status": (live_airport_status, []),
    "live_monthly_traffic": (live_monthly_traffic, []),
}


# --- Helpers -----------------------------------------------------------------

def _scores() -> pd.DataFrame:
    return scoring.score_all_airports()


def _check_codes(codes: list[str]) -> None:
    unknown = [c for c in codes if c not in _scores().index]
    if unknown:
        raise ToolError(f"Not in coverage: {unknown}. Coverage is US Large, Medium and Small hubs, by IATA code. "
                        "Use find_airports to look up codes.")


def _filter_mask(s: pd.DataFrame, airports=None, region=None, states=None, hub_sizes=None) -> pd.Series:
    mask = pd.Series(True, index=s.index)
    if airports:
        mask &= s.index.isin([a.upper() for a in airports])
    if region:
        mask &= s["state"].isin(config.REGIONS[region])
    if states:
        mask &= s["state"].isin([x.upper() for x in states])
    if hub_sizes:
        mask &= s["hub_type"].isin([HUB_SIZES[h] for h in hub_sizes])
    return mask


def _identity(code: str, row: pd.Series) -> dict:
    return {"airport": code, "name": row["name"], "city": row["city"], "state": row["state"],
            "size": row["hub_label"],
            "departing_passengers_last_12_months": _round(row["passengers"]),
            "approx_total_passengers_last_12_months": _round(row["passengers"] * 2)}   # arriving + departing


def _score_summary(code: str, row: pd.Series) -> dict:
    return {
        **_identity(code, row),
        "opportunity_score": _round(row["opportunity_score"]),
        "national_rank": int(row["rank"]),
        "terminal_score": _round(row["terminal_score"]),
        "airside_score": _round(row["airside_score"]),
        "airside_penalty_pct": _round(row["airside_penalty"] * 100),
        "component_scores": {c: _round(row[f"score_{c}"]) for c in config.TERMINAL_WEIGHTS},
        "recommendation": row["recommendation"],
        "main_bottleneck": row["main_bottleneck"],
        "bottleneck_meaning": scoring.BOTTLENECKS[row["main_bottleneck"].split(" ")[0]],
        "data_completeness_pct": _round(row["data_completeness"] * 100),
        "missing_inputs": row["missing_inputs"],
        **({"warning": CAPPED_GROWTH_WARNING} if row["growth_may_be_capped"] else {}),
    }


def _details(code: str, row: pd.Series) -> dict:
    return {
        **_score_summary(code, row),
        "metrics": {
            "growth_pct_per_year_last_2_years": _round(row["growth_pct_per_year"], 4),
            "departing_passengers_added_last_2_years": _round(row["passengers_added"]),
            "growth_vs_2019_context_only": _round(row["growth_vs_pre_covid"], 4),
            "load_factor": _round(row["load_factor"], 4),
            "gates_openstreetmap": _round(row["gates"]),
            "passengers_per_gate": _round(row["passengers_per_gate"]),
            "gate_load_vs_same_size_airports": _round(row["gate_load_vs_peers"], 2),
            "nas_delay_rate": _round(row["nas_delay_rate"], 4),
            "nas_delays_vs_typical_airport": _round(row["nas_vs_typical"], 2),
            "all_delays_rate_context_only": _round(row["delay_rate"], 4),
            "cancellation_rate_context_only": _round(row["cancellation_rate"], 4),
        },
        "unmet_demand_index": _round(row["unmet_demand_index"]),
    }


def method_summary() -> str:
    w = config.TERMINAL_WEIGHTS
    return (f"Each metric becomes 0-100 = share of covered airports it beats. Terminal score = "
            f"{w['growth_pct']:.0%} growth % + {w['passengers_added']:.0%} passengers added + "
            f"{w['gate_load']:.0%} passengers per gate vs same-size airports + {w['load_factor']:.0%} load factor. "
            f"Opportunity = terminal score reduced by up to {config.AIRSIDE_PENALTY_MAX:.0%} when NAS delays are "
            f"{config.AIRSIDE_PENALTY_STARTS_AT}x-{config.AIRSIDE_PENALTY_FULL_AT}x the typical airport. "
            f"Size is not in the score.")


def _snapshot_source(dataset: str) -> dict:
    info = data_store.snapshot_info().get(dataset, {})
    return {"source": info.get("source"), "period": info.get("period"), "fetched_at": info.get("fetched_at"),
            "stale": info.get("stale", False), "live": False}


def _round(value, digits: int = 0):
    if value is None or (isinstance(value, float) and pd.isna(value)) or pd.isna(value):
        return None
    return round(float(value), digits) if digits else int(round(float(value)))
