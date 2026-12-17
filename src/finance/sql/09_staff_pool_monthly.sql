-- Hourly staff that the source does not list, sized every month from operational volume:
-- order lines picked (warehouse), invoices delivered (drivers), invoices issued (clerks).
WITH volume AS (
    SELECT c.month_start, 'order_lines_picked' AS driver, count(ol.order_line_id) AS volume
    FROM {catalog}.finance.calendar_month c
    LEFT JOIN {catalog}.silver.sales_order_line ol ON date_trunc('MONTH', ol.picking_completed_when) = c.month_start
    GROUP BY c.month_start
    UNION ALL
    SELECT c.month_start, 'invoices_delivered', count(i.invoice_id)
    FROM {catalog}.finance.calendar_month c
    LEFT JOIN {catalog}.silver.invoice i ON date_trunc('MONTH', i.confirmed_delivery_time) = c.month_start
    GROUP BY c.month_start
    UNION ALL
    SELECT c.month_start, 'invoices_issued', count(i.invoice_id)
    FROM {catalog}.finance.calendar_month c
    LEFT JOIN {catalog}.silver.invoice i ON date_trunc('MONTH', i.invoice_date) = c.month_start
    GROUP BY c.month_start
)
SELECT
    v.month_start, p.department, p.role, p.driver, v.volume,
    CAST(ceil(v.volume / p.units_per_fte) AS INT)                                  AS fte,
    CAST(ceil(v.volume / p.units_per_fte) * p.annual_cost / 12
         * power(1 + {annual_raise}, year(v.month_start) - 2013) AS DECIMAL(18, 2)) AS gross_pay
FROM volume v
JOIN ({ref_staff_pool}) p ON p.driver = v.driver
