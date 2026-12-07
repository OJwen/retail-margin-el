{{ config(materialized='table') }}

-- Free-tier build: full rebuild every run, because the BigQuery sandbox rejects the
-- MERGE that an incremental model needs. The incremental version is ready to swap in,
-- with the reasoning and the caveats, in dbt_project/alt_incremental/.
--
-- Daily margin per SKU. Grain: one row per order_date per sku.
--
-- Revenue is actual AUD sold. Cost is landed cost *and* marketplace commission:
-- a marketplace takes ~12% of the sale price, so the same product earns less
-- when it sells there. That single line is what makes margin vary by channel
-- instead of being a constant.

WITH orders AS (
    SELECT
        order_date,
        sku,
        channel,
        SUM(quantity)                  AS units_sold,
        SUM(quantity * unit_price_aud) AS revenue_aud
    FROM {{ ref('stg_orders') }}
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
