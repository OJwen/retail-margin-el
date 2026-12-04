{{ config(materialized='view') }}

-- One row per SKU per snapshot day. A snapshot is immutable, but the loader can
-- re-run a day, so the newest ingest wins and the row stays unique.

WITH ranked AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY snapshot_date, sku
            ORDER BY ingested_at DESC
        ) AS row_num
    FROM {{ source('retail_raw', 'raw_inventory') }}
)

SELECT
    snapshot_date,
    sku,
    product_name,
    category,
    CAST(supplier_unit_cost_cny AS FLOAT64) AS supplier_unit_cost_cny,
    CAST(retail_price_aud AS FLOAT64)       AS retail_price_aud,
    CAST(units_on_hand AS INT64)            AS units_on_hand,
    CAST(reorder_point AS INT64)            AS reorder_point,
    ingested_at
FROM ranked
WHERE row_num = 1
  AND units_on_hand >= 0
  AND supplier_unit_cost_cny > 0
