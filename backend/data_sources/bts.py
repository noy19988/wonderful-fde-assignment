"""BTS (Bureau of Transportation Statistics): passengers, seats, routes and delays.

Three datasets, three access methods:
  1. Monthly traffic per airport  -> Socrata API (a real query API, JSON)
  2. Route-level traffic          -> TranStats download form (returns a ZIP)
  3. Delays by cause              -> TranStats download form (returns a ZIP)
"""

import io
import re
import zipfile

import pandas as pd

from data_sources.http_client import HttpClient

# --- 1. Monthly traffic per airport (Socrata API) ----------------------------

SOCRATA_MONTHLY_TRAFFIC_URL = "https://data.bts.gov/resource/r495-tyji.json"  # "T100 Segment Summary By Origin Airport"


def fetch_monthly_traffic(airport_codes: list[str], first_year: int) -> pd.DataFrame:
    """Passengers, seats and departures per airport per month (departing flights only).

    Note: departures include cargo flights. Passengers and seats come only from passenger flights.
    """
    codes = ",".join(f"'{code}'" for code in airport_codes)
    params = {
        "$select": "origin_airport_code, reporting_month, total_departures, total_passengers, total_seats",
        "$where": f"origin_airport_code in ({codes}) AND reporting_month >= '{first_year}-01-01'",
        "$order": "origin_airport_code, reporting_month",
        "$limit": 100_000,
    }
    rows = HttpClient().get(SOCRATA_MONTHLY_TRAFFIC_URL, params=params).json()

    df = pd.DataFrame(rows).rename(columns={
        "origin_airport_code": "airport",
        "total_departures": "departures",
        "total_passengers": "passengers",
        "total_seats": "seats",
    })
    df["month"] = pd.to_datetime(df["reporting_month"]).dt.strftime("%Y-%m")
    for column in ["departures", "passengers", "seats"]:
        df[column] = pd.to_numeric(df[column]).fillna(0).astype(int)
    return df[["airport", "month", "departures", "passengers", "seats"]]


# --- 2. Route-level traffic (TranStats "T-100 Segment, All Carriers") ---------

ROUTES_FORM_URL = "https://www.transtats.bts.gov/DL_SelectFields.aspx?gnoyr_VQ=FMG&QO_fu146_anzr=Nv4%20Pn44vr45"
ROUTE_FIELDS = ["ORIGIN", "DEST", "DEST_COUNTRY", "DISTANCE", "AIRCRAFT_CONFIG", "CLASS",
                "DEPARTURES_PERFORMED", "SEATS", "PASSENGERS"]

# Meaning of the codes, from the BTS documentation
AIRCRAFT_CONFIG = {1: "passenger", 2: "freight", 3: "combi", 4: "seaplane"}
SERVICE_CLASS = {"F": "scheduled passenger", "G": "scheduled all-cargo",
                 "L": "charter passenger", "P": "charter all-cargo"}


def fetch_routes(year: int, airport_codes: list[str], renamed_codes: dict[str, str]) -> pd.DataFrame:
    """One row per route (origin -> destination), summed over the whole year.

    renamed_codes: old airport code -> current code, for airports whose code changed.
    """
    client = HttpClient()
    page = client.get(ROUTES_FORM_URL).text
    form = _aspnet_hidden_fields(page)
    form.update({"cboGeography": "All", "cboYear": str(year), "cboPeriod": "All",
                 "chkDownloadZip": "on", "btnDownload": "Download"})
    form.update({field: "on" for field in ROUTE_FIELDS})

    zip_bytes = client.post(ROUTES_FORM_URL, data=form).content
    df = _read_csv_from_zip(zip_bytes)
    df[["ORIGIN", "DEST"]] = df[["ORIGIN", "DEST"]].replace(renamed_codes)
    df = df[df["ORIGIN"].isin(airport_codes)]

    routes = (df.groupby(["ORIGIN", "DEST", "DEST_COUNTRY", "AIRCRAFT_CONFIG", "CLASS"], as_index=False)
                .agg(distance_miles=("DISTANCE", "max"),
                     departures=("DEPARTURES_PERFORMED", "sum"),
                     seats=("SEATS", "sum"),
                     passengers=("PASSENGERS", "sum")))
    routes = routes.rename(columns={"ORIGIN": "airport", "DEST": "destination", "DEST_COUNTRY": "destination_country",
                                    "AIRCRAFT_CONFIG": "aircraft_config", "CLASS": "service_class"})
    routes["aircraft_config"] = routes["aircraft_config"].map(AIRCRAFT_CONFIG).fillna("other")
    routes["service_class"] = routes["service_class"].map(SERVICE_CLASS).fillna("other")
    routes["year"] = year
    return routes


