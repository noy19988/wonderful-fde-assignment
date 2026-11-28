"""Deterministic scoring. Plain Python, no LLM: the same data always gives the same scores.

The recipe (DESIGN.md section 3), in four steps:
  1. Metrics      - raw numbers per airport, e.g. "passengers per gate" (compute_metrics)
  2. 0-100 scores - each metric becomes "the % of airports this airport beats" (percentile_score)
  3. Two scores   - terminal score (weighted average) and airside score (NAS delays)
  4. Opportunity  - terminal score, reduced when the runways are clearly congested (score_airports)

Each step only uses the output of the previous one, so every number in an answer can be traced back.
"""

import pandas as pd

import config
import data_store


# --- Step 1: metrics ---------------------------------------------------------

def compute_metrics(airports: pd.DataFrame, traffic: pd.DataFrame,
                    delays: pd.DataFrame, gates: pd.DataFrame) -> pd.DataFrame:
    """One row per airport with every metric we use or show. Index = airport code."""
    months = sorted(traffic["month"].unique())
    last_12 = months[-12:]
    two_years_earlier = [_shift_month(m, years=-2) for m in last_12]
    pre_covid = [_shift_month(m, years=config.PRE_COVID_YEAR - int(last_12[-1][:4])) for m in last_12]

    now = _sum_over(traffic, last_12)
    before = _sum_over(traffic, two_years_earlier)
    covid_base = _sum_over(traffic, pre_covid)

    m = airports.set_index("airport")[["name", "city", "state", "hub_type", "hub_label"]].copy()
    m["passengers"] = now["passengers"]

    # Growth (decision: last 2 years, both % and passengers added)
    m["growth_pct_per_year"] = (now["passengers"] / before["passengers"]) ** 0.5 - 1
    m["passengers_added"] = now["passengers"] - before["passengers"]
    m["growth_vs_pre_covid"] = now["passengers"] / covid_base["passengers"] - 1   # context only

    # How full the planes are
    m["load_factor"] = now["passengers"] / now["seats"]

    # Passengers per gate, compared with airports of the same hub size.
    # 0 gates means "not mapped in OpenStreetMap", not "no gates", so it is treated as unknown.
    m["gates"] = gates.set_index("airport")["gates"].where(lambda g: g > 0)
    m["passengers_per_gate"] = m["passengers"] / m["gates"]
    peer_median = m.groupby("hub_type")["passengers_per_gate"].transform("median")
    m["gate_load_vs_peers"] = m["passengers_per_gate"] / peer_median

    # Delays (decision: only NAS delays are used for the airside score)
    d = delays.groupby("airport")[["flights", "delayed_flights", "nas_delayed_flights", "cancelled_flights"]].sum()
    m["nas_delay_rate"] = d["nas_delayed_flights"] / d["flights"]
    m["delay_rate"] = d["delayed_flights"] / d["flights"]            # context only
    m["cancellation_rate"] = d["cancelled_flights"] / d["flights"]   # context only

    m.attrs["period"] = f"{last_12[0]} to {last_12[-1]}"
    m.attrs["compared_with"] = f"{two_years_earlier[0]} to {two_years_earlier[-1]}"
    return m


# --- Step 2: turn a metric into a 0-100 score --------------------------------

def percentile_score(values: pd.Series) -> pd.Series:
    """0-100 = the share of airports this airport beats. Highest = 100, lowest = 0, missing stays missing."""
    ranks = values.rank(method="average")
    return (ranks - 1) / (values.count() - 1) * 100


# --- Steps 3 and 4: the scores -----------------------------------------------

METRIC_FOR_COMPONENT = {
    "growth_pct": "growth_pct_per_year",
    "passengers_added": "passengers_added",
    "gate_load": "gate_load_vs_peers",
    "load_factor": "load_factor",
}
ALL_INPUTS = list(METRIC_FOR_COMPONENT.values()) + ["nas_delay_rate"]

# The three signs of unmet demand, and the score column each one comes from
UNMET_DEMAND_SIGNALS = {
    "full_planes": "score_load_factor",
    "congested_runways": "airside_score",
    "crowded_gates": "score_gate_load",
}


