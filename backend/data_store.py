"""The local snapshot: saves data from the public sources and loads it back.

Every dataset is one CSV file in backend/snapshot/, and metadata.json records
when each file was fetched, from where, and which period it covers.

load("delays") gives you the data. If the file is missing or older than its
allowed age (config.MAX_AGE_DAYS), it is refreshed from the source first.
If the refresh fails and an old file exists, the old file is used and marked stale.
"""

import json
import logging
from datetime import datetime, timezone

import pandas as pd

import config
from data_sources import bts, faa, openstreetmap, ourairports

log = logging.getLogger(__name__)

METADATA_FILE = config.SNAPSHOT_DIR / "metadata.json"


# --- How each dataset is built -----------------------------------------------

def _build_airports() -> pd.DataFrame:
    """The airport universe (DESIGN.md section 2): FAA Large/Medium/Small hubs, with location and runways.

    The "airport" column is the IATA code, because that is what BTS (all traffic and delay data) uses.
    """
    enplanements = faa.fetch_enplanements(config.FAA_ENPLANEMENTS_YEAR)
    hubs = enplanements[enplanements["hub_type"].isin(config.INCLUDED_HUB_TYPES)].copy()
    hubs["hub_label"] = hubs["hub_type"].map(config.INCLUDED_HUB_TYPES)
    locations = ourairports.fetch_locations_and_runways(hubs["faa_code"].tolist())

    df = hubs.merge(locations, on="faa_code", how="left")
    df.insert(0, "airport", df["iata_code"].fillna(df["faa_code"]))
    return df.drop(columns="iata_code")


def _airport_codes() -> list[str]:
    return load("airports")["airport"].tolist()


DATASETS = {
    "airports": {
        "build": _build_airports,
        "source": f"FAA CY{config.FAA_ENPLANEMENTS_YEAR} commercial service enplanements + OurAirports",
    },
    "monthly_traffic": {
        "build": lambda: bts.fetch_monthly_traffic(_airport_codes(), config.TRAFFIC_FIRST_YEAR),
        "source": "BTS T-100 Segment Summary By Origin Airport (Socrata API)",
    },
    "routes": {
        "build": lambda: bts.fetch_routes(config.ROUTES_YEAR, _airport_codes(), config.RENAMED_AIRPORT_CODES),
        "source": f"BTS T-100 Segment, All Carriers, {config.ROUTES_YEAR} (TranStats)",
    },
    "delays": {
        "build": lambda: bts.fetch_delays(config.DELAY_MONTHS, _airport_codes(), config.RENAMED_AIRPORT_CODES),
        "source": "BTS Airline On-Time Statistics and Delay Causes (TranStats)",
    },
    "gates": {
        "build": lambda: openstreetmap.fetch_gate_counts(load("airports")),
        "source": "OpenStreetMap (aeroway=gate)",
    },
}

_memory_cache: dict[str, pd.DataFrame] = {}


# --- Public functions --------------------------------------------------------

def load(name: str) -> pd.DataFrame:
    """The dataset as a table. Refreshes it first if it is missing or too old."""
    path = _path(name)
    if not path.exists() or _age_days(name) > config.MAX_AGE_DAYS[name]:
        try:
            refresh(name)
        except Exception as error:
            if not path.exists():
                raise
            log.warning("Refreshing %s failed (%s). Using the existing, stale file.", name, error)
            _set_metadata(name, stale=True)

    if name not in _memory_cache:
        _memory_cache[name] = pd.read_csv(path)
    return _memory_cache[name]


def refresh(name: str) -> None:
    """Fetch the dataset from its public source and save it to the snapshot."""
    log.info("Refreshing %s from %s ...", name, DATASETS[name]["source"])
    df = DATASETS[name]["build"]()

    config.SNAPSHOT_DIR.mkdir(exist_ok=True)
    df.to_csv(_path(name), index=False)
    _memory_cache.pop(name, None)
    _set_metadata(name, fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  source=DATASETS[name]["source"], rows=len(df), period=_period_covered(df), stale=False)
    log.info("Saved %s: %d rows", name, len(df))


def refresh_all() -> None:
    """Refresh every dataset. Airports first, because the others need its list of airport codes."""
    for name in DATASETS:
        refresh(name)


def snapshot_info() -> dict:
    """When each dataset was fetched, from where, and which period it covers (for answers and /health)."""
    return _read_metadata()


# --- Helpers -----------------------------------------------------------------

def _path(name: str):
    return config.SNAPSHOT_DIR / f"{name}.csv"


def _age_days(name: str) -> float:
    fetched_at = _read_metadata().get(name, {}).get("fetched_at")
    if not fetched_at:
        return float("inf")
    return (datetime.now(timezone.utc) - datetime.fromisoformat(fetched_at)).total_seconds() / 86400


def _period_covered(df: pd.DataFrame) -> str | None:
    if "month" in df.columns:
        return f"{df['month'].min()} to {df['month'].max()}"
    if "year" in df.columns:
        return str(df["year"].iloc[0])
    if "enplanements_year" in df.columns:
        return f"CY{df['enplanements_year'].iloc[0]}"
    return None


def _read_metadata() -> dict:
    return json.loads(METADATA_FILE.read_text()) if METADATA_FILE.exists() else {}


def _set_metadata(name: str, **values) -> None:
    metadata = _read_metadata()
    metadata.setdefault(name, {}).update(values)
    METADATA_FILE.write_text(json.dumps(metadata, indent=2))
