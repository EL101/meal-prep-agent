"""Refresh app/data/bls_prices.json with the latest BLS average prices.

Run from backend/: `uv run python scripts/refresh_bls_prices.py`. Uses the public BLS API
(v2 with BLS_API_KEY set, else v1, which allows 25 requests a day). Prints any series that
didn't come back, so a wrong series id is easy to spot.
"""

import json
import os
import sys
from pathlib import Path

import httpx

DATA = Path(__file__).resolve().parent.parent / "app" / "data" / "bls_prices.json"


def main() -> int:
    table = json.loads(DATA.read_text())
    ids = [item["series_id"] for item in table["items"]]
    key = os.environ.get("BLS_API_KEY")
    url = f"https://api.bls.gov/publicAPI/{'v2' if key else 'v1'}/timeseries/data/"
    body = {"seriesid": ids} | ({"registrationkey": key} if key else {})
    resp = httpx.post(url, json=body, timeout=30)
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("status") != "REQUEST_SUCCEEDED":
        print(payload.get("message"), file=sys.stderr)
        return 1

    latest: dict[str, tuple[str, int]] = {}
    for series in payload["Results"]["series"]:
        points = [p for p in series["data"] if p.get("value") not in (None, "-")]
        if points:
            p = points[0]  # newest first
            month = f"{p['year']}-{p['period'].removeprefix('M')}"
            latest[series["seriesID"]] = (month, round(float(p["value"]) * 100))

    for item in table["items"]:
        found = latest.get(item["series_id"])
        if found is None:
            print(f"no data for {item['key']} ({item['series_id']})", file=sys.stderr)
            continue
        item["unit_price_cents"] = found[1]
    months = sorted({m for m, _ in latest.values()})
    if months:
        table["as_of"] = months[-1]
        table["source"] = "BLS Average Price Data, U.S. city average (area 0000)."
    DATA.write_text(json.dumps(table, indent=2) + "\n")
    print(f"updated {len(latest)} of {len(ids)} items, as of {table['as_of']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
