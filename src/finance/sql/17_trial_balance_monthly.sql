-- Monthly trial balance by account and department: opening balance, period debits and credits, closing
-- balance (debit positive). Every account/department appears every month from its first posting, so
-- balance-sheet balances can be read at any month end. Closing balances sum to zero every month.
WITH activity AS (
    SELECT month_start, account, department, sum(debit) AS debit, sum(credit) AS credit
    FROM {catalog}.finance.gl_journal_line
    GROUP BY 1, 2, 3
),
grid AS (
    SELECT c.month_start, c.month_end, c.fiscal_year, k.account, k.department
    FROM {catalog}.finance.calendar_month c
    JOIN (SELECT account, department, min(month_start) AS first_month FROM activity GROUP BY 1, 2) k
      ON c.month_start >= k.first_month
),
balances AS (
    SELECT g.*, coalesce(a.debit, 0) AS period_debit, coalesce(a.credit, 0) AS period_credit,
           sum(coalesce(a.debit, 0) - coalesce(a.credit, 0))
               OVER (PARTITION BY g.account, g.department ORDER BY g.month_start
                     ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)       AS closing_balance
    FROM grid g
    LEFT JOIN activity a USING (month_start, account, department)
)
SELECT
    b.month_start, b.month_end, b.fiscal_year, b.account, coa.account_name, coa.account_type, coa.statement,
    b.department,
    CAST(b.closing_balance - b.period_debit + b.period_credit AS DECIMAL(18, 2)) AS opening_balance,
    CAST(b.period_debit AS DECIMAL(18, 2))                                       AS period_debit,
    CAST(b.period_credit AS DECIMAL(18, 2))                                      AS period_credit,
    CAST(b.closing_balance AS DECIMAL(18, 2))                                    AS closing_balance
FROM balances b
JOIN {catalog}.finance.chart_of_accounts coa USING (account)
