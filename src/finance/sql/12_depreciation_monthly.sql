-- Straight-line depreciation from the in-service month until the asset is fully depreciated.
-- The last month absorbs the rounding so total depreciation equals cost exactly.
WITH schedule AS (
    SELECT a.asset_id, a.asset_class, a.department, a.cost, c.month_start, c.month_end,
           useful_life_years * 12                                                   AS life_months,
           row_number() OVER (PARTITION BY a.asset_id ORDER BY c.month_start)       AS month_no
    FROM {catalog}.finance.fixed_asset a
    JOIN {catalog}.finance.calendar_month c ON c.month_start >= a.in_service_date
)
SELECT asset_id, asset_class, department, month_start, month_end, month_no,
       CAST(CASE WHEN month_no = life_months THEN cost - round(cost / life_months, 2) * (life_months - 1)
                 ELSE round(cost / life_months, 2) END AS DECIMAL(18, 2))           AS depreciation
FROM schedule
WHERE month_no <= life_months
