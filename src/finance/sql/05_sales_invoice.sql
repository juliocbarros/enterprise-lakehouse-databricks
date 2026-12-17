-- One row per customer invoice: amounts for the sales, tax and cost-of-sales postings.
-- Receivables are kept by the bill-to customer (the head office that pays).
SELECT
    i.invoice_id,
    i.invoice_date,
    i.bill_to_customer_id                                              AS customer_id,
    i.salesperson_person_id,
    CAST(sum(il.quantity * il.unit_price) AS DECIMAL(18, 2))           AS net_amount,
    CAST(sum(il.tax_amount) AS DECIMAL(18, 2))                         AS tax_amount,
    CAST(sum(il.extended_price) AS DECIMAL(18, 2))                     AS gross_amount,
    CAST(sum(il.quantity * il.unit_price - il.line_profit) AS DECIMAL(18, 2)) AS cogs_amount,
    CAST(sum(CASE WHEN si.is_chiller_stock THEN il.quantity ELSE 0 END) AS INT) AS chiller_units,
    count(*)                                                           AS invoice_lines
FROM {catalog}.silver.invoice i
JOIN {catalog}.silver.invoice_line il ON il.invoice_id = i.invoice_id
JOIN {catalog}.silver.stock_item si ON si.stock_item_id = il.stock_item_id
GROUP BY i.invoice_id, i.invoice_date, i.bill_to_customer_id, i.salesperson_person_id
