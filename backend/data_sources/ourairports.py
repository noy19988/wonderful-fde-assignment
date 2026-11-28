"""OurAirports: location, runways and IATA code of every airport (public CSV files)."""

import io

import pandas as pd

from data_sources.http_client import HttpClient

AIRPORTS_URL = "https://davidmegginson.github.io/ourairports-data/airports.csv"
RUNWAYS_URL = "https://davidmegginson.github.io/ourairports-data/runways.csv"
US_AND_TERRITORIES = ["US", "PR", "GU", "VI", "AS", "MP"]


def fetch_locations_and_runways(faa_codes: list[str]) -> pd.DataFrame:
    """One row per airport: FAA code, IATA code, latitude, longitude, open runways, longest runway.

    Airports are matched by their FAA code ("local_code" in OurAirports), which also gives us
    the IATA code that BTS uses.
    """
    client = HttpClient()
    airports = pd.read_csv(io.BytesIO(client.get(AIRPORTS_URL).content), low_memory=False)
    runways = pd.read_csv(io.BytesIO(client.get(RUNWAYS_URL).content), low_memory=False)

    airports = airports[airports["iso_country"].isin(US_AND_TERRITORIES) & airports["local_code"].isin(faa_codes)]
    open_runways = runways[runways["closed"] != 1]
    runway_stats = (open_runways.groupby("airport_ident")
                    .agg(open_runways=("id", "count"), longest_runway_ft=("length_ft", "max"))
                    .reset_index())

    df = airports.merge(runway_stats, left_on="ident", right_on="airport_ident", how="left")
    df = df.rename(columns={"local_code": "faa_code", "iata_code": "iata_code",
                            "latitude_deg": "latitude", "longitude_deg": "longitude"})
    df["open_runways"] = df["open_runways"].fillna(0).astype(int)
    return df[["faa_code", "iata_code", "latitude", "longitude", "open_runways", "longest_runway_ft"]]
