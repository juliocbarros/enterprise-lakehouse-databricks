-- Annual operating plan by month, account and department (profit and loss accounts).
-- Plan = actual of the same month in the prior year x (1 + growth): volume-driven accounts grow with the
-- sales target, the others with the annual raise. FY2012 has no data, so FY2013's baseline is FY2013 actual
-- deflated by fy2013_baseline_growth. Every month of the last fiscal year is planned (actuals stop in May).
WITH actual AS (
    SELECT year(journal_date) AS fiscal_year, month(journal_date) AS fiscal_month, account, department,
           sum(debit - credit) AS amount
    FROM {catalog}.finance.gl_journal_line
    WHERE source <> 'YEAR_END_CLOSE' AND account BETWEEN '4000' AND '6999'
    GROUP BY 1, 2, 3, 4
),
baseline AS (
    SELECT fiscal_year + 1 AS fiscal_year, fiscal_month, account, department, amount AS baseline
    FROM actual
    WHERE fiscal_year + 1 <= year(DATE '{period_end}')
    UNION ALL
    SELECT fiscal_year, fiscal_month, account, department, amount / (1 + {fy2013_baseline_growth})
    FROM actual
    WHERE fiscal_year = year(DATE '{period_start}')
)
SELECT
    b.fiscal_year,
    make_date(b.fiscal_year, b.fiscal_month, 1)                                      AS month_start,
    b.account, b.department,
    CAST(round(b.baseline * CASE WHEN b.account IN ({volume_driven_accounts})
                                 THEN 1 + {revenue_growth_target} ELSE 1 + {annual_raise} END, 2)
         AS DECIMAL(18, 2))                                                          AS budget_amount,
    'prior-year actual x growth'                                                     AS method
FROM baseline b
