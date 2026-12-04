-- Render ${RUN_ID} with a validated snapshot ID before execution.
-- Every query selects one published partition to avoid double-counting snapshots.
WITH latest AS (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY series_id ORDER BY observation_date DESC) AS row_number
    FROM commodity_intelligence.commodity_gold
    WHERE snapshot_id = '${RUN_ID}'
)
SELECT commodity, category, observation_date, price, unit,
       mom_pct, yoy_pct, moving_average_12m, volatility_12m_pct,
       DENSE_RANK() OVER (PARTITION BY category ORDER BY yoy_pct DESC) AS category_momentum_rank
FROM latest
WHERE row_number = 1
ORDER BY mom_pct DESC
