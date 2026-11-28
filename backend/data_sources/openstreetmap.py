"""OpenStreetMap: number of gates and terminal buildings at each airport.

How it works:
  1. Nominatim (OSM search)  -> each airport's bounding box, one request per second (their policy)
  2. Overpass API (OSM's read-only query API) -> count of aeroway=gate inside each box.
     Many airports go in one request, and the answer is just the counts, so it stays light.

Why not the OSM main API: it is meant for editing. Downloading whole airport maps from it
got us rate-limited (HTTP 429) after a few large airports.

Accuracy (checked against other sources, DESIGN.md section 5): within about 10% of other sources where they exist.
Snapshot only, never live: Overpass servers are often busy.
"""

import logging

import pandas as pd

from data_sources.http_client import HttpClient

log = logging.getLogger(__name__)

NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_SERVERS = [   # tried in order; public servers are sometimes overloaded
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
AIRPORTS_PER_OVERPASS_QUERY = 20
OVERPASS_TIMEOUT_SECONDS = 300
FALLBACK_HALF_BOX_DEGREES = 0.02   # about 2 km, used when Nominatim does not find the airport


def fetch_gate_counts(airports: pd.DataFrame) -> pd.DataFrame:
    """Expects columns airport, latitude, longitude. Returns airport, gates, terminals, bbox_source."""
    search_client = HttpClient(min_seconds_between_calls=1.1)
    boxes = {row.airport: _find_bounding_box(search_client, row) for row in airports.itertuples()}

    overpass_client = HttpClient(min_seconds_between_calls=5)
    codes = list(boxes)
    results = []
    for start in range(0, len(codes), AIRPORTS_PER_OVERPASS_QUERY):
        batch = codes[start:start + AIRPORTS_PER_OVERPASS_QUERY]
        counts = _count_in_boxes(overpass_client, [boxes[code][0] for code in batch])
        for code, (gates, terminals) in zip(batch, counts):
            results.append({"airport": code, "gates": gates, "terminals": terminals, "bbox_source": boxes[code][1]})
        log.info("Gates counted for %d of %d airports", len(results), len(codes))
    return pd.DataFrame(results)


def _find_bounding_box(client: HttpClient, airport) -> tuple[tuple[float, float, float, float], str]:
    """Returns ((south, west, north, east), where the box came from)."""
    # The airport codes (iata, faa, icao) are returned in "namedetails", not in "extratags".
    params = {"q": f"{airport.airport} airport", "format": "json", "limit": 5, "namedetails": 1}
    try:
        for place in client.get(NOMINATIM_SEARCH_URL, params=params).json():
            codes = place.get("namedetails") or {}
            if airport.airport in (codes.get("iata"), codes.get("faa")) and place.get("type") == "aerodrome":
                south, north, west, east = map(float, place["boundingbox"])
                return (south, west, north, east), "nominatim"
    except Exception as error:
        log.warning("Nominatim failed for %s: %s", airport.airport, error)

    log.warning("No Nominatim match for %s, using a %s-degree box around its coordinates",
                airport.airport, FALLBACK_HALF_BOX_DEGREES)
    d = FALLBACK_HALF_BOX_DEGREES
    return (airport.latitude - d, airport.longitude - d, airport.latitude + d, airport.longitude + d), "fallback_box"


def _count_in_boxes(client: HttpClient, boxes: list) -> list[tuple[int | None, int | None]]:
    """(gates, terminals) for each box, from one Overpass query. (None, None) for all if every server fails."""
    parts = []
    for south, west, north, east in boxes:
        box = f"{south},{west},{north},{east}"
        parts.append(f'node["aeroway"="gate"]({box});out count;'
                     f'(way["aeroway"="terminal"]({box});relation["aeroway"="terminal"]({box}););out count;')
    query = f"[out:json][timeout:{OVERPASS_TIMEOUT_SECONDS - 30}];" + "".join(parts)

    for server in OVERPASS_SERVERS:
        try:
            response = client.post(server, data={"data": query}, timeout=OVERPASS_TIMEOUT_SECONDS)
            totals = [int(element["tags"]["total"]) for element in response.json()["elements"]]
            return list(zip(totals[0::2], totals[1::2]))
        except Exception as error:
            log.warning("Overpass server %s failed: %s", server, error)
    return [(None, None)] * len(boxes)
