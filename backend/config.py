"""All tunable settings in one place.

If you want to change *what* the system does (which airports, which years,
how fresh the data must be), change it here - not inside the code.
"""

from pathlib import Path

# --- Paths -------------------------------------------------------------------

BACKEND_DIR = Path(__file__).resolve().parent
SNAPSHOT_DIR = BACKEND_DIR / "snapshot"

# --- Airport universe (DESIGN.md section 2) ----------------------------------
# FAA hub classification. Nonhub airports are excluded: they are too small
# for a meaningful investment and their percentages are noisy.

INCLUDED_HUB_TYPES = {"L": "Large hub", "M": "Medium hub", "S": "Small hub"}

# --- Regions -----------------------------------------------------------------

REGIONS = {
    "New England": ["ME", "NH", "VT", "MA", "RI", "CT"],
}

# --- Airport code changes ----------------------------------------------------
# Old code -> current code. Older BTS files still use the old code.

RENAMED_AIRPORT_CODES = {
    "PBI": "DJT",   # Palm Beach International (renamed; route and delay files still use PBI)
}

# --- Data periods ------------------------------------------------------------

FAA_ENPLANEMENTS_YEAR = 2025   # latest FAA calendar-year enplanement file
TRAFFIC_FIRST_YEAR = 2018      # monthly traffic from here, so 2019 (pre-COVID) is available
ROUTES_YEAR = 2025             # last complete calendar year of route-level data
DELAY_MONTHS = 12              # how many recent months of delay data to keep

# --- Scoring (DESIGN.md section 3) ------------------------------------------

PRE_COVID_YEAR = 2019   # shown as context only, never part of the score

# Terminal score: how much each metric counts (must add up to 1.0)
TERMINAL_WEIGHTS = {
    "growth_pct": 0.20,         # how fast passengers grow (% per year, last 2 years)
    "passengers_added": 0.20,   # how many passengers were added (last 2 years)
    "gate_load": 0.40,          # passengers per gate, compared with airports of the same size
    "load_factor": 0.20,        # how full the planes are
}

# Congested runways reduce the terminal expansion opportunity.
# Measured against the typical airport (median NAS delay rate), so only clearly congested airports are reduced.
AIRSIDE_PENALTY_STARTS_AT = 1.5   # no reduction until NAS delays are 1.5x the typical airport
AIRSIDE_PENALTY_FULL_AT = 3.0     # full reduction at 3x the typical airport or more
AIRSIDE_PENALTY_MAX = 0.30        # the full reduction: 30% of the score

# Main bottleneck per airport (DESIGN.md section 3.2): where is the pressure - terminal, runways, both or neither?
TERMINAL_PRESSURE_HIGH_AT = 60   # terminal score at or above this = the terminal is under pressure
# Runways count as congested from AIRSIDE_PENALTY_STARTS_AT (1.5x the typical airport's NAS delays)

# Capped growth warning: busy gates but slow growth may mean the airport cannot grow, not that demand is weak
CAPPED_GROWTH_MIN_GATE_SCORE = 80     # gate load beats at least 80% of airports
CAPPED_GROWTH_MAX_GROWTH_SCORE = 50   # ...but growth beats at most half of them

# Long-haul flights (DESIGN.md section 3.3): passenger flights only, by distance
LONG_HAUL_MIN_MILES = 3000   # about 6 hours of flying, a common rule of thumb

# Unmet demand (DESIGN.md section 3.3): how many seats would bring the planes down to a normal load factor.
# The range goes from this value down to the typical (median) airport's load factor.
UNMET_DEMAND_TARGET_LOAD_FACTOR = 0.80

# --- Snapshot freshness (DESIGN.md section 2) -------------------------------
# A dataset older than this is refreshed automatically the next time it is loaded.

MAX_AGE_DAYS = {
    "airports": 30,
    "monthly_traffic": 30,
    "routes": 30,
    "delays": 30,
    "gates": 90,   # gates change rarely, and OpenStreetMap should be queried gently
}

# --- Agent (DESIGN.md section 4) --------------------------------------------

MODEL = "claude-opus-5-5"
EFFORT = "medium"        # how much the model thinks: low / medium / high / xhigh / max
MAX_TOKENS = 16000       # longest single reply
MAX_TOOL_ROUNDS = 10     # safety limit: stop if the model keeps calling tools without answering

# --- Voice input (bonus) -----------------------------------------------------

SPEECH_TO_TEXT_MODEL = "small"   # Whisper model run locally: tiny / base / small / medium (bigger = better, slower)
MAX_AUDIO_MB = 10
