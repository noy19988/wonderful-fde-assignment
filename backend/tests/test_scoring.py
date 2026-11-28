"""Tests that the score is calculated exactly as documented in DESIGN.md section 3.

They use small made-up tables, so the expected numbers can be checked by hand.
Run from the backend folder:  .venv/bin/python -m pytest
"""

import math

import pandas as pd
import pytest

import config
import scoring


def months(first_year: int, last_year: int) -> list[str]:
    return [f"{y}-{m:02d}" for y in range(first_year, last_year + 1) for m in range(1, 13)]


def make_traffic(airport: str, passengers_per_month: dict[int, int], load_factor: float = 0.8) -> pd.DataFrame:
    """Same passengers every month of a year: {2024: 1000, 2026: 1210}"""
    rows = []
    for year, passengers in passengers_per_month.items():
        for month in months(year, year):
            rows.append({"airport": airport, "month": month, "departures": 10,
                         "passengers": passengers, "seats": round(passengers / load_factor)})
    return pd.DataFrame(rows)


# --- percentile_score --------------------------------------------------------

def test_percentile_score_highest_is_100_lowest_is_0_middle_is_50():
    scores = scoring.percentile_score(pd.Series([10, 20, 30], index=["A", "B", "C"]))
    assert scores.to_dict() == {"A": 0, "B": 50, "C": 100}


def test_percentile_score_is_not_stretched_by_an_extreme_value():
    # HVN-style outlier: it gets 100, and the others keep their places
    scores = scoring.percentile_score(pd.Series([1, 2, 3, 1500], index=["A", "B", "C", "HVN"]))
    assert scores["HVN"] == 100
    assert scores["C"] == pytest.approx(66.67, abs=0.01)


def test_percentile_score_keeps_missing_values_missing():
    scores = scoring.percentile_score(pd.Series([10, None, 30], index=["A", "B", "C"]))
    assert math.isnan(scores["B"])
    assert scores["C"] == 100


# --- compute_metrics ---------------------------------------------------------

def test_growth_is_measured_over_two_years():
    # 1,000 passengers a month two years ago, 1,210 now -> 10% a year, 2,520 added per year-total
    traffic = pd.concat([make_traffic("AAA", {2024: 1000, 2025: 1100, 2026: 1210})])
    airports = pd.DataFrame([{"airport": "AAA", "name": "A", "city": "A", "state": "MA",
                              "hub_type": "S", "hub_label": "Small hub"}])
    delays = pd.DataFrame(columns=["airport", "flights", "delayed_flights", "nas_delayed_flights", "cancelled_flights"])
    gates = pd.DataFrame([{"airport": "AAA", "gates": 4}])

    m = scoring.compute_metrics(airports, traffic, delays, gates).loc["AAA"]
    assert m["growth_pct_per_year"] == pytest.approx(0.10)
    assert m["passengers_added"] == (1210 - 1000) * 12
    assert m["load_factor"] == pytest.approx(0.8, abs=0.001)
    assert m["passengers_per_gate"] == 1210 * 12 / 4


def test_zero_gates_means_unknown_not_zero():
    traffic = make_traffic("AAA", {2024: 1000, 2026: 1000})
    airports = pd.DataFrame([{"airport": "AAA", "name": "A", "city": "A", "state": "MA",
                              "hub_type": "S", "hub_label": "Small hub"}])
    delays = pd.DataFrame(columns=["airport", "flights", "delayed_flights", "nas_delayed_flights", "cancelled_flights"])
    gates = pd.DataFrame([{"airport": "AAA", "gates": 0}])

    m = scoring.compute_metrics(airports, traffic, delays, gates).loc["AAA"]
    assert math.isnan(m["gates"])
    assert math.isnan(m["passengers_per_gate"])


# --- score_airports ----------------------------------------------------------

def metrics_table(rows: dict[str, dict]) -> pd.DataFrame:
    columns = ["growth_pct_per_year", "passengers_added", "gate_load_vs_peers", "load_factor", "nas_delay_rate"]
    return pd.DataFrame.from_dict(rows, orient="index")[columns]


def test_terminal_score_uses_the_configured_weights():
    m = metrics_table({
        "BEST":  {"growth_pct_per_year": 3, "passengers_added": 3, "gate_load_vs_peers": 3, "load_factor": 3, "nas_delay_rate": 1},
        "MID":   {"growth_pct_per_year": 2, "passengers_added": 2, "gate_load_vs_peers": 2, "load_factor": 2, "nas_delay_rate": 2},
        "WORST": {"growth_pct_per_year": 1, "passengers_added": 1, "gate_load_vs_peers": 1, "load_factor": 1, "nas_delay_rate": 3},
    })
    s = scoring.score_airports(m)
    assert s.loc["BEST", "terminal_score"] == 100
    assert s.loc["MID", "terminal_score"] == 50
    assert s.loc["WORST", "terminal_score"] == 0


