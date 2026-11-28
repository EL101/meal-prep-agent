"""Fetch the latest BLS prices into the database now, instead of waiting for the next plan.

Run from backend/: `uv run python scripts/refresh_bls_prices.py`. Uses DATABASE_URL and
BLS_API_KEY from the environment or backend/.env, and lists any series BLS returned no data
for, so a wrong series id in app/data/bls_prices.json is easy to spot.
"""

import asyncio
import logging
import sys

from app.config import get_settings
from app.db import SessionLocal
from app.services.price_refresh import PriceFetchError, refresh_prices
from app.services.pricing import bls_items


async def main() -> int:
    async with SessionLocal() as session:
        try:
            saved = await refresh_prices(session, get_settings().bls_api_key)
        except PriceFetchError as e:
            print(e, file=sys.stderr)
            return 1
    print(f"saved {saved} of {len(bls_items())} prices")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    sys.exit(asyncio.run(main()))
