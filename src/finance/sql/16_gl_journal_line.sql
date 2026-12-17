-- The general ledger: operational and tax postings, plus
--   P16 year-end close: each completed fiscal year's profit and loss balances move to retained earnings (3100)
--       on December 31;
--   P17 dividends: dividend_payout_ratio of that net income is paid to shareholders on {dividend_payment_day}
--       of the following year.
-- debit/credit are both non-negative; statements read them through trial_balance_monthly.
WITH posted AS (
    SELECT * FROM {catalog}.finance.gl_operational
    UNION ALL
    SELECT * FROM {catalog}.finance.gl_tax
),
pl_by_year AS (
    SELECT year(journal_date) AS fiscal_year, account, department, sum(amount) AS balance
    FROM posted
    WHERE account BETWEEN '4000' AND '8999' AND year(journal_date) < year(DATE '{period_end}')
    GROUP BY 1, 2, 3
    HAVING sum(amount) <> 0
),
close_lines AS (
    SELECT concat('CLOSE-', fiscal_year) AS journal_id,
           row_number() OVER (PARTITION BY fiscal_year ORDER BY account, department) AS line_no,
           make_date(fiscal_year, 12, 31) AS journal_date, 'YEAR_END_CLOSE' AS source, CAST(fiscal_year AS STRING) AS document_id,
           account, department, -balance AS amount, 'Close profit and loss to retained earnings' AS description
    FROM pl_by_year
    UNION ALL
    SELECT concat('CLOSE-', fiscal_year), 9999, make_date(fiscal_year, 12, 31), 'YEAR_END_CLOSE', CAST(fiscal_year AS STRING),
           '3100', 'CORP', sum(balance), 'Net income for the year'
    FROM pl_by_year GROUP BY fiscal_year
),
dividend AS (
    SELECT fiscal_year, CAST(round(-sum(balance) * {dividend_payout_ratio}, 2) AS DECIMAL(18, 2)) AS amount,
           to_date(concat(fiscal_year + 1, '-{dividend_payment_day}')) AS payment_date
    FROM pl_by_year GROUP BY fiscal_year
    HAVING -sum(balance) > 0
),
dividend_lines AS (
    SELECT concat('DIV-', fiscal_year) AS journal_id, inline.line_no, payment_date AS journal_date, 'DIVIDEND' AS source,
           CAST(fiscal_year AS STRING) AS document_id, inline.account, 'CORP' AS department, inline.amount,
           concat('Dividend on FY', fiscal_year, ' net income') AS description
    FROM dividend
    LATERAL VIEW inline(array(
        named_struct('line_no', 1, 'account', '3100', 'amount', amount),
        named_struct('line_no', 2, 'account', '1000', 'amount', -amount)
    )) inline
    WHERE payment_date <= DATE '{period_end}'
)
SELECT
    l.journal_line_id, l.journal_id, l.line_no, l.journal_date,
    year(l.journal_date)                                         AS fiscal_year,
    CAST(date_trunc('MONTH', l.journal_date) AS DATE)            AS month_start,
    l.source, l.document_id, l.account, l.department,
    CAST(greatest(l.amount, 0) AS DECIMAL(18, 2))                AS debit,
    CAST(greatest(-l.amount, 0) AS DECIMAL(18, 2))               AS credit,
    l.description
FROM (
    SELECT journal_line_id, journal_id, line_no, journal_date, source, document_id, account, department, amount, description
    FROM posted
    UNION ALL
    SELECT concat(journal_id, '-', line_no), journal_id, line_no, journal_date, source, document_id, account, department,
           CAST(amount AS DECIMAL(18, 2)), description
    FROM close_lines
    UNION ALL
    SELECT concat(journal_id, '-', line_no), journal_id, line_no, journal_date, source, document_id, account, department,
           CAST(amount AS DECIMAL(18, 2)), description
    FROM dividend_lines
) l