def test_missing_metric_gives_its_weight_to_the_others_and_lowers_data_completeness():
    m = metrics_table({
        "A": {"growth_pct_per_year": 3, "passengers_added": 3, "gate_load_vs_peers": None, "load_factor": 3, "nas_delay_rate": 1},
        "B": {"growth_pct_per_year": 1, "passengers_added": 1, "gate_load_vs_peers": 1, "load_factor": 1, "nas_delay_rate": 2},
        "C": {"growth_pct_per_year": 2, "passengers_added": 2, "gate_load_vs_peers": 2, "load_factor": 2, "nas_delay_rate": 3},
    })
    s = scoring.score_airports(m)
    assert s.loc["A", "terminal_score"] == pytest.approx(100)   # best in every metric it has
    assert s.loc["A", "data_completeness"] == pytest.approx(0.8)   # 4 of 5 inputs
    assert s.loc["A", "missing_inputs"] == ["gate_load_vs_peers"]


@pytest.mark.parametrize("nas_vs_typical, expected_penalty", [
    (1.0, 0.0),    # a typical airport: no reduction
    (1.5, 0.0),    # the reduction starts here
    (2.25, 0.15),  # halfway between 1.5x and 3x: half of the 30%
    (3.0, 0.30),   # the full 30%
    (4.0, 0.30),   # never more than 30%
])
def test_airside_penalty_uses_delays_compared_with_the_typical_airport(nas_vs_typical, expected_penalty):
    # Three airports: two typical (NAS 4%) and one being tested. The median is 4%.
    m = metrics_table({
        "T1": {"growth_pct_per_year": 1, "passengers_added": 1, "gate_load_vs_peers": 1, "load_factor": 1, "nas_delay_rate": 0.04},
        "T2": {"growth_pct_per_year": 2, "passengers_added": 2, "gate_load_vs_peers": 2, "load_factor": 2, "nas_delay_rate": 0.04},
        "X":  {"growth_pct_per_year": 3, "passengers_added": 3, "gate_load_vs_peers": 3, "load_factor": 3,
               "nas_delay_rate": 0.04 * nas_vs_typical},
    })
    s = scoring.score_airports(m)
    assert s.loc["X", "airside_penalty"] == pytest.approx(expected_penalty)
    assert s.loc["X", "opportunity_score"] == pytest.approx(100 * (1 - expected_penalty))


def test_no_delay_data_means_no_reduction():
    m = metrics_table({
        "A": {"growth_pct_per_year": 1, "passengers_added": 1, "gate_load_vs_peers": 1, "load_factor": 1, "nas_delay_rate": None},
        "B": {"growth_pct_per_year": 2, "passengers_added": 2, "gate_load_vs_peers": 2, "load_factor": 2, "nas_delay_rate": 0.05},
    })
    assert scoring.score_airports(m).loc["A", "airside_penalty"] == 0


def test_weights_add_up_to_one():
    assert sum(config.TERMINAL_WEIGHTS.values()) == pytest.approx(1.0)


# --- long_haul_share ---------------------------------------------------------

def test_long_haul_share_counts_flights_and_passengers_separately_and_ignores_cargo():
    routes = pd.DataFrame([
        # 9 short flights on small planes, 1 long flight on a big plane, 5 long cargo flights
        {"airport": "ANC", "destination": "ENA", "distance_miles": 59, "aircraft_config": "passenger",
         "service_class": "scheduled passenger", "departures": 9, "seats": 90, "passengers": 90, "year": 2025},
        {"airport": "ANC", "destination": "FRA", "distance_miles": 4677, "aircraft_config": "passenger",
         "service_class": "scheduled passenger", "departures": 1, "seats": 300, "passengers": 210, "year": 2025},
        {"airport": "ANC", "destination": "HKG", "distance_miles": 5081, "aircraft_config": "freight",
         "service_class": "scheduled all-cargo", "departures": 5, "seats": 0, "passengers": 0, "year": 2025},
    ])
    result = scoring.long_haul_share(routes, "ANC", min_miles=3000)
    assert result["share_of_flights"] == pytest.approx(0.10)      # 1 of 10 passenger flights
    assert result["share_of_passengers"] == pytest.approx(0.70)   # 210 of 300 passengers
    assert result["all_flights"] == 10                            # cargo flights are not counted


