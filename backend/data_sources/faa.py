"""FAA (Federal Aviation Administration): airport list, hub classification, live status.

  1. Enplanements + hub classification -> yearly Excel file on faa.gov (snapshot)
  2. Live airport status               -> NAS Status API, XML (called at question time)
"""

import io
import warnings
import xml.etree.ElementTree as ET

import pandas as pd

from data_sources.http_client import HttpClient

# --- 1. Enplanements and hub classification ----------------------------------

ENPLANEMENTS_URL = ("https://www.faa.gov/airports/planning_capacity/passenger_allcargo_stats/passenger/"
                    "arp-cy{year}-commercial-service-enplanements.xlsx")


def fetch_enplanements(year: int) -> pd.DataFrame:
    """One row per commercial-service airport: FAA code, name, state, hub type, enplanements this year and last.

    Note: the FAA uses its own airport codes, which are usually but not always the IATA codes
    that BTS uses (e.g. Mesa Gateway is IWA at the FAA and AZA at BTS). data_store translates them.
    """
    content = HttpClient().get(ENPLANEMENTS_URL.format(year=year)).content
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")   # openpyxl warns about the file's print header, which we do not need
        df = pd.read_excel(io.BytesIO(content))

    # Column names contain the year ("CY 25 Enplanements"), so find them by pattern.
    this_year = next(c for c in df.columns if c.startswith(f"CY {year % 100}") and "Enplanements" in c)
    last_year = next(c for c in df.columns if c.startswith(f"CY {(year - 1) % 100}") and "Enplanements" in c)

    df = df.rename(columns={
        "Locid": "faa_code", "Airport Name": "name", "City": "city", "ST": "state", "Hub": "hub_type",
        this_year: "enplanements", last_year: "enplanements_previous_year",
    })
    df = df.dropna(subset=["faa_code"])
    df["enplanements_year"] = year
    return df[["faa_code", "name", "city", "state", "hub_type", "enplanements",
               "enplanements_previous_year", "enplanements_year"]]


# --- 2. Live airport status --------------------------------------------------

LIVE_STATUS_URL = "https://nasstatus.faa.gov/api/airport-status-information"


def fetch_live_status() -> dict:
    """Current delays, ground stops and closures for all US airports, straight from the FAA.

    Returns {"updated": "...", "events": [{"airport": "SFO", "type": "Ground Delay Programs", ...}, ...]}
    """
    root = ET.fromstring(HttpClient().get(LIVE_STATUS_URL).content)
    events = []
    for delay_type in root.iter("Delay_type"):
        type_name = delay_type.findtext("Name")
        # Every airport entry, whatever list it sits in, has an <ARPT> child with the airport code.
        for entry in delay_type.iter():
            if entry.find("ARPT") is None:
                continue
            details = {child.tag: (child.text or "").strip() for child in entry if child.tag != "ARPT"}
            events.append({"airport": entry.findtext("ARPT"), "type": type_name, **details})
    return {"updated": root.findtext("Update_Time"), "events": events}
