"""AUD -> CNY reference rates.

The only adapter that hits a live API today. open.er-api.com is free, needs no
key, and publishes one reference rate per day (updated ~00:00 UTC), which is
exactly the grain the margin model needs.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import requests

from .base import SourceSpec

ENDPOINT = "https://open.er-api.com/v6/latest/{base}"

SPEC = SourceSpec(
    name="fx_rates",
    columns={
        "rate_date": "date",
        "base_currency": "string",
        "quote_currency": "string",
        "rate": "float",
        "provider": "string",
        "ingested_at": "timestamp",
    },
    primary_key=["rate_date", "base_currency", "quote_currency"],
    bigquery_table="raw_fx_rates",
)


def fetch(base: str = "AUD", quote: str = "CNY", timeout: int = 30) -> pd.DataFrame:
    response = requests.get(ENDPOINT.format(base=base), timeout=timeout)
    response.raise_for_status()
    payload = response.json()

    if payload.get("result") != "success":
        raise RuntimeError(f"FX provider returned {payload.get('result')!r}")

    quote = quote.upper()
    if quote not in payload.get("rates", {}):
        raise RuntimeError(f"{quote} missing from provider response")

    # time_last_update_unix is the provider's own publish time, not our clock -
    # so re-running later the same day overwrites the same partition.
    published = datetime.fromtimestamp(
        payload["time_last_update_unix"], tz=timezone.utc
    )

    return pd.DataFrame(
        [
            {
                "rate_date": published.date(),
                "base_currency": payload.get("base_code", base).upper(),
                "quote_currency": quote,
                "rate": float(payload["rates"][quote]),
                "provider": "open.er-api.com",
                "ingested_at": pd.Timestamp.now(tz="UTC"),
            }
        ]
    )
