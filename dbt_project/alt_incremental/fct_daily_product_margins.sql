{{ config(
    materialized='incremental',
    unique_key=['order_date', 'sku', 'channel'],
    partition_by={'field': 'order_date', 'data_type': 'date'},
    cluster_by=['sku'],
    incremental_strategy='merge',
    on_schema_change='sync_all_columns'
) }}

-- INCREMENTAL VARIANT — requires BigQuery billing enabled.
-- Replace models/marts/fct_daily_product_margins.sql with this file.
-- First run after the swap must be `dbt run --full-refresh`.
--
-- Same grain as the free-tier version (one row per order_date x sku x channel) and the
-- same arithmetic. The only difference is scope: instead of recomputing all history,
-- this merges the current lookback window into the existing table.
--
-- order_date >= max(order_date) - 3 days, because real order feeds restate the recent
-- past. One day would miss late refunds and corrected rows.

WITH orders AS (
    SELECT
        order_date,
        sku,
        channel,
        SUM(quantity)                  AS units_sold,
        SUM(quantity * unit_price_aud) AS revenue_aud
    FROM {{ ref('stg_orders') }}
    {% if is_incremental() %}
    WHERE order_date >= (
        SELECT DATE_SUB(MAX(order_date), INTERVAL 3 DAY) FROM {{ this }}
    )
    {% endif %}
    GROUP BY order_date, sku, channel
),

products AS (
    SELECT
        sku,
        product_name,
        category,
        retail_price_aud,
        landed_unit_cost_aud,
        gross_margin_pct
    FROM {{ ref('dim_products') }}
),

commission AS (
    SELECT 0.12 AS pct, 'marketplace' AS channel
    UNION ALL SELECT 0.0175, 'web'
    UNION ALL SELECT 0.0, 'retail'
),

costed AS (
    SELECT
        o.order_date,
        o.sku,
        p.product_name,
        p.category,
        o.channel,
        o.units_sold,
        o.revenue_aud,
        o.units_sold * p.landed_unit_cost_aud        AS landed_cost_aud,
        o.revenue_aud * COALESCE(c.pct, 0)           AS channel_fee_aud
    FROM orders o
    LEFT JOIN products p ON o.sku = p.sku
    LEFT JOIN commission c ON o.channel = c.channel
)

SELECT
    order_date,
    sku,
    product_name,
    category,
    channel,
    units_sold,
    ROUND(revenue_aud, 2)                                       AS revenue_aud,
    ROUND(landed_cost_aud, 2)                                   AS landed_cost_aud,
    ROUND(channel_fee_aud, 2)                                   AS channel_fee_aud,
    ROUND(revenue_aud - landed_cost_aud - channel_fee_aud, 2)   AS net_profit_aud,
    ROUND(SAFE_DIVIDE(
        revenue_aud - landed_cost_aud - channel_fee_aud,
        revenue_aud
    ), 4)                                                       AS profit_margin_pct,
    SAFE_DIVIDE(
        revenue_aud - landed_cost_aud - channel_fee_aud,
        revenue_aud
    ) < 0.15                                                    AS is_margin_below_threshold
FROM costed
