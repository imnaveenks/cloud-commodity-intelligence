-- One validated snapshot only. SQLite locally; the same window mathematics applies in Athena.
WITH history AS (
    SELECT *,
        LAG(price, 1) OVER (PARTITION BY series_id ORDER BY observation_date) AS prior_month,
        LAG(price, 12) OVER (PARTITION BY series_id ORDER BY observation_date) AS prior_year,
        FIRST_VALUE(price) OVER (PARTITION BY series_id ORDER BY observation_date) AS base_price,
        COUNT(price) OVER (PARTITION BY series_id ORDER BY observation_date ROWS 11 PRECEDING) AS months_in_window,
        AVG(price) OVER (PARTITION BY series_id ORDER BY observation_date ROWS 11 PRECEDING) AS rolling_average
    FROM silver
), returns AS (
    SELECT *, 100.0 * (price / NULLIF(prior_month, 0) - 1) AS mom_pct,
        100.0 * (price / NULLIF(prior_year, 0) - 1) AS yoy_pct
    FROM history
), moments AS (
    SELECT *,
        COUNT(mom_pct) OVER (PARTITION BY series_id ORDER BY observation_date ROWS 11 PRECEDING) AS n_returns,
        AVG(mom_pct) OVER (PARTITION BY series_id ORDER BY observation_date ROWS 11 PRECEDING) AS mean_return,
        AVG(mom_pct * mom_pct) OVER (PARTITION BY series_id ORDER BY observation_date ROWS 11 PRECEDING) AS mean_squared_return
    FROM returns
)
SELECT observation_date, commodity, series_id, category, price, currency, unit, source, run_id,
    mom_pct, yoy_pct, 100.0 * price / base_price AS price_index,
    CASE WHEN months_in_window = 12 THEN rolling_average END AS moving_average_12m,
    CASE WHEN n_returns = 12 THEN
        SQRT(CASE WHEN mean_squared_return - mean_return * mean_return > 0
             THEN (mean_squared_return - mean_return * mean_return) * 12.0 / 11.0 ELSE 0 END)
    END AS volatility_12m_pct
FROM moments
ORDER BY series_id, observation_date
