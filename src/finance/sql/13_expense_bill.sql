-- Generated operating-expense, prepaid and capital bills (accounts payable), from the driver assumptions:
--   fixed_monthly      rate x (1 + inflation)^(year - 2013)
--   per_invoice        rate x invoices issued in the month (inflated)
--   per_chiller_unit   rate x chilled units sold in the month (inflated)
--   pct_revenue        rate x net invoiced revenue of the month
--   pct_cash_received  rate x customer receipts of the month
-- Month-to-month noise is a deterministic hash of the month and driver (reproducible runs).
-- Plus: the insurance premium (prepaid every January), the annual audit (every March) and capex (every January).
WITH activity AS (
    SELECT c.month_start, c.month_end, c.fiscal_year,
           coalesce(s.invoices, 0) AS invoices, coalesce(s.net_revenue, 0) AS net_revenue,
           coalesce(s.chiller_units, 0) AS chiller_units, coalesce(r.cash_received, 0) AS cash_received
    FROM {catalog}.finance.calendar_month c
    LEFT JOIN (SELECT date_trunc('MONTH', invoice_date) AS m, count(*) AS invoices, sum(net_amount) AS net_revenue,
                      sum(chiller_units) AS chiller_units
               FROM {catalog}.finance.sales_invoice GROUP BY 1) s ON CAST(s.m AS DATE) = c.month_start
    LEFT JOIN (SELECT date_trunc('MONTH', transaction_date) AS m, -sum(transaction_amount) AS cash_received
               FROM {catalog}.silver.customer_transaction
               WHERE transaction_type_id = 3                       -- Customer Payment Received
               GROUP BY 1) r ON CAST(r.m AS DATE) = c.month_start
),
driver_bill AS (
    SELECT
        concat('EXP-', date_format(a.month_start, 'yyyyMM'), '-', d.driver_id)            AS bill_id,
        'OPEX' AS bill_type, d.account, d.department, d.payee, d.driver, a.month_end AS bill_date,
        round(
            CASE d.driver
                WHEN 'fixed_monthly'     THEN d.rate
                WHEN 'per_invoice'       THEN d.rate * a.invoices
                WHEN 'per_chiller_unit'  THEN d.rate * a.chiller_units
                WHEN 'pct_revenue'       THEN d.rate * a.net_revenue
                WHEN 'pct_cash_received' THEN d.rate * a.cash_received
            END
            * power(1 + d.annual_inflation, a.fiscal_year - 2013)
            * (1 + d.noise * ((abs(xxhash64({seed}, a.month_start, d.driver_id)) % 2001) / 1000.0 - 1)),
        2)                                                                                AS amount
    FROM activity a
    CROSS JOIN ({ref_expense_driver}) d
),
fixed_bill AS (
    SELECT concat('INS-', fiscal_year) AS bill_id, 'PREPAID' AS bill_type, '1400' AS account, 'CORP' AS department,
           '{insurance_payee}' AS payee, 'annual_premium' AS driver, month_start AS bill_date,
           CAST({insurance_annual_premium} AS DECIMAL(18, 2)) AS amount
    FROM {catalog}.finance.calendar_month WHERE fiscal_month = 1
    UNION ALL
    SELECT concat('AUD-', fiscal_year - 1), 'OPEX', '6600', 'FIN', '{audit_payee}', 'annual_audit',
           date_add(month_start, 14), CAST({audit_fee} AS DECIMAL(18, 2))
    FROM {catalog}.finance.calendar_month WHERE fiscal_month = 3
    UNION ALL
    SELECT concat('CAPEX-', asset_id), 'CAPEX', '1500', 'CORP', payee, 'capex', in_service_date, cost
    FROM {catalog}.finance.fixed_asset WHERE NOT is_opening_balance
),
bills AS (
    SELECT bill_id, bill_type, account, department, payee, driver, bill_date, CAST(amount AS DECIMAL(18, 2)) AS amount
    FROM driver_bill WHERE amount <> 0
    UNION ALL
    SELECT * FROM fixed_bill
)
SELECT
    b.*,
    date_add(b.bill_date, coalesce(s.payment_days, p.payment_days, 30))                     AS due_date,
    CASE WHEN date_add(b.bill_date, coalesce(s.payment_days, p.payment_days, 30)) <= DATE '{period_end}'
         THEN date_add(b.bill_date, coalesce(s.payment_days, p.payment_days, 30)) END       AS payment_date,
    s.supplier_id,
    TRUE                                                                                     AS is_generated
FROM bills b
LEFT JOIN {catalog}.silver.supplier s ON s.supplier_name = b.payee
LEFT JOIN ({ref_payee_payment_days}) p ON p.payee = b.payee