# --- unmet_demand ------------------------------------------------------------

def test_unmet_demand_index_is_the_average_of_the_three_signs():
    m = metrics_table({
        "FULL":  {"growth_pct_per_year": 1, "passengers_added": 1, "gate_load_vs_peers": 3, "load_factor": 0.90, "nas_delay_rate": 0.20},
        "MID":   {"growth_pct_per_year": 1, "passengers_added": 1, "gate_load_vs_peers": 2, "load_factor": 0.80, "nas_delay_rate": 0.05},
        "EMPTY": {"growth_pct_per_year": 1, "passengers_added": 1, "gate_load_vs_peers": 1, "load_factor": 0.70, "nas_delay_rate": 0.02},
    })
    s = scoring.score_airports(m)
    assert s.loc["FULL", "unmet_demand_index"] == 100
    assert s.loc["MID", "unmet_demand_index"] == 50
    assert s.loc["EMPTY", "unmet_demand_index"] == 0


def test_seat_shortfall_brings_planes_down_to_the_target_load_factor(monkeypatch):
    monkeypatch.setattr(config, "UNMET_DEMAND_TARGET_LOAD_FACTOR", 0.80)
    m = metrics_table({
        "A": {"growth_pct_per_year": 1, "passengers_added": 1, "gate_load_vs_peers": 1, "load_factor": 0.90, "nas_delay_rate": 0.05},
        "B": {"growth_pct_per_year": 1, "passengers_added": 1, "gate_load_vs_peers": 1, "load_factor": 0.75, "nas_delay_rate": 0.05},
        "C": {"growth_pct_per_year": 1, "passengers_added": 1, "gate_load_vs_peers": 1, "load_factor": 0.75, "nas_delay_rate": 0.05},
    })
    m["passengers"] = 900   # A: 900 passengers in 1,000 seats
    routes = pd.DataFrame([{"airport": "A", "aircraft_config": "passenger", "seats": 1000, "departures": 10}])

    result = scoring.unmet_demand(scoring.score_airports(m), routes, "A")
    # At 80%: 900 / 0.80 = 1,125 seats needed -> 125 missing. At the typical 75%: 1,200 -> 200 missing.
    assert result["seat_shortfall_per_year"] == {"low": 125, "high": 200, "target_load_factors": [0.8, 0.75]}
    assert result["extra_flights_per_year"]["low"] == 1   # 125 seats / 100 seats per flight


# --- main bottleneck ---------------------------------------------------------

@pytest.mark.parametrize("terminal_score, nas_vs_typical, expected", [
    (80, 1.0, "terminal"),    # busy terminal, normal runways
    (80, 2.0, "both"),
    (40, 2.0, "runways"),     # SFO-like: the problem is the runways
    (40, 1.0, "none"),
    (80, float("nan"), "terminal (runways unknown: no delay data)"),
])
def test_main_bottleneck(terminal_score, nas_vs_typical, expected):
    assert scoring._bottleneck(terminal_score, nas_vs_typical) == expected


# --- recommendation and capped-growth warning ---------------------------------

def test_only_terminal_bottlenecks_are_strong_candidates():
    assert scoring.RECOMMENDATIONS["terminal"] == "strong candidate"
    assert all("strong" not in text for key, text in scoring.RECOMMENDATIONS.items() if key != "terminal")


def test_capped_growth_warning_when_gates_are_full_but_growth_is_slow():
    m = metrics_table({   # five airports, so the scores are 0, 25, 50, 75, 100
        "CAPPED": {"growth_pct_per_year": 2, "passengers_added": 1, "gate_load_vs_peers": 5, "load_factor": 1, "nas_delay_rate": 0.05},
        "GROWING": {"growth_pct_per_year": 5, "passengers_added": 1, "gate_load_vs_peers": 4, "load_factor": 1, "nas_delay_rate": 0.05},
        "C": {"growth_pct_per_year": 1, "passengers_added": 1, "gate_load_vs_peers": 3, "load_factor": 1, "nas_delay_rate": 0.05},
        "D": {"growth_pct_per_year": 3, "passengers_added": 1, "gate_load_vs_peers": 2, "load_factor": 1, "nas_delay_rate": 0.05},
        "E": {"growth_pct_per_year": 4, "passengers_added": 1, "gate_load_vs_peers": 1, "load_factor": 1, "nas_delay_rate": 0.05},
    })
    s = scoring.score_airports(m)
    assert bool(s.loc["CAPPED", "growth_may_be_capped"]) is True    # gates 100, growth 25
    assert bool(s.loc["GROWING", "growth_may_be_capped"]) is False  # gates 75, growth 100
