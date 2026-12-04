"""Bronze storage: date-partitioned Parquet, locally and/or on S3.

STORAGE_MODE=local | s3 | both. Same partition layout either way, so switching
backends never changes how dbt or the loader addresses the data.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import List

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parents[1]
LOCAL_BRONZE = ROOT_DIR / "data" / "bronze"


def _partition_key(source: str, run_date: str) -> str:
    return f"bronze/{source}/date={run_date}/data.parquet"


def _write_local(frame: pd.DataFrame, source: str, run_date: str) -> str:
    target = LOCAL_BRONZE / source / f"date={run_date}"
    target.mkdir(parents=True, exist_ok=True)
    path = target / "data.parquet"
    frame.to_parquet(path, index=False)
    return str(path)


def _write_s3(frame: pd.DataFrame, source: str, run_date: str) -> str:
    import boto3

    bucket = os.environ["AWS_BUCKET_NAME"]
    region = os.getenv("AWS_REGION", "ap-southeast-2")
    key = _partition_key(source, run_date)

    client = boto3.client("s3", region_name=region)
    client.put_object(
        Bucket=bucket,
        Key=key,
        Body=frame.to_parquet(index=False),
        ContentType="application/vnd.apache.parquet",
    )
    return f"s3://{bucket}/{key}"


def write_bronze(frame: pd.DataFrame, source: str, run_date: str) -> List[str]:
    """Persist one source's snapshot. Returns the locations written."""
    mode = os.getenv("STORAGE_MODE", "both").lower()
    if mode not in {"local", "s3", "both"}:
        raise ValueError(f"STORAGE_MODE must be local|s3|both, got {mode!r}")

    written: List[str] = []
    if mode in {"local", "both"}:
        written.append(_write_local(frame, source, run_date))
    if mode in {"s3", "both"}:
        written.append(_write_s3(frame, source, run_date))
    return written
