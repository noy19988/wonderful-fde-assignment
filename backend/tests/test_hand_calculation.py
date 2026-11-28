"""Recomputes airport scores step by step, without scoring.py, and checks that both give the same numbers.

This is a second, deliberately simple implementation of the method in DESIGN.md section 3.
If scoring.py had a bug, the two would disagree.

To see the steps for SFO printed out:
    .venv/bin/python -m pytest tests/test_hand_calculation.py -s
"""

import pandas as pd
import pytest

import config
import scoring

pytestmark = pytest.mark.skipif(not (config.SNAPSHOT_DIR / "gates.csv").exists(),
                                reason="No snapshot yet - run refresh_data.py first")

AIRPORTS_TO_CHECK = ["SFO", "BOS", "PWM", "HVN", "LAX", "SNA", "ANC"]


def share_beaten(value: float, all_values: pd.Series) -> float:
    """0-100: the share of the other airports this value beats (a tie counts as half)."""
    others = all_values.dropna()
    lower = (others < value).sum()
    ties = (others == value).sum() - 1          # not counting the airport itself
    return (lower + ties / 2) / (len(others) - 1) * 100


def hand_calculation(airport: str) -> tuple[dict, list[str]]:
    snapshot = config.SNAPSHOT_DIR
    airports = pd.read_csv(snapshot / "airports.csv").set_index("airport")
    traffic = pd.read_csv(snapshot / "monthly_traffic.csv")
    delays = pd.read_csv(snapshot / "delays.csv")
    gates = pd.read_csv(snapshot / "gates.csv").set_index("airport")["gates"]
    steps = []

    # Step 1: totals for the last 12 months and the same 12 months two years earlier
    months = sorted(traffic["month"].unique())
    last_12 = months[-12:]
    two_years_earlier = [f"{int(m[:4]) - 2}{m[4:]}" for m in last_12]
    now = traffic[traffic["month"].isin(last_12)].groupby("airport")[["passengers", "seats"]].sum()
    before = traffic[traffic["month"].isin(two_years_earlier)].groupby("airport")["passengers"].sum()

    # Step 2: the four terminal metrics for every airport (needed to know whom each airport beats)
    metrics = pd.DataFrame(index=airports.index)
    metrics["growth_pct"] = (now["passengers"] / before) ** 0.5 - 1
    metrics["passengers_added"] = now["passengers"] - before
    metrics["load_factor"] = now["passengers"] / now["seats"]
    per_gate = now["passengers"] / gates.where(gates > 0)
    hub = airports["hub_type"]
    metrics["gate_load"] = per_gate / per_gate.groupby(hub).transform("median")
    d = delays.groupby("airport")[["flights", "nas_delayed_flights"]].sum()
    nas = d["nas_delayed_flights"] / d["flights"]

    row = metrics.loc[airport]
    steps.append(f"{airport}: {now.loc[airport, 'passengers']:,} passengers in {last_12[0]}..{last_12[-1]}, "
                 f"{before[airport]:,} two years earlier")

    # Step 3: each metric becomes 0-100 = share of airports beaten
    scores = {name: share_beaten(row[name], metrics[name]) for name in config.TERMINAL_WEIGHTS}
    for name, score in scores.items():
        steps.append(f"  {name:17} = {row[name]:.4f} -> beats {score:.1f}% of airports")

    # Step 4: weighted average (only of the metrics we have)
    available = {name: w for name, w in config.TERMINAL_WEIGHTS.items() if pd.notna(row[name])}
    terminal = sum(scores[n] * w for n, w in available.items()) / sum(available.values())
    steps.append(f"  terminal score    = {' + '.join(f'{w:.0%}x{scores[n]:.1f}' for n, w in available.items())}"
                 f" = {terminal:.1f}")

    # Step 5: reduction when NAS delays are clearly above the typical airport
    times_typical = nas.get(airport) / nas.median() if airport in nas.index else None
    if times_typical is None:
        penalty = 0.0
        steps.append("  no delay data -> no reduction")
    else:
        start, full = config.AIRSIDE_PENALTY_STARTS_AT, config.AIRSIDE_PENALTY_FULL_AT
        penalty = config.AIRSIDE_PENALTY_MAX * min(max((times_typical - start) / (full - start), 0), 1)
        steps.append(f"  NAS delays {nas[airport]:.1%} = {times_typical:.2f}x typical -> reduction {penalty:.0%}")
    opportunity = terminal * (1 - penalty)
    steps.append(f"  opportunity score = {terminal:.1f} x (1 - {penalty:.2f}) = {opportunity:.1f}")

    return {"terminal_score": terminal, "airside_penalty": penalty, "opportunity_score": opportunity,
            **{f"score_{n}": s for n, s in scores.items()}}, steps


@pytest.mark.parametrize("airport", AIRPORTS_TO_CHECK)
def test_scoring_matches_the_hand_calculation(airport):
    by_hand, steps = hand_calculation(airport)
    print("\n" + "\n".join(steps))
    by_code = scoring.score_all_airports().loc[airport]
    for field, value in by_hand.items():
        if pd.isna(value):
            assert pd.isna(by_code[field]), field
        else:
            assert by_code[field] == pytest.approx(value, abs=1e-6), field
