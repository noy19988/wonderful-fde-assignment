"""How much does the ranking change if we change the weights or the runway reduction?

If small changes keep the same airports at the top, the ranking can be trusted.
Run from the backend folder:  .venv/bin/python sensitivity_analysis.py
"""

import pandas as pd

import config
import data_store
import scoring

NEW_ENGLAND = config.REGIONS["New England"]


def score_with(weights=None, **settings) -> pd.DataFrame:
    """Score every airport with changed settings, then put the original settings back."""
    original = {name: getattr(config, name) for name in ["TERMINAL_WEIGHTS", *settings]}
    try:
        if weights:
            config.TERMINAL_WEIGHTS = weights
        for name, value in settings.items():
            setattr(config, name, value)
        metrics = scoring.compute_metrics(data_store.load("airports"), data_store.load("monthly_traffic"),
                                          data_store.load("delays"), data_store.load("gates"))
        return scoring.score_airports(metrics)
    finally:
        for name, value in original.items():
            setattr(config, name, value)


def shift_weight(component: str, points: float) -> dict:
    """Move one weight by `points` and spread the opposite change over the others, so they still add up to 1."""
    weights = dict(config.TERMINAL_WEIGHTS)
    others = [c for c in weights if c != component]
    weights[component] += points
    for c in others:
        weights[c] -= points * config.TERMINAL_WEIGHTS[c] / sum(config.TERMINAL_WEIGHTS[o] for o in others)
    return weights


def compare(baseline: pd.DataFrame, variant: pd.DataFrame) -> dict:
    top_base, top_var = set(baseline.head(10).index), set(variant.head(10).index)
    rank_correlation = baseline["opportunity_score"].rank().corr(variant["opportunity_score"].rank())
    ne_base = baseline[baseline["state"].isin(NEW_ENGLAND)].index.tolist()
    ne_var = variant[variant["state"].isin(NEW_ENGLAND)].index.tolist()
    return {
        "same top 10": f"{len(top_base & top_var)}/10",
        "rank correlation": round(rank_correlation, 3),
        "New England top 2": " ".join(ne_var[:2]) + ("" if ne_var[:2] == ne_base[:2] else " (changed)"),
        "biggest move": _biggest_move(baseline, variant),
    }


def _biggest_move(baseline: pd.DataFrame, variant: pd.DataFrame) -> str:
    moves = (baseline["rank"].astype(int) - variant["rank"].astype(int)).abs()
    airport = moves.idxmax()
    return f"{airport} {int(baseline.loc[airport, 'rank'])}->{int(variant.loc[airport, 'rank'])}"


if __name__ == "__main__":
    baseline = score_with()
    variants = {}
    for component in config.TERMINAL_WEIGHTS:
        for points in (-0.10, +0.10):
            variants[f"{component} {points:+.0%}"] = score_with(weights=shift_weight(component, points))
    variants["runway reduction max 20%"] = score_with(AIRSIDE_PENALTY_MAX=0.20)
    variants["runway reduction max 40%"] = score_with(AIRSIDE_PENALTY_MAX=0.40)
    variants["reduction starts at 1.25x"] = score_with(AIRSIDE_PENALTY_STARTS_AT=1.25)
    variants["reduction starts at 2.0x"] = score_with(AIRSIDE_PENALTY_STARTS_AT=2.0)

    print(f"Baseline top 10: {' '.join(baseline.head(10).index)}")
    print(f"Baseline New England: {' '.join(baseline[baseline['state'].isin(NEW_ENGLAND)].index)}\n")
    table = pd.DataFrame({name: compare(baseline, variant) for name, variant in variants.items()}).T
    print(table.to_string())
