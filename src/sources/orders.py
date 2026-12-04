"""Order stream: what customers in AU cities bought, day by day.

synthetic mode backfills a configurable window (BACKFILL_DAYS, default 30) so
the stockout mart has real history on day one, and injects roughly 3% dirty
rows on purpose:

  ~1%  duplicate order_id  (system retry - silver must dedupe)
  ~1%  quantity <= 0       (refunds / data entry error - silver must filter)
  ~1%  null postcode       (incomplete address - silver must quarantine)

The dirt is generated at a known rate so the cleanup can be verified, not
merely hoped for.
"""

from __future__ import annotations

import os
import random
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from . import catalog
from .base import SourceSpec

SPEC = SourceSpec(
    name="orders",
    columns={
        "order_id": "string",
        "order_ts": "timestamp",
        "order_date": "date",
        "sku": "string",
        "quantity": "int",
        "postcode": "string",
        "city": "string",
        "state": "string",
        "channel": "string",
        "unit_price_aud": "float",
        "source_mode": "string",
        "ingested_at": "timestamp",
    },
    primary_key=["order_id"],
    bigquery_table="raw_orders",
)

ROOT_DIR = Path(__file__).resolve().parents[2]

# Melbourne / Sydney / Brisbane / Perth postcode bands.
LOCATIONS = {
    "Melbourne": ("VIC", (3000, 3200)),
    "Sydney": ("NSW", (2000, 2234)),
    "Brisbane": ("QLD", (4000, 4200)),
    "Perth": ("WA", (6000, 6200)),
}

CHANNELS = ["web", "marketplace", "retail"]

ORDERS_PER_DAY = 260


def _dirty(frame: pd.DataFrame, rng: random.Random, rate: float = 0.03) -> pd.DataFrame:
    """Inject dirty rows at a known rate, then shuffle so they aren't clustered."""
    total = int(len(frame) * rate)
    if total == 0:
        return frame

    dupes = int(total / 3)
    bad_qty = int(total / 3)
    null_post = total - dupes - bad_qty

    # Duplicates: copy existing orders, keeping the same order_id.
    dup_idx = rng.sample(range(len(frame)), dupes)
    duplicated = frame.iloc[dup_idx].copy()
    duplicated["ingested_at"] = pd.Timestamp.now(tz="UTC")

    frame = pd.concat([frame, duplicated], ignore_index=True)

    # Invalid quantities: 0 or negative.
    qty_idx = rng.sample(range(len(frame)), bad_qty)
    frame.loc[qty_idx, "quantity"] = [-1 if i % 2 else 0 for i in range(bad_qty)]

    # Missing postcodes.
    post_idx = rng.sample(range(len(frame)), null_post)
    frame.loc[post_idx, "postcode"] = None

    return frame.sample(frac=1, random_state=rng.randint(0, 10_000)).reset_index(drop=True)


def _generate(days: int) -> pd.DataFrame:
    products = catalog.as_records()
    weights = [3 if p["category"] == "homewares" else 2 for p in products]
    ingested = pd.Timestamp.now(tz="UTC")

    rows = []
    today = date.today()
    for offset in range(days, 0, -1):
        day = today - timedelta(days=offset)
        # Seeded per day, not per run: a day's orders stay identical whether the
        # window is 30 days or 2, so re-running never rewrites history.
        day_rng = random.Random(f"orders-{day.isoformat()}")
        for n in range(ORDERS_PER_DAY):
            product = day_rng.choices(products, weights=weights, k=1)[0]
            city = day_rng.choice(list(LOCATIONS))
            state, (low, high) = LOCATIONS[city]

            # Weekend volume is lighter - a small touch that gives the velocity
            # mart a realistic weekly rhythm instead of a flat line.
            if day.weekday() >= 5 and day_rng.random() < 0.35:
                continue

            rows.append(
                {
                    "order_id": f"AU-{day:%Y%m%d}-{n:05d}",
                    "order_ts": pd.Timestamp(day).tz_localize("UTC")
                    + pd.Timedelta(hours=day_rng.randint(0, 23), minutes=day_rng.randint(0, 59)),
                    "order_date": day,
                    "sku": product["sku"],
                    "quantity": day_rng.choices([1, 2, 3, 4], weights=[70, 20, 7, 3], k=1)[0],
                    "postcode": str(day_rng.randint(low, high)),
                    "city": city,
                    "state": state,
                    "channel": day_rng.choices(CHANNELS, weights=[55, 30, 15], k=1)[0],
                    "unit_price_aud": round(
                        product["retail_price_aud"] * day_rng.uniform(0.95, 1.0), 2
                    ),
                    "source_mode": "synthetic",
                    "ingested_at": ingested,
                }
            )

    frame = pd.DataFrame(rows)
    frame["order_ts"] = pd.to_datetime(frame["order_ts"], utc=True)
    return _dirty(frame, random.Random(f"dirty-{today.isoformat()}"))


def _from_csv() -> pd.DataFrame:
    path = ROOT_DIR / "data" / "raw" / "orders.csv"
    frame = pd.read_csv(path)
    frame["order_ts"] = pd.to_datetime(frame["order_ts"], utc=True)
    frame["order_date"] = frame["order_ts"].dt.date
    frame["source_mode"] = "csv"
    frame["ingested_at"] = pd.Timestamp.now(tz="UTC")
    return frame


def fetch(mode: str | None = None, days: int | None = None) -> pd.DataFrame:
    mode = (mode or os.getenv("DATA_SOURCE_MODE", "synthetic")).lower()
    if mode == "csv":
        return _from_csv()
    return _generate(int(days or os.getenv("BACKFILL_DAYS", "30")))
