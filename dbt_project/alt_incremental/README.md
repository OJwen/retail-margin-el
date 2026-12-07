# Incremental versions — ready, not enabled

The models in `models/` are **full rebuilds**: `materialized='table'` means every run
recomputes the entire history and replaces the result. That is a deliberate choice, and
the reason is not performance — it is the free tier.

**Why the shipped version rebuilds from scratch:** BigQuery's free sandbox tier rejects
DML statements. `MERGE` is DML. Every incremental strategy dbt offers on BigQuery
(`merge`, `insert_overwrite`, `delete+insert`) is DML. So on the free tier the only
materialisation that works is `table` / `view`. Everything here stays inside that
constraint — the load step targets a partition decorator with `WRITE_TRUNCATE`, which is
DDL and therefore allowed.

**On a billed project this is what you would run instead:** one `MERGE` per model per
day, scoped to the partitions that actually changed, instead of thirty days of
recomputation every night.

## What is in here

| File | Replaces | Grain | Key |
|---|---|---|---|
| `fct_daily_product_margins.sql` | `models/marts/fct_daily_product_margins.sql` | date × SKU × channel | `order_date, sku, channel` |
| `mart_stockout_alerts.sql` | `models/marts/mart_stockout_alerts.sql` | SKU | `sku` |

These files sit **outside** `model-paths`, so `dbt run` and `dbt test` ignore them
completely. The green build you already have is untouched.

## How to switch over

1. Enable billing on the GCP project (`options-pipeline-de`). Without this, step 4 fails
   with `DML over table ... is not supported without billing`.
2. Move both files into `models/marts/`, overwriting the current versions.
3. `dbt run --full-refresh` once, so the tables are created as partitioned + clustered
   and get their first load. This is the only full scan you pay for.
4. From then on, `dbt run` merges. Watch the bytes-billed number in the job history — it
   should drop to roughly one day's worth.

## The three moving parts, and why each exists

**`unique_key` + `incremental_strategy='merge'`** — tells dbt which existing row a new
row replaces. Without it, re-processing a day would append duplicates, and you would
have traded a slow pipeline for a wrong one.

**`partition_by` on `order_date`** — a `MERGE` whose predicate matches a partition
boundary only rewrites the partitions involved. This is where the money is saved: not
from reading less, but from writing one partition instead of all of them.

**The lookback filter** — `where order_date >= max(order_date) - 3 days`. Three days,
not one, because real order feeds restate the recent past: refunds post late, the
warehouse corrects a mis-keyed day two days after the fact. Processing only "yesterday"
would silently miss every one of those.

## Caveats you should be able to defend

- **`stg_orders` still scans everything.** It is a view, and its dedupe is a
  `ROW_NUMBER()` over the full table. At 15,000 SKUs the merge gets cheap but this view
  does not. The real fix is deduping upstream in the Python load (keep the latest row per
  `order_id` before it lands) and letting silver be a thin cast — or materialising
  `stg_orders` incrementally too, keyed on `order_date`.
- **`dim_products` is still rebuilt daily**, so a price change rewrites history for
  margins already reported. That is the "supplier cost is not a slowly-changing
  dimension" limitation, and the fix is a dbt snapshot on the catalogue, not an
  incremental model.
- **Rows that stop appearing are not deleted by a merge.** `mart_stockout_alerts` is one
  row per SKU, so a delisted SKU would linger. Stable SKU sets hide this; a real
  catalogue needs an explicit delete step or a `dbt snapshot` + `is_current` filter on
  read.
- **A merge is not free of failure modes.** An interrupted `MERGE` is atomic per
  statement, so you will not get a half-written partition — but a bad lookback window
  will quietly leave stale rows in place, and nothing turns red. That is what a
  `dbt test` for `max(order_date) = current_date() - 1` is for.
