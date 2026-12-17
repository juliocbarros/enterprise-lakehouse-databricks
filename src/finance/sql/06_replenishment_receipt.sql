-- Generated goods receipts, proportional to sales (ADR-002).
-- Per item and month: receipt = demand(M) + target(M) - target(M-1), with target(M) = demand(M+1)
-- (one month of cover) and opening stock = first month's demand. Goods arrive on the 1st of the month
-- and are ordered lead_time_days earlier. The opening stock is valued in the opening balance (gl_operational).
WITH sales_qty AS (
    SELECT date_trunc('MONTH', i.invoice_date) AS month_start, il.stock_item_id, sum(il.quantity) AS qty
    FROM {catalog}.silver.invoice i
    JOIN {catalog}.silver.invoice_line il ON il.invoice_id = i.invoice_id
    GROUP BY 1, 2
),
demand AS (
    SELECT CAST(c.month_start AS DATE) AS month_start, sc.stock_item_id, CAST(coalesce(s.qty, 0) AS BIGINT) AS demand_qty
    FROM {catalog}.finance.calendar_month c
    CROSS JOIN {catalog}.finance.item_standard_cost sc
    LEFT JOIN sales_qty s ON CAST(s.month_start AS DATE) = c.month_start AND s.stock_item_id = sc.stock_item_id
),
target AS (
    SELECT *,
           coalesce(lead(demand_qty) OVER w, demand_qty)                AS target_qty,
           first_value(demand_qty) OVER w                               AS opening_qty
    FROM demand
    WINDOW w AS (PARTITION BY stock_item_id ORDER BY month_start)
),
receipt AS (
    SELECT *,
           greatest(demand_qty + target_qty
                    - coalesce(lag(target_qty) OVER (PARTITION BY stock_item_id ORDER BY month_start), demand_qty),
                    0)                                                  AS receipt_qty
    FROM target
),
stock AS (
    SELECT *,
           opening_qty + sum(receipt_qty - demand_qty) OVER (PARTITION BY stock_item_id ORDER BY month_start
                                                             ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
                                                                        AS stock_after_month_qty
    FROM receipt
)
SELECT
    concat('RCPT-', date_format(s.month_start, 'yyyyMM'), '-', s.stock_item_id)       AS receipt_id,
    concat('PO-', date_format(s.month_start, 'yyyyMM'), '-', sc.supplier_id)          AS purchase_order_id,
    s.stock_item_id,
    sc.supplier_id,
    s.month_start                                                                      AS receipt_date,
    date_sub(s.month_start, sc.lead_time_days)                                        AS order_date,
    CAST(s.receipt_qty AS INT)                                                         AS receipt_qty,
    sc.standard_unit_cost,
    CAST(round(s.receipt_qty * sc.standard_unit_cost, 2) AS DECIMAL(18, 2))           AS receipt_value,
    sc.purchase_tax_rate,
    CAST(s.demand_qty AS INT)                                                          AS month_demand_qty,
    CAST(s.stock_after_month_qty AS INT)                                               AS stock_after_month_qty,
    TRUE                                                                               AS is_generated
FROM stock s
JOIN {catalog}.finance.item_standard_cost sc USING (stock_item_id)
WHERE s.receipt_qty > 0
