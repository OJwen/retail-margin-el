{{ config(materialized='table') }}

-- Product dimension: one row per SKU, taken from the latest stock snapshot.
-- Cost is the FX-converted *landed* cost (freight + duty included), which is
-- why this table's margins move when the exchange rate moves even though no
-- supplier raised their price.

WITH latest_snapshot AS (
    SELECT MAX(snapshot_date) AS snapshot_date
    FROM {{ ref('int_inventory_costed') }}
)

SELECT
    c.sku,
    c.product_name,
    c.category,
    c.retail_price_aud,
    c.supplier_unit_cost_cny,
    c.aud_cny_rate,
    c.unit_cost_aud,
    c.landed_unit_cost_aud,
    ROUND(c.retail_price_aud - c.landed_unit_cost_aud, 2)                AS gross_margin_aud,
    ROUND(SAFE_DIVIDE(c.retail_price_aud - c.landed_unit_cost_aud,
                      c.retail_price_aud), 4)                            AS gross_margin_pct,
    SAFE_DIVIDE(c.retail_price_aud - c.landed_unit_cost_aud,
                c.retail_price_aud) < 0.15                               AS is_clearance,
    c.reorder_point
FROM {{ ref('int_inventory_costed') }} c
JOIN latest_snapshot s
    ON c.snapshot_date = s.snapshot_date
