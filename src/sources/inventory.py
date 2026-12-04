"""Inventory snapshot: how many units of each SKU are on hand today.

synthetic mode generates a plausible stock position per SKU, deliberately
giving a handful of SKUs low cover so the stockout mart has something to flag.
csv mode reads an export from the warehouse system - same schema, no code change.
"""

from __future__ import annotations

import os
import random
from datetime import date
from pathlib import Path

import pandas as pd

from . import catalog
from .base import SourceSpec

SPEC = SourceSpec(
    name="inventory",
    columns={
        "snapshot_date": "date",
        "sku": "string",
        "product_name": "string",
        "category": "string",
        "supplier_unit_cost_cny": "float",
        "retail_price_aud": "float",
        "units_on_hand": "int",
        "reorder_point": "int",
        "source_mode": "string",
        "ingested_at": "timestamp",
    },
    primary_key=["snapshot_date", "sku"],
    bigquery_table="raw_inventory",
)

ROOT_DIR = Path(__file__).resolve().parents[2]

# Always understocked, so the stockout report has real cases on day one.
LOW_STOCK_SKUS = {"HMW-003", "APP-001", "ELE-005"}


def _generate(snapshot_date: date) -> pd.DataFrame:
    # Seeded by the date so re-running the same day reproduces identical rows.
    rng = random.Random(f"inventory-{snapshot_date.isoformat()}")
    ingested = pd.Timestamp.now(tz="UTC")

    rows = []
    for product in catalog.as_records():
        reorder = product["reorder_point"]
        # Reorder point is roughly 2-3 days of sales, so healthy stock sits at
        # 4-12x that (10-35 days of cover).
        #
        # A fixed handful of SKUs is always drawn low - a real shop always has
        # two or three lines running short - plus a small random chance for the
        # rest. Relying on the random draw alone left every SKU healthy, which
        # makes the stockout mart untestable.
        if product["sku"] in LOW_STOCK_SKUS or rng.random() < 0.10:
            units = rng.randint(0, max(1, reorder - 1))
        else:
            units = rng.randint(reorder * 4, reorder * 12)

        rows.append(
            {
                **product,
                "snapshot_date": snapshot_date,
                "units_on_hand": units,
                "source_mode": "synthetic",
                "ingested_at": ingested,
            }
        )
    return pd.DataFrame(rows)


def _from_csv() -> pd.DataFrame:
    path = ROOT_DIR / "data" / "raw" / "inventory.csv"
    frame = pd.read_csv(path)
    frame["source_mode"] = "csv"
    frame["ingested_at"] = pd.Timestamp.now(tz="UTC")
    return frame


def fetch(mode: str | None = None, snapshot_date: date | None = None) -> pd.DataFrame:
    mode = (mode or os.getenv("DATA_SOURCE_MODE", "synthetic")).lower()
    if mode == "csv":
        return _from_csv()
    return _generate(snapshot_date or date.today())