def score_airports(metrics: pd.DataFrame) -> pd.DataFrame:
    """Adds the component scores, terminal score, airside score, opportunity score, rank, data completeness,
    main bottleneck, recommendation and the capped-growth warning."""
    s = metrics.copy()
    weights = config.TERMINAL_WEIGHTS

    # Component scores (0-100)
    for component, metric in METRIC_FOR_COMPONENT.items():
        s[f"score_{component}"] = percentile_score(s[metric])

    # Terminal score: weighted average. If a metric is missing, its weight goes to the others.
    component_scores = s[[f"score_{c}" for c in weights]]
    weight_row = pd.Series({f"score_{c}": w for c, w in weights.items()})
    available_weight = component_scores.notna().mul(weight_row).sum(axis=1)
    s["terminal_score"] = component_scores.fillna(0).mul(weight_row).sum(axis=1) / available_weight

    # Airside score: NAS delays only (0-100, for display and comparison)
    s["airside_score"] = percentile_score(s["nas_delay_rate"])

    # Opportunity: clearly congested runways reduce the terminal score.
    # The reduction uses the real delay rate compared with the typical airport, not the rank,
    # so an airport that is only a little above typical is not reduced. No airside data = no reduction.
    s["nas_vs_typical"] = s["nas_delay_rate"] / s["nas_delay_rate"].median()
    start, full = config.AIRSIDE_PENALTY_STARTS_AT, config.AIRSIDE_PENALTY_FULL_AT
    how_far = ((s["nas_vs_typical"] - start) / (full - start)).clip(0, 1).fillna(0)
    s["airside_penalty"] = config.AIRSIDE_PENALTY_MAX * how_far
    s["opportunity_score"] = s["terminal_score"] * (1 - s["airside_penalty"])
    s["rank"] = s["opportunity_score"].rank(ascending=False, method="min").astype("Int64")

    # Main bottleneck: terminal, runways, both or neither (decision 5), and what it means for the investment
    s["main_bottleneck"] = [_bottleneck(t, n) for t, n in zip(s["terminal_score"], s["nas_vs_typical"])]
    s["recommendation"] = s["main_bottleneck"].str.split(" ").str[0].map(RECOMMENDATIONS)

    # Warning: very busy gates but slow growth - growth may be held back by the lack of capacity
    s["growth_may_be_capped"] = ((s["score_gate_load"] >= config.CAPPED_GROWTH_MIN_GATE_SCORE)
                                 & (s["score_growth_pct"] <= config.CAPPED_GROWTH_MAX_GROWTH_SCORE))

    # Unmet demand index (question 4): the average of three signs that people want to fly but cannot
    s["unmet_demand_index"] = s[list(UNMET_DEMAND_SIGNALS.values())].mean(axis=1)
    s["unmet_demand_rank"] = s["unmet_demand_index"].rank(ascending=False, method="min").astype("Int64")

    # Data completeness: the share of the five inputs we actually had (not a measure of accuracy)
    s["data_completeness"] = s[ALL_INPUTS].notna().mean(axis=1)
    s["missing_inputs"] = s[ALL_INPUTS].isna().apply(lambda row: [c for c, missing in row.items() if missing], axis=1)
    return s.sort_values("opportunity_score", ascending=False)


def score_all_airports() -> pd.DataFrame:
    """Load the snapshot and score every airport in the universe."""
    metrics = compute_metrics(data_store.load("airports"), data_store.load("monthly_traffic"),
                              data_store.load("delays"), data_store.load("gates"))
    scored = score_airports(metrics)
    scored.attrs = metrics.attrs
    return scored


BOTTLENECKS = {
    "terminal": "The terminal is the bottleneck and the runways have room: a strong case for terminal expansion.",
    "both": "Both the terminal and the runways are under pressure: terminal expansion helps only partly.",
    "runways": "The runways are the bottleneck, not the terminal: terminal expansion would add little.",
    "none": "Neither the terminal nor the runways are under clear pressure today.",
}


# Only "terminal" airports are called strong candidates for terminal expansion. A ranking always has a
# top 10, so being high in a group is not enough on its own.
RECOMMENDATIONS = {
    "terminal": "strong candidate",
    "both": "partial case: runways limit the benefit",
    "runways": "not a terminal case: the runways are the constraint",
    "none": "no clear case today",
}


def _bottleneck(terminal_score: float, nas_vs_typical: float) -> str:
    terminal_pressure = terminal_score >= config.TERMINAL_PRESSURE_HIGH_AT
    if pd.isna(nas_vs_typical):
        return ("terminal" if terminal_pressure else "none") + " (runways unknown: no delay data)"
    runways_congested = nas_vs_typical >= config.AIRSIDE_PENALTY_STARTS_AT
    if terminal_pressure:
        return "both" if runways_congested else "terminal"
    return "runways" if runways_congested else "none"


# --- Long-haul share (question 3) --------------------------------------------

PASSENGER_SERVICE = ["scheduled passenger", "charter passenger"]


