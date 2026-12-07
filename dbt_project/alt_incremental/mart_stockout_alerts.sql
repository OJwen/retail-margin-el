{{ config(
    materialized='incremental',
    unique_key='sku',
    incremental_strategy='merge',
    on_schema_change='sync_all_columns'
) }}

-- INCREMENTAL VARIANT — requires BigQuery billing enabled.
-- Replace models/marts/mart_stockout_alerts.sql with this file.
--
-- This one is a *current-state* table: one row per SKU, always reflecting the newest
-- stock snapshot and the trailing 7 days of sales. So the incremental logic is not
-- "append today" — it is "recompute every SKU, then replace each SKU's row", which is
-- exactly what merging on unique_key='sku' does.
--
-- There is no date filter to add: the 7-day velocity window already bounds the scan.
-- What the merge saves is the write — one row per SKU instead of a freshly created
-- table, so dashboards reading it never see it disappear mid-run.
--
-- Known gap: a SKU that stops appearing in the source is not deleted by a merge.
-- With a stable catalogue that never happens; with a real one, add a delete step or
-- read through a dbt snapshot filtered on is_current.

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
