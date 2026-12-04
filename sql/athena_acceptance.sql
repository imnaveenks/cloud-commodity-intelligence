SELECT COUNT(*) AS row_count,
       COUNT(DISTINCT series_id) AS commodity_count,
       COUNT(DISTINCT run_id) AS run_count,
       MIN(observation_date) AS first_month,
       MAX(observation_date) AS last_month,
       SUM(CASE WHEN price <= 0 OR price IS NULL THEN 1 ELSE 0 END) AS invalid_prices
FROM commodity_intelligence.commodity_silver
WHERE snapshot_id = '${RUN_ID}'
