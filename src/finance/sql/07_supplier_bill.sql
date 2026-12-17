-- Generated supplier invoices: one per purchase order (supplier and month), dated 3 days after the goods
-- arrive (so goods received not invoiced is visible in the ledger), and paid on the supplier's payment terms.
-- Bills due after the data ends stay open in accounts payable.
WITH bill AS (
    SELECT r.purchase_order_id, r.supplier_id, s.supplier_name, s.payment_days,
           date_add(r.receipt_date, 3)                                               AS bill_date,
           sum(r.receipt_value)                                                      AS net_amount,
           sum(round(r.receipt_value * r.purchase_tax_rate / 100, 2))                AS tax_amount,
           count(*)                                                                  AS bill_lines
    FROM {catalog}.finance.replenishment_receipt r
    JOIN {catalog}.silver.supplier s ON s.supplier_id = r.supplier_id
    GROUP BY r.purchase_order_id, r.supplier_id, s.supplier_name, s.payment_days, r.receipt_date
)
SELECT
    concat('BILL-', purchase_order_id)                                               AS bill_id,
    purchase_order_id, supplier_id, supplier_name, bill_date,
    date_add(bill_date, payment_days)                                                AS due_date,
    CASE WHEN date_add(bill_date, payment_days) <= DATE '{period_end}'
         THEN date_add(bill_date, payment_days) END                                  AS payment_date,
    CAST(net_amount AS DECIMAL(18, 2))                                               AS net_amount,
    CAST(tax_amount AS DECIMAL(18, 2))                                               AS tax_amount,
    CAST(net_amount + tax_amount AS DECIMAL(18, 2))                                  AS total_amount,
    bill_lines,
    TRUE                                                                             AS is_generated
FROM bill
