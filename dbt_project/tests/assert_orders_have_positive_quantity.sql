-- Singular test: fails if any order in silver has a non-positive quantity.
-- Silver is supposed to have filtered these out, so any row returned here means
-- the cleaning rule has regressed.

SELECT
    order_id,
    quantity
FROM {{ ref('stg_orders') }}
WHERE quantity <= 0
