{{ config(materialized='view') }}

-- One row per currency pair per day. The provider republishes the same rate
-- several times a day, so the latest ingest wins.

WITH ranked AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY rate_date, base_currency, quote_currency
            ORDER BY ingested_at DESC
        ) AS row_num
    FROM {{ source('retail_raw', 'raw_fx_rates') }}
)

SELECT
    rate_date,
    base_currency,
    quote_currency,
    CAST(rate AS FLOAT64) AS rate,
    provider,
    ingested_at
FROM ranked
WHERE row_num = 1
  AND rate > 0
