-- Journal lines posted from operations (posting rules in docs/finance_layer_design.md).
-- amount > 0 is a debit, amount < 0 a credit; every journal (journal_id) nets to zero.
WITH opening_stock AS (       -- P0 opening inventory = first month's demand at standard cost (ADR-002)
    SELECT sum(round(d.qty * sc.standard_unit_cost, 2)) AS value
    FROM (SELECT il.stock_item_id, sum(il.quantity) AS qty
          FROM {catalog}.silver.invoice i JOIN {catalog}.silver.invoice_line il ON il.invoice_id = i.invoice_id
          WHERE date_trunc('MONTH', i.invoice_date) = DATE '{period_start}'
          GROUP BY il.stock_item_id) d
    JOIN {catalog}.finance.item_standard_cost sc USING (stock_item_id)
),
opening_ppe AS (
    SELECT sum(cost) AS value FROM {catalog}.finance.fixed_asset WHERE is_opening_balance
),
lines AS (
    -- P0 Opening balance sheet: cash, inventory and PP&E funded by paid-in capital
    SELECT 'OB-' || '{period_start}' AS journal_id, DATE '{period_start}' AS journal_date, 'OPENING_BALANCE' AS source,
           'OPENING' AS document_id, inline.* 
    FROM opening_stock s CROSS JOIN opening_ppe p
    LATERAL VIEW inline(array(
        named_struct('line_no', 1, 'account', '1000', 'department', 'CORP', 'amount', CAST({opening_cash} AS DECIMAL(18, 2)), 'description', 'Opening cash'),
        named_struct('line_no', 2, 'account', '1200', 'department', 'CORP', 'amount', CAST(s.value AS DECIMAL(18, 2)), 'description', 'Opening inventory at standard cost'),
        named_struct('line_no', 3, 'account', '1500', 'department', 'CORP', 'amount', CAST(p.value AS DECIMAL(18, 2)), 'description', 'Opening property, plant and equipment'),
        named_struct('line_no', 4, 'account', '3000', 'department', 'CORP',
                     'amount', CAST(-({opening_cash} + s.value + p.value) AS DECIMAL(18, 2)), 'description', 'Paid-in capital')
    )) inline

    UNION ALL   -- P1 + P2 Sales invoice: receivable, revenue, output tax and cost of goods sold at standard cost
    SELECT concat('INV-', invoice_id), invoice_date, 'SALES_INVOICE', CAST(invoice_id AS STRING), inline.*
    FROM {catalog}.finance.sales_invoice
    LATERAL VIEW inline(array(
        named_struct('line_no', 1, 'account', '1100', 'department', 'CORP', 'amount', gross_amount, 'description', 'Customer invoice'),
        named_struct('line_no', 2, 'account', '4000', 'department', 'SALES', 'amount', -net_amount, 'description', 'Sales revenue'),
        named_struct('line_no', 3, 'account', '2200', 'department', 'CORP', 'amount', -tax_amount, 'description', 'Sales tax collected'),
        named_struct('line_no', 4, 'account', '5000', 'department', 'SALES', 'amount', cogs_amount, 'description', 'Cost of goods sold'),
        named_struct('line_no', 5, 'account', '1200', 'department', 'CORP', 'amount', -cogs_amount, 'description', 'Inventory issued')
    )) inline

    UNION ALL   -- P3 Customer payment received (WWI customer transactions, type 3)
    SELECT concat('RCV-', customer_transaction_id), transaction_date, 'CUSTOMER_RECEIPT', CAST(customer_transaction_id AS STRING), inline.*
    FROM {catalog}.silver.customer_transaction
    LATERAL VIEW inline(array(
        named_struct('line_no', 1, 'account', '1000', 'department', 'CORP', 'amount', CAST(-transaction_amount AS DECIMAL(18, 2)), 'description', 'Customer payment'),
        named_struct('line_no', 2, 'account', '1100', 'department', 'CORP', 'amount', CAST(transaction_amount AS DECIMAL(18, 2)), 'description', 'Receivable settled')
    )) inline
    WHERE transaction_type_id = 3

    UNION ALL   -- P4 Goods receipt at standard cost (goods received not invoiced)
    SELECT concat('GR-', purchase_order_id), receipt_date, 'GOODS_RECEIPT', purchase_order_id, inline.*
    FROM (SELECT purchase_order_id, receipt_date, sum(receipt_value) AS value
          FROM {catalog}.finance.replenishment_receipt GROUP BY 1, 2)
    LATERAL VIEW inline(array(
        named_struct('line_no', 1, 'account', '1200', 'department', 'CORP', 'amount', CAST(value AS DECIMAL(18, 2)), 'description', 'Goods received'),
        named_struct('line_no', 2, 'account', '2050', 'department', 'CORP', 'amount', CAST(-value AS DECIMAL(18, 2)), 'description', 'Goods received not invoiced')
    )) inline

    UNION ALL   -- P5 Supplier invoice: clears GRNI, input tax recoverable, payable
    SELECT concat('AP-', bill_id), bill_date, 'SUPPLIER_BILL', bill_id, inline.*
    FROM {catalog}.finance.supplier_bill
    LATERAL VIEW inline(array(
        named_struct('line_no', 1, 'account', '2050', 'department', 'CORP', 'amount', net_amount, 'description', 'GRNI cleared'),
        named_struct('line_no', 2, 'account', '1310', 'department', 'CORP', 'amount', tax_amount, 'description', 'Input sales tax'),
        named_struct('line_no', 3, 'account', '2000', 'department', 'CORP', 'amount', -total_amount, 'description', 'Supplier invoice')
    )) inline

    UNION ALL   -- P6 Supplier and expense payments
    SELECT concat('PAY-', bill_id), payment_date, 'AP_PAYMENT', bill_id, inline.*
    FROM (SELECT bill_id, payment_date, total_amount AS amount FROM {catalog}.finance.supplier_bill
          UNION ALL SELECT bill_id, payment_date, amount FROM {catalog}.finance.expense_bill)
    LATERAL VIEW inline(array(
        named_struct('line_no', 1, 'account', '2000', 'department', 'CORP', 'amount', amount, 'description', 'Payable settled'),
        named_struct('line_no', 2, 'account', '1000', 'department', 'CORP', 'amount', -amount, 'description', 'Payment to supplier')
    )) inline
    WHERE payment_date IS NOT NULL

    UNION ALL   -- P7 Payroll accrual: salaries, commissions, employer payroll taxes
    SELECT concat('PR-', payroll_line_id), pay_date, 'PAYROLL', payroll_line_id, inline.*
    FROM {catalog}.finance.payroll_monthly
    LATERAL VIEW inline(array(
        named_struct('line_no', 1, 'account', '6000', 'department', department, 'amount', salary, 'description', 'Salaries and wages'),
        named_struct('line_no', 2, 'account', '6010', 'department', department, 'amount', commission, 'description', 'Sales commissions'),
        named_struct('line_no', 3, 'account', '6020', 'department', department, 'amount', payroll_tax, 'description', 'Employer payroll taxes and benefits'),
        named_struct('line_no', 4, 'account', '2100', 'department', 'CORP', 'amount', -(salary + commission), 'description', 'Accrued payroll'),
        named_struct('line_no', 5, 'account', '2210', 'department', 'CORP', 'amount', -payroll_tax, 'description', 'Payroll taxes payable')
    )) inline

    UNION ALL   -- P8 Net pay on the last business day of the month
    SELECT concat('NETPAY-', date_format(pay_date, 'yyyyMM')), pay_date, 'PAYROLL_PAYMENT', date_format(pay_date, 'yyyy-MM'), inline.*
    FROM (SELECT pay_date, sum(salary + commission) AS amount FROM {catalog}.finance.payroll_monthly GROUP BY 1)
    LATERAL VIEW inline(array(
        named_struct('line_no', 1, 'account', '2100', 'department', 'CORP', 'amount', CAST(amount AS DECIMAL(18, 2)), 'description', 'Payroll paid'),
        named_struct('line_no', 2, 'account', '1000', 'department', 'CORP', 'amount', CAST(-amount AS DECIMAL(18, 2)), 'description', 'Payroll paid')
    )) inline

    UNION ALL   -- P9 Payroll taxes remitted on the 15th of the following month
    SELECT concat('PRTAX-', date_format(tax_remittance_date, 'yyyyMM')), tax_remittance_date, 'PAYROLL_TAX_PAYMENT',
           date_format(tax_remittance_date, 'yyyy-MM'), inline.*
    FROM (SELECT tax_remittance_date, sum(payroll_tax) AS amount FROM {catalog}.finance.payroll_monthly
          WHERE tax_remittance_date <= DATE '{period_end}' GROUP BY 1)
    LATERAL VIEW inline(array(
        named_struct('line_no', 1, 'account', '2210', 'department', 'CORP', 'amount', CAST(amount AS DECIMAL(18, 2)), 'description', 'Payroll taxes remitted'),
        named_struct('line_no', 2, 'account', '1000', 'department', 'CORP', 'amount', CAST(-amount AS DECIMAL(18, 2)), 'description', 'Payroll taxes remitted')
    )) inline

    UNION ALL   -- P10 Expense, prepaid and capex bills
    SELECT concat('AP-', bill_id), bill_date, concat(bill_type, '_BILL'), bill_id, inline.*
    FROM {catalog}.finance.expense_bill
    LATERAL VIEW inline(array(
        named_struct('line_no', 1, 'account', account, 'department', department, 'amount', amount, 'description', concat(driver, ' - ', payee)),
        named_struct('line_no', 2, 'account', '2000', 'department', 'CORP', 'amount', -amount, 'description', 'Supplier invoice')
    )) inline

    UNION ALL   -- P11 Prepaid insurance amortized monthly
    SELECT concat('AMORT-', date_format(c.month_start, 'yyyyMM')), c.month_end, 'PREPAID_AMORTIZATION', b.bill_id, inline.*
    FROM {catalog}.finance.expense_bill b
    JOIN {catalog}.finance.calendar_month c ON b.bill_type = 'PREPAID' AND year(c.month_start) = year(b.bill_date)
    LATERAL VIEW inline(array(
        named_struct('line_no', 1, 'account', '6400', 'department', 'FIN', 'amount', CAST(round(b.amount / 12, 2) AS DECIMAL(18, 2)), 'description', 'Insurance expense'),
        named_struct('line_no', 2, 'account', '1400', 'department', 'CORP', 'amount', CAST(-round(b.amount / 12, 2) AS DECIMAL(18, 2)), 'description', 'Prepaid insurance released')
    )) inline

    UNION ALL   -- P12 Depreciation
    SELECT concat('DEP-', date_format(month_start, 'yyyyMM'), '-', asset_id), month_end, 'DEPRECIATION', asset_id, inline.*
    FROM {catalog}.finance.depreciation_monthly
    LATERAL VIEW inline(array(
        named_struct('line_no', 1, 'account', '6700', 'department', department, 'amount', depreciation, 'description', 'Depreciation'),
        named_struct('line_no', 2, 'account', '1510', 'department', 'CORP', 'amount', -depreciation, 'description', 'Accumulated depreciation')
    )) inline
)
SELECT
    concat(journal_id, '-', line_no)                     AS journal_line_id,
    journal_id, line_no, journal_date, source, document_id, account, department,
    CAST(amount AS DECIMAL(18, 2))                       AS amount,
    description
FROM lines
WHERE journal_date <= DATE '{period_end}' AND amount <> 0
