{{ config(materialized='view') }}

-- Converts the supplier's CNY unit cost into a landed AUD cost.
--
--   unit_cost_aud   = supplier_unit_cost_cny / aud_cny_rate
--   landed_unit_cost = unit_cost_aud * (1 + freight_duty_pct)
--
-- The freight/duty loading comes from seeds/category_loads.csv, because air
-- freight and import duty differ by category and a finance team would want to
-- change those numbers without touching SQL.
--
-- The FX join is "as-of": take the most recent rate on or before the snapshot
-- date, so a late-arriving rate never leaves a product uncosted. Implemented
-- with a window function because BigQuery rejects correlated subqueries here.

WITH inventory AS (
    SELECT * FROM {{ ref('stg_inventory') }}
),

fx AS (
    SELECT
        rate_date,
        rate
    FROM {{ ref('stg_fx_rates') }}
    WHERE quote_currency = 'CNY'
),

loads AS (
    SELECT
        category,
        CAST(freight_duty_pct AS FLOAT64) AS freight_duty_pct
    FROM {{ ref('category_loads') }}
)

SELECT
    i.snapshot_date,
    i.sku,
    i.product_name,
    i.category,
    i.supplier_unit_cost_cny,
    i.retail_price_aud,
    i.units_on_hand,
    i.reorder_point,
    f.rate                                                   AS aud_cny_rate,
    ROUND(i.supplier_unit_cost_cny / f.rate, 2)              AS unit_cost_aud,
    ROUND(
        (i.supplier_unit_cost_cny / f.rate) * (1 + COALESCE(l.freight_duty_pct, 0)),
        2
    )                                                        AS landed_unit_cost_aud
FROM inventory i
LEFT JOIN fx f
    ON f.rate_date <= i.snapshot_date
LEFT JOIN loads l
    ON l.category = i.category
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY i.sku, i.snapshot_date
    ORDER BY f.rate_date DESC
) = 1