# --- 3. Delays by cause (TranStats "Airline On-Time Statistics and Delay Causes") ---

DELAYS_PAGE_URL = "https://www.transtats.bts.gov/OT_Delay/OT_DelayCause1.asp?20=E"
DELAYS_DOWNLOAD_BASE = "https://www.transtats.bts.gov/OT_Delay/"
DELAY_COLUMNS = {
    "arr_flights": "flights",
    "arr_del15": "delayed_flights",          # arrived 15+ minutes late
    "nas_ct": "nas_delayed_flights",          # National Aviation System: congestion, ATC, non-extreme weather
    "weather_ct": "weather_delayed_flights",  # extreme weather only
    "carrier_ct": "carrier_delayed_flights",
    "late_aircraft_ct": "late_aircraft_delayed_flights",
    "arr_cancelled": "cancelled_flights",
}


def fetch_delays(months: int, airport_codes: list[str], renamed_codes: dict[str, str]) -> pd.DataFrame:
    """Delay counts per airport per month, for the most recent `months` months (all carriers summed).

    renamed_codes: old airport code -> current code, for airports whose code changed.
    """
    client = HttpClient()
    page = client.get(DELAYS_PAGE_URL).text

    # The form identifies each month by a number: year * 12 + month (e.g. Sep 2026 = 24321).
    latest = int(re.search(r"NAME='PeriodFrom'.*?VALUE ='(\d+)'", page, re.S).group(1))
    result_page = client.post(DELAYS_PAGE_URL, data={
        "Carrier": "All", "Airport": "All", "PeriodFrom": latest - months + 1, "PeriodTo": latest,
    }).text
    download_link = re.search(r"href='(ot_delaycause1_DL\.aspx\?[^']+)'", result_page).group(1)

    zip_bytes = client.get(DELAYS_DOWNLOAD_BASE + download_link).content
    df = _read_csv_from_zip(zip_bytes)
    df["airport"] = df["airport"].replace(renamed_codes)
    df = df[df["airport"].isin(airport_codes)]
    df["month"] = df["year"].astype(str) + "-" + df["month"].astype(int).map("{:02d}".format)

    delays = df.groupby(["airport", "month"], as_index=False)[list(DELAY_COLUMNS)].sum()
    delays = delays.rename(columns=DELAY_COLUMNS)
    count_columns = list(DELAY_COLUMNS.values())
    delays[count_columns] = delays[count_columns].round().astype(int)
    return delays


# --- Helpers -----------------------------------------------------------------

def _aspnet_hidden_fields(html: str) -> dict:
    """ASP.NET forms need their hidden state fields sent back with the request."""
    fields = {}
    for name in ["__EVENTTARGET", "__EVENTARGUMENT", "__LASTFOCUS", "__VIEWSTATE",
                 "__VIEWSTATEGENERATOR", "__EVENTVALIDATION"]:
        match = re.search(rf'name="{name}"[^>]*value="([^"]*)"', html)
        fields[name] = match.group(1) if match else ""
    return fields


def _read_csv_from_zip(zip_bytes: bytes) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
        csv_name = next(name for name in archive.namelist()
                        if name.lower().endswith(".csv") and "documentation" not in name.lower())
        with archive.open(csv_name) as file:
            return pd.read_csv(file, encoding="utf-8-sig", low_memory=False)
