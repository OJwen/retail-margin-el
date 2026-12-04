{{ config(materialized='view') }}

WITH ranked AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY contractSymbol, DATE(ingestedAt)
            ORDER BY ingestedAt DESC
        ) AS row_num
    FROM `options-pipeline-de.options_raw.raw_option_chains`
)

SELECT
    contractSymbol                       AS contract_id,
    underlyingSymbol                     AS ticker,
    UPPER(optionType)                    AS option_type,
    CAST(strike AS FLOAT64)              AS strike_price,
    CAST(expirationDate AS DATE)         AS expiration_date,
    CAST(lastPrice AS FLOAT64)           AS last_price,
    CAST(bid AS FLOAT64)                 AS bid_price,
    CAST(ask AS FLOAT64)                 AS ask_price,
    ROUND(CAST(ask AS FLOAT64) - CAST(bid AS FLOAT64), 4) AS bid_ask_spread,
    CAST(volume AS INT64)                AS volume,
    CAST(openInterest AS INT64)          AS open_interest,
    ROUND(CAST(impliedVolatility AS FLOAT64), 4) AS implied_volatility,
    CAST(underlyingPrice AS FLOAT64)     AS underlying_price,
    DATE(ingestedAt)                     AS snapshot_date,
    ingestedAt                           AS ingested_at
FROM ranked
WHERE row_num = 1
  AND bid >= 0
  AND ask >= bid
  AND strike > 0