def long_haul_share(routes: pd.DataFrame, airport: str, min_miles: int = config.LONG_HAUL_MIN_MILES) -> dict:
    """Share of departing passenger flights (and of passengers) that fly at least `min_miles`.

    Both are returned because they tell different stories: many short flights on small planes
    make the share of flights much lower than the share of passengers.
    """
    flights = routes[(routes["airport"] == airport) & (routes["aircraft_config"] == "passenger")
                     & routes["service_class"].isin(PASSENGER_SERVICE) & (routes["passengers"] > 0)]
    if flights.empty:
        return {"airport": airport, "error": "no passenger route data for this airport"}

    long_haul = flights[flights["distance_miles"] >= min_miles]
    top = (long_haul.groupby(["destination", "distance_miles"], as_index=False)["passengers"].sum()
                    .sort_values("passengers", ascending=False).head(5))
    return {
        "airport": airport,
        "year": int(flights["year"].iloc[0]),
        "min_miles": min_miles,
        "share_of_flights": long_haul["departures"].sum() / flights["departures"].sum(),
        "share_of_passengers": long_haul["passengers"].sum() / flights["passengers"].sum(),
        "long_haul_flights": int(long_haul["departures"].sum()),
        "all_flights": int(flights["departures"].sum()),
        "long_haul_passengers": int(long_haul["passengers"].sum()),
        "all_passengers": int(flights["passengers"].sum()),
        "top_long_haul_destinations": top.to_dict("records"),
    }


# --- Unmet demand (question 4) -----------------------------------------------

def unmet_demand(scored: pd.DataFrame, routes: pd.DataFrame, airport: str) -> dict:
    """Unmet demand for one airport: a 0-100 index, the signs behind it, and an estimated seat shortfall.

    The shortfall answers: how many more seats would bring this airport's planes down to a normal
    load factor? It only sees people who already fly, so real unmet demand is probably higher.
    """
    row = scored.loc[airport]
    signals = {name: {"score": _round(row[column])} for name, column in UNMET_DEMAND_SIGNALS.items()}
    signals["full_planes"]["load_factor"] = _round(row["load_factor"], 3)
    signals["congested_runways"]["nas_delay_rate"] = _round(row["nas_delay_rate"], 3)
    signals["congested_runways"]["times_typical_airport"] = _round(row["nas_vs_typical"], 1)
    signals["crowded_gates"]["times_typical_same_size_airport"] = _round(row["gate_load_vs_peers"], 2)
    strongest_first = sorted(signals, key=lambda name: -(signals[name]["score"] or -1))

    # Seat shortfall range: from the target load factor down to the typical airport's
    seats = row["passengers"] / row["load_factor"]
    targets = sorted({config.UNMET_DEMAND_TARGET_LOAD_FACTOR, scored["load_factor"].median()}, reverse=True)
    shortfall = [max(0.0, row["passengers"] / target - seats) for target in targets]

    passenger_flights = routes[(routes["airport"] == airport) & (routes["aircraft_config"] == "passenger")]
    seats_per_flight = passenger_flights["seats"].sum() / passenger_flights["departures"].sum()

    return {
        "airport": airport,
        "unmet_demand_index": _round(row["unmet_demand_index"]),
        "rank": int(row["unmet_demand_rank"]),
        "out_of": int(scored["unmet_demand_index"].notna().sum()),
        "signals_strongest_first": [{"sign": name, **signals[name]} for name in strongest_first],
        "seat_shortfall_per_year": {"low": round(shortfall[0]), "high": round(shortfall[1]),
                                    "target_load_factors": [_round(t, 3) for t in targets]},
        "extra_flights_per_year": {"low": round(shortfall[0] / seats_per_flight),
                                   "high": round(shortfall[1] / seats_per_flight),
                                   "average_seats_per_flight": round(seats_per_flight)},
        "caveat": "Only counts people who already fly; people who gave up on flying are not in any data, "
                  "so real unmet demand is probably higher.",
    }


def _round(value, digits: int = 0):
    return None if pd.isna(value) else round(float(value), digits)


# --- Helpers -----------------------------------------------------------------

def _shift_month(month: str, years: int) -> str:
    return f"{int(month[:4]) + years}{month[4:]}"


def _sum_over(traffic: pd.DataFrame, months: list[str]) -> pd.DataFrame:
    """Total passengers and seats per airport over the given months (NaN if the airport has no data then)."""
    totals = traffic[traffic["month"].isin(months)].groupby("airport")[["passengers", "seats"]].sum()
    return totals.where(totals > 0)
