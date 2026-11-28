"""Download fresh data from all public sources into backend/snapshot/.

Run it once before first use, and before a demo:
    python refresh_data.py                  # everything
    python refresh_data.py --only delays    # one dataset
"""

import argparse
import logging

import data_store

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--only", choices=list(data_store.DATASETS), help="refresh a single dataset")
args = parser.parse_args()

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
logging.getLogger("httpx").setLevel(logging.WARNING)   # do not print every single request

if args.only:
    data_store.refresh(args.only)
else:
    data_store.refresh_all()

for name, info in data_store.snapshot_info().items():
    print(f"{name:16} {info.get('rows', '?'):>7} rows   period: {info.get('period')}   fetched: {info.get('fetched_at')}")
