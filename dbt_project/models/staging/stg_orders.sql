{{ config(materialized='view') }}

-- Silver contract for orders. Three deliberate repairs, in this order:
--   1. dedupe on order_id      (drops the ~1% duplicated system retries)
--   2. quantity > 0            (drops refunds and keying errors)
--   3. postcode is not null    (drops orders we cannot ship)
-- Order matters: dedupe first, otherwise a duplicate of an invalid row could
-- survive as the "first" copy.

WITH ranked AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY order_id
            ORDER BY ingested_at DESC
        ) AS row_num
    FROM {{ source('retail_raw', 'raw_orders') }}
)

SELECT
    order_id,
    order_ts,
    order_date,
    sku,
    CAST(quantity AS INT64)             AS quantity,
    postcode,
    city,
    state,
    channel,
    CAST(unit_price_aud AS FLOAT64)     AS unit_price_aud,
    ingested_at
FROM ranked
WHERE row_num = 1
  AND quantity > 0
  AND postcode IS NOT NULL
  AND unit_price_aud > 0
