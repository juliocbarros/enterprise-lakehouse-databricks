-- Standard unit cost per stock item. In WWI the cost implied by every invoice line
-- (quantity x unit price - line profit) is constant per item and equals its purchase price.
SELECT
    il.stock_item_id,
    CAST(sum(il.quantity * il.unit_price - il.line_profit) / sum(il.quantity) AS DECIMAL(18, 4)) AS standard_unit_cost,
    max(si.supplier_id)                                                       AS supplier_id,
    max(si.lead_time_days)                                                    AS lead_time_days,
    max(si.tax_rate)                                                          AS purchase_tax_rate,
    max(si.is_chiller_stock)                                                  AS is_chiller_stock
FROM {catalog}.silver.invoice_line il
JOIN {catalog}.silver.stock_item si ON si.stock_item_id = il.stock_item_id
GROUP BY il.stock_item_id
