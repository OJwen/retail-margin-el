{{ config(materialized='table') }}

SELECT
    snapshot_date,
    ticker,
    MAX(underlying_price) AS closing_stock_price,

    SUM(CASE WHEN option_type = 'CALL' THEN volume ELSE 0 END)       AS total_call_volume,
    SUM(CASE WHEN option_type = 'PUT'  THEN volume ELSE 0 END)       AS total_put_volume,

    ROUND(
        SAFE_DIVIDE(
            SUM(CASE WHEN option_type = 'PUT'  THEN volume ELSE 0 END),
            SUM(CASE WHEN option_type = 'CALL' THEN volume ELSE 0 END)
        ),
        3
    ) AS put_call_volume_ratio,

    ROUND(AVG(implied_volatility), 4) AS avg_implied_volatility,

    ROUND(
        SAFE_DIVIDE(
            SUM(CASE WHEN option_type = 'PUT' THEN open_interest ELSE 0 END),
            SUM(CASE WHEN option_type = 'CALL' THEN open_interest ELSE 0 END)
        ),
        3
    ) AS put_call_oi_ratio,

    COUNT(DISTINCT contract_id) AS active_contracts_tracked
FROM {{ ref('stg_options') }}
GROUP BY snapshot_date, ticker
