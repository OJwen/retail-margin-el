{{ config(materialized='table') }}

-- Free-tier build: full rebuild every run, because the BigQuery sandbox rejects the
-- MERGE that an incremental model needs. The incremental version is ready to swap in,
-- with the reasoning and the caveats, in dbt_project/alt_incremental/.
--
-- Which SKUs are about to run out.
--
-- velocity   = average units sold per day over the trailing 7 days
-- days_cover = units on hand / velocity
-- risk       = less than 7 days of cover left
--
-- fct_daily_product_margins is grained per channel, so units are summed to one
-- row per SKU per day first - otherwise a SKU sold on three channels would be
-- averaged over three rows and its velocity understated.

WITH daily AS (
    SELECT
        order_date,
        sku,
        SUM(units_sold) AS units_sold
    FROM {{ ref('fct_daily_product_margins') }}
    GROUP BY order_date, sku
),

latest_day AS (
    SELECT MAX(order_date) AS order_date FROM daily
),

velocity AS (
    SELECT
        d.sku,
        AVG(d.units_sold) AS avg_daily_units,
        SUM(d.units_sold) AS units_sold_7d,
        COUNT(*)          AS days_with_sales
    FROM daily d
    CROSS JOIN latest_day l
    WHERE d.order_date > DATE_SUB(l.order_date, INTERVAL 7 DAY)
    GROUP BY d.sku
),

stock AS (
    SELECT
        c.sku,
        c.product_name,
        c.category,
        c.units_on_hand,
        c.reorder_point,
        c.landed_unit_cost_aud,
        c.retail_price_aud
    FROM {{ ref('int_inventory_costed') }} c
    JOIN (SELECT MAX(snapshot_date) AS snapshot_date FROM {{ ref('int_inventory_costed') }}) s
      ON c.snapshot_date = s.snapshot_date
)

SELECT
    s.sku,
    s.product_name,
    s.category,
    s.units_on_hand,
    s.reorder_point,
    COALESCE(v.units_sold_7d, 0)                                   AS units_sold_7d,
    ROUND(v.avg_daily_units, 2)                                    AS avg_daily_units,
    ROUND(SAFE_DIVIDE(s.units_on_hand, v.avg_daily_units), 1)      AS days_of_cover,
    -- Cash needed to rebuild stock to 3x the reorder point, in AUD.
    ROUND(GREATEST(s.reorder_point * 3 - s.units_on_hand, 0)
          * s.landed_unit_cost_aud, 2)                             AS restock_cost_aud,
    CASE
        WHEN v.avg_daily_units IS NULL THEN 'no_recent_demand'
        WHEN SAFE_DIVIDE(s.units_on_hand, v.avg_daily_units) < 7 THEN 'stockout_risk_7d'
        WHEN s.units_on_hand <= s.reorder_point THEN 'below_reorder_point'
        ELSE 'healthy'
    END AS stock_status
FROM stock s
LEFT JOIN velocity v
    ON s.sku = v.sku
ORDER BY days_of_cover ASC NULLS LAST
