"""Bronze ingestion: fetch -> validate -> write Parquet -> load BigQuery.

Run one source or all of them:
    python src/ingest_retail.py            # every registered source
    python src/ingest_retail.py fx_rates   # just one, useful while debugging

Idempotency: each source lands in its own dated Parquet partition, and the
BigQuery load targets the table *partition decorator* (table$YYYYMMDD) with
WRITE_TRUNCATE. Re-running the same day replaces that day instead of appending
a second copy - no DML, no duplicates.
"""

from __future__ import annotations

import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from google.cloud import bigquery

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "src"))

import sources  # noqa: E402  registers every adapter on import
from sources.base import get_source, validate_frame  # noqa: E402
from storage import write_bronze  # noqa: E402

PROJECT_ID = None  # filled in main()


def apply_proxy() -> None:
    proxy = os.getenv("PROXY_URL")
    if not proxy:
        return
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        os.environ[name] = proxy


def resolve_credentials() -> None:
    raw = os.environ["GOOGLE_APPLICATION_CREDENTIALS"]
    path = Path(raw)
    if not path.is_absolute():
        path = ROOT_DIR / path
    if not path.exists():
        raise RuntimeError(f"Service account key not found at {path}")
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(path)


PARTITION_COLUMNS = {
    "fx_rates": "rate_date",
    "inventory": "snapshot_date",
    "orders": "order_date",
}


def partition_column(spec) -> str | None:
    """Which DATE column defines this source's partition.

    Explicit rather than inferred: BigQuery needs a real DATE column, and the
    source's business date is not always today's date.
    """
    return PARTITION_COLUMNS.get(spec.name)


BQ_TYPES = {
    "string": "STRING",
    "float": "FLOAT64",
    "int": "INT64",
    "date": "DATE",
    "timestamp": "TIMESTAMP",
    "bool": "BOOL",
}


def bq_schema(spec) -> list[bigquery.SchemaField]:
    """Translate the declared schema into BigQuery types.

    Driven by the SourceSpec, not by pandas dtypes: a `date` column is stored
    as Python date objects (dtype=object), which is indistinguishable from a
    string by inspection alone.
    """
    return [
        bigquery.SchemaField(column, BQ_TYPES[family])
        for column, family in spec.columns.items()
    ]


def ensure_partitioned_table(
    client: bigquery.Client, table_id: str, schema: list[bigquery.SchemaField], date_column: str
) -> None:
    """Create the table once, partitioned by day. No-op if it already exists."""
    try:
        client.get_table(table_id)
        return
    except Exception:
        table = bigquery.Table(table_id, schema=schema)
        table.time_partitioning = bigquery.TimePartitioning(
            type_=bigquery.TimePartitioningType.DAY, field=date_column
        )
        client.create_table(table, exists_ok=True)


def load_partitioned(frame: pd.DataFrame, spec, date_column: str, run_date: date) -> int:
    """Write one day's rows, replacing that partition if it already exists."""
    client = bigquery.Client(project=PROJECT_ID)
    table_id = f"{PROJECT_ID}.retail_raw.{spec.bigquery_table}"
    schema = bq_schema(spec)

    ensure_partitioned_table(client, table_id, schema, date_column)

    job_config = bigquery.LoadJobConfig(
        schema=schema,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
        time_partitioning=bigquery.TimePartitioning(
            type_=bigquery.TimePartitioningType.DAY, field=date_column
        ),
    )
    decorated = f"{table_id}${run_date.strftime('%Y%m%d')}"

    client.load_table_from_dataframe(frame, decorated, job_config=job_config).result()
    return len(frame)


def load_append(frame: pd.DataFrame, spec) -> int:
    client = bigquery.Client(project=PROJECT_ID)
    job_config = bigquery.LoadJobConfig(
        schema=bq_schema(spec),
        write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
    )
    client.load_table_from_dataframe(
        frame, f"{PROJECT_ID}.retail_raw.{spec.bigquery_table}", job_config=job_config
    ).result()
    return len(frame)


def ingest(name: str) -> None:
    spec, fetch = get_source(name)

    print(f"[{name}] fetching")
    frame = validate_frame(fetch(), spec)
    print(f"[{name}] validated {len(frame):,} row(s), {len(spec.columns)} columns")

    column = partition_column(spec)
    if column is None:
        for location in write_bronze(frame, name, datetime.now(timezone.utc).date().isoformat()):
            print(f"[{name}] bronze -> {location}")
        print(f"[{name}] warehouse -> retail_raw.{spec.bigquery_table} ({load_append(frame, spec):,} rows)")
        return

    # One partition per business date, so a 30-day backfill lands as 30
    # partitions and any single day can be rewritten without touching the rest.
    total = 0
    for value, part in frame.groupby(column, sort=True):
        for location in write_bronze(part, name, value.isoformat()):
            print(f"[{name}] bronze -> {location}")
        total += load_partitioned(part, spec, column, value)
    print(
        f"[{name}] warehouse -> retail_raw.{spec.bigquery_table} "
        f"({total:,} rows across {frame[column].nunique()} partition(s))"
    )


def main() -> None:
    global PROJECT_ID

    load_dotenv(ROOT_DIR / ".env")
    apply_proxy()
    resolve_credentials()
    PROJECT_ID = os.environ["GCP_PROJECT_ID"]

    for name in sys.argv[1:] or sorted(sources.base.REGISTRY):
        ingest(name)


if __name__ == "__main__":
    main()
