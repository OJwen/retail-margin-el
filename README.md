# Retail Cross-Border Margin & Stockout ELT

An end-to-end ELT pipeline for an Australian retailer that buys stock from Chinese
suppliers, prices it in AUD, and needs to know two things every morning: **is the
exchange rate eating our margin**, and **what is about to sell out**.

Imports run on a weekday schedule. Every run lands immutable Bronze Parquet,
loads it into BigQuery, and rebuilds a tested dbt model layer.

```
                 ┌──────────────┐
  exchange rate  │  fx_rates    │──┐
  ──────────────▶│  inventory   │──┼──▶ Python adapters ──▶ validate ──▶ Parquet ──▶ S3 (bronze)
  stock snapshot │  orders      │──┘                                          │
  ──────────────▶└──────────────┘                                             ▼
                                                                    BigQuery retail_raw
                                                                             │
                                                          dbt: staging ──▶ marts
                                                                    retail_analytics
                                                                             │
                                                              dbt test ──────┘
```

## Stack

| Layer | Tool | Why |
|---|---|---|
| Ingestion | Python 3.11, `pandas`, `requests`, `boto3` | adapters are small and testable |
| Storage | AWS S3 (Parquet, hive-partitioned) | cheap immutable archive; replayable |
| Warehouse | BigQuery (partitioned tables) | serverless SQL, free tier |
| Transformation | dbt Core (`dbt-bigquery`) | tested, documented, version-controlled SQL |
| Packaging | Docker | identical run locally and in CI |
| Orchestration | GitHub Actions | scheduled runs, no server to babysit |

## How it works

**Bronze — `src/`**

Three pluggable source adapters (`src/sources/`) share one contract: each returns a
DataFrame matching a declared `SourceSpec` (column names, dtype families, primary key).
`validate_frame` rejects anything that doesn't conform — missing columns, extra columns,
unconvertible values, nulls in the primary key — so a broken feed fails at the edge
rather than three layers downstream.

`DATA_SOURCE_MODE=synthetic|csv` selects generated proof data or a real client export.
A new source is one module plus one line in `sources/__init__.py`.

**Storage — `src/storage.py`**

`STORAGE_MODE=local|s3|both`, same partition layout either way:
`bronze/{source}/date=YYYY-MM-DD/data.parquet`. Switching backends never changes how
anything downstream addresses the data.

**Warehouse load**

Loads target the partition decorator (`table$YYYYMMDD`) with `WRITE_TRUNCATE`, so
re-running a day replaces that day instead of appending a duplicate. No DML — which
also means it works on BigQuery's free sandbox tier.

**Silver — `models/staging/`**

| Model | Does |
|---|---|
| `stg_fx_rates` | dedupe to one rate per pair per day |
| `stg_inventory` | one row per SKU per snapshot day |
| `stg_orders` | dedupe on `order_id`, drop `quantity <= 0`, drop null postcodes |
| `int_inventory_costed` | CNY → AUD landed cost, freight/duty from `seeds/category_loads.csv` |

**Gold — `models/marts/`**

| Model | Grain | Answers |
|---|---|---|
| `dim_products` | SKU | retail price, landed cost, gross margin, clearance flag |
| `fct_daily_product_margins` | date × SKU × channel | units, revenue, cost, commission, profit, margin flag |
| `mart_stockout_alerts` | SKU | 7-day velocity, days of cover, stockout risk, restock cost |

## Data quality

29 dbt tests run on every build: `not_null` on keys and financial columns,
`unique` on `order_id` and SKU, `accepted_values` on channel/category/status,
a `relationships` test from orders to products, and a singular test asserting
silver contains no non-positive quantities.

Source freshness warns after 2 days and errors after 5.

## What is synthetic, and why

`orders` and `inventory` are generated; `fx_rates` is a **live** AUD/CNY feed.
Generator settings live in `src/sources/catalog.py`.

The fake data is deliberately dirty — ~1% duplicate `order_id`, ~1% `quantity <= 0`,
~1% null postcode — so the cleaning rules have known, verifiable failures to catch.
The rate is fixed and stated, which is the point: you can prove the dedupe works
because you know it should remove exactly 70 rows.

Generators are seeded by date, so the same day always produces the same rows and
re-running never rewrites history.

**These are not a real retailer's numbers.** The architecture is the deliverable.

## Running it

```bash
python -m venv venv
venv\Scripts\activate            # Windows
pip install -r requirements.txt

# .env
GCP_PROJECT_ID=your-project
GOOGLE_APPLICATION_CREDENTIALS=credentials/gcp_key.json
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_BUCKET_NAME=...
AWS_REGION=ap-southeast-2

python src/ingest_retail.py                 # all sources
python src/ingest_retail.py orders          # one source

cd dbt_project
dbt seed --profiles-dir . && dbt run --profiles-dir . && dbt test --profiles-dir .
```

Or the whole thing in one container:

```bash
docker build -t retail-margin .
docker run --rm --env-file .env -v "$PWD/credentials:/app/credentials:ro" retail-margin
```

## Design notes worth arguing about

- **Full rebuild by design, not by oversight.** Every model is `materialized='table'`,
  so each run recomputes all history. The reason is the free tier: BigQuery's sandbox
  rejects DML, and `MERGE` is DML, so every incremental strategy dbt offers on BigQuery
  is unavailable. On a billed project the same models become incremental and each run
  merges one day into the existing partitions instead of rebuilding them —
  the ready-to-swap versions, with the lookback rationale and their own caveats, are in
  [`dbt_project/alt_incremental/`](dbt_project/alt_incremental/README.md). At 15 SKUs
  full rebuilds cost seconds; at 15,000 they would cost every row of history, every
  night.
- **Idempotency** is per partition, not per run. Bronze files and BigQuery partitions
  are both keyed by business date, so a failed or repeated run converges instead of
  duplicating.
- **Explicit schemas, not autodetect.** The BigQuery schema comes from `SourceSpec`;
  autodetect re-infers per load and can flip a column between INT64 and FLOAT64.
- **As-of FX joins.** Inventory is costed with the most recent rate *on or before* the
  snapshot date, so a late rate never leaves a product uncosted. Implemented with a
  window function — BigQuery rejects correlated subqueries.
- **NULL means unknown, not zero.** `days_of_cover` is NULL for SKUs with no recent
  sales; zero would claim they sell out instantly. Those rows carry
  `stock_status = 'no_recent_demand'`.

## Limitations

- 30 days of history. Anything trend-shaped needs more before it means much.
- Full-rebuild tables (see design notes). The incremental models exist but are not
  enabled, because enabling them needs billing on the GCP project.
- No CI on pull requests yet, only the scheduled run.
- Supplier cost is a snapshot, not a slowly-changing dimension, so historical margins
  are restated whenever the catalogue changes.
