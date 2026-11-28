"""Checks that the downloaded data is complete and that independent sources agree with each other.

These run on the real snapshot (backend/snapshot/), so run them after every refresh:
    .venv/bin/python -m pytest tests/test_data_quality.py

If the snapshot is missing, the tests are skipped.
"""

import pandas as pd
import pytest

import config

SNAPSHOT_FILES = ["airports", "monthly_traffic", "routes", "delays", "gates"]
pytestmark = pytest.mark.skipif(
    not all((config.SNAPSHOT_DIR / f"{name}.csv").exists() for name in SNAPSHOT_FILES),
    reason="No snapshot yet - run refresh_data.py first")

# Known, documented gaps (DESIGN.md section 5). A new gap makes the test fail, so it gets noticed.
NO_DELAY_DATA = {"HVN"}                                  # its airline does not report delays to BTS
NO_GATES_IN_OPENSTREETMAP = {"FAT", "AVL", "STT", "FCA", "MFR"}


@pytest.fixture(scope="module")
def data() -> dict[str, pd.DataFrame]:
    return {name: pd.read_csv(config.SNAPSHOT_DIR / f"{name}.csv") for name in SNAPSHOT_FILES}


def test_the_universe_has_the_faa_hub_counts(data):
    counts = data["airports"]["hub_type"].value_counts().to_dict()
    assert counts == {"L": 30, "M": 35, "S": 79}   # FAA CY2025: 30 Large, 35 Medium, 79 Small hubs


def test_every_airport_has_location_traffic_and_routes(data):
    codes = set(data["airports"]["airport"])
    assert data["airports"]["latitude"].notna().all()
    assert set(data["monthly_traffic"]["airport"]) == codes
    assert set(data["routes"]["airport"]) == codes


def test_delay_and_gate_gaps_are_only_the_known_ones(data):
    codes = set(data["airports"]["airport"])
    assert codes - set(data["delays"]["airport"]) == NO_DELAY_DATA
    gates = data["gates"].set_index("airport")["gates"]
    assert set(gates[gates.fillna(0) == 0].index) == NO_GATES_IN_OPENSTREETMAP


def test_two_bts_sources_agree_exactly(data):
    """Passengers per airport for the routes year: the Socrata API and the route-level download must match."""
    year = str(config.ROUTES_YEAR)
    traffic = data["monthly_traffic"]
    from_api = traffic[traffic["month"].str.startswith(year)].groupby("airport")["passengers"].sum()
    from_routes = data["routes"].groupby("airport")["passengers"].sum()
    difference = (from_routes / from_api - 1).abs()
    assert difference.max() < 0.001, difference.sort_values().tail()


def test_faa_and_bts_passenger_counts_are_close(data):
    """FAA enplanements and BTS departing passengers measure almost the same thing; they should be within 5%."""
    year = str(config.FAA_ENPLANEMENTS_YEAR)
    traffic = data["monthly_traffic"]
    bts = traffic[traffic["month"].str.startswith(year)].groupby("airport")["passengers"].sum()
    faa = data["airports"].set_index("airport")["enplanements"]
    difference = (faa / bts - 1).abs()
    assert difference.max() < 0.05, difference.sort_values().tail()


def test_values_are_in_sensible_ranges(data):
    traffic = data["monthly_traffic"]
    last_12 = traffic[traffic["month"].isin(sorted(traffic["month"].unique())[-12:])]
    totals = last_12.groupby("airport")[["passengers", "seats"]].sum()
    load_factor = totals["passengers"] / totals["seats"]
    assert load_factor.between(0.5, 1.0).all()

    delays = data["delays"].groupby("airport")[["flights", "nas_delayed_flights", "delayed_flights"]].sum()
    assert (delays["nas_delayed_flights"] <= delays["delayed_flights"]).all()
    assert (delays["nas_delayed_flights"] / delays["flights"]).between(0, 0.5).all()

    routes = data["routes"]
    assert (routes[["departures", "seats", "passengers"]] >= 0).all().all()
    assert routes["distance_miles"].max() < 11_000   # no flight from the US is longer than this


def test_snapshot_is_recent_enough(data):
    """The latest month of traffic should be no more than 6 months behind the download date."""
    latest = pd.Period(data["monthly_traffic"]["month"].max(), freq="M")
    assert (pd.Timestamp.now().to_period("M") - latest).n <= 6
