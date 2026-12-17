-- One row per fiscal month (fiscal year = calendar year), with the last business day (payroll date).
WITH m AS (
    SELECT explode(sequence(DATE '{period_start}', DATE '{period_end}', INTERVAL 1 MONTH)) AS month_start
)
SELECT
    month_start,
    last_day(month_start)                                        AS month_end,
    year(month_start)                                            AS fiscal_year,
    month(month_start)                                           AS fiscal_month,
    date_format(month_start, 'yyyy-MM')                          AS period,
    CASE dayofweek(last_day(month_start))
        WHEN 1 THEN date_sub(last_day(month_start), 2)           -- Sunday   -> Friday
        WHEN 7 THEN date_sub(last_day(month_start), 1)           -- Saturday -> Friday
        ELSE last_day(month_start) END                           AS last_business_day,
    day(last_day(month_start))                                   AS days_in_month
FROM m
