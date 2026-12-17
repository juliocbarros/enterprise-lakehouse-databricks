-- Tax postings computed from the operational ledger.
--   P13 Sales tax: output tax (2200) less input tax (1310) of each month, settled on the 20th of the next month.
--   P14 Income tax: accrued monthly at the statutory rate on pre-tax profit;
--   P15 paid quarterly on the 15th of the month after each quarter.
WITH monthly AS (
    SELECT CAST(date_trunc('MONTH', journal_date) AS DATE)                              AS month_start,
           sum(CASE WHEN account = '2200' THEN -amount ELSE 0 END)                      AS output_tax,
           sum(CASE WHEN account = '1310' THEN amount ELSE 0 END)                       AS input_tax,
           -sum(CASE WHEN account BETWEEN '4000' AND '7999' THEN amount ELSE 0 END)     AS pretax_profit
    FROM {catalog}.finance.gl_operational
    WHERE source <> 'OPENING_BALANCE'
    GROUP BY 1
),
income_tax AS (
    SELECT m.*, c.month_end, c.fiscal_year,
           CAST(round(m.pretax_profit * {income_tax_rate}, 2) AS DECIMAL(18, 2))       AS income_tax,
           add_months(date_trunc('QUARTER', m.month_start), 3) + ({income_tax_payment_day} - 1) AS tax_payment_date
    FROM monthly m JOIN {catalog}.finance.calendar_month c USING (month_start)
),
lines AS (
    SELECT concat('STX-', date_format(month_start, 'yyyyMM')) AS journal_id,
           add_months(month_start, 1) + ({sales_tax_settlement_day} - 1) AS journal_date,
           'SALES_TAX_SETTLEMENT' AS source, date_format(month_start, 'yyyy-MM') AS document_id, inline.*
    FROM monthly
    LATERAL VIEW inline(array(
        named_struct('line_no', 1, 'account', '2200', 'department', 'CORP', 'amount', CAST(output_tax AS DECIMAL(18, 2)), 'description', 'Output tax settled'),
        named_struct('line_no', 2, 'account', '1310', 'department', 'CORP', 'amount', CAST(-input_tax AS DECIMAL(18, 2)), 'description', 'Input tax offset'),
        named_struct('line_no', 3, 'account', '1000', 'department', 'CORP', 'amount', CAST(input_tax - output_tax AS DECIMAL(18, 2)), 'description', 'Net sales tax paid to the state')
    )) inline

    UNION ALL
    SELECT concat('ITX-', date_format(month_start, 'yyyyMM')), month_end, 'INCOME_TAX_ACCRUAL', date_format(month_start, 'yyyy-MM'), inline.*
    FROM income_tax
    LATERAL VIEW inline(array(
        named_struct('line_no', 1, 'account', '8000', 'department', 'CORP', 'amount', income_tax, 'description', 'Income tax expense'),
        named_struct('line_no', 2, 'account', '2300', 'department', 'CORP', 'amount', -income_tax, 'description', 'Income tax payable')
    )) inline

    UNION ALL
    SELECT concat('ITXPAY-', date_format(tax_payment_date, 'yyyyMM')), tax_payment_date, 'INCOME_TAX_PAYMENT',
           date_format(tax_payment_date, 'yyyy-MM'), inline.*
    FROM (SELECT tax_payment_date, sum(income_tax) AS amount FROM income_tax GROUP BY 1 HAVING sum(income_tax) > 0)
    LATERAL VIEW inline(array(
        named_struct('line_no', 1, 'account', '2300', 'department', 'CORP', 'amount', CAST(amount AS DECIMAL(18, 2)), 'description', 'Estimated income tax paid'),
        named_struct('line_no', 2, 'account', '1000', 'department', 'CORP', 'amount', CAST(-amount AS DECIMAL(18, 2)), 'description', 'Estimated income tax paid')
    )) inline
)
SELECT concat(journal_id, '-', line_no) AS journal_line_id, journal_id, line_no, journal_date, source, document_id,
       account, department, CAST(amount AS DECIMAL(18, 2)) AS amount, description
FROM lines
WHERE journal_date <= DATE '{period_end}' AND amount <> 0
