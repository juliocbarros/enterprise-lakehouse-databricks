-- Monthly payroll: base salary of each WWI employee (from the hire month, +annual raise each January),
-- commissions on the salesperson's net invoiced sales of the month, hourly staff pools, and payroll taxes.
-- Net pay is paid on the last business day; payroll taxes are remitted on the 15th of the next month.
WITH named AS (
    SELECT c.month_start, c.last_business_day, e.person_id, e.full_name AS payee, e.title AS role, e.department,
           CAST(e.annual_salary_fy2013 / 12 * power(1 + {annual_raise}, c.fiscal_year - 2013) AS DECIMAL(18, 2)) AS salary,
           CAST(coalesce(s.net_sales, 0) * e.commission_rate_pct / 100 AS DECIMAL(18, 2))                  AS commission
    FROM {catalog}.finance.calendar_month c
    JOIN {catalog}.finance.employee e ON e.hire_date <= c.month_end
    LEFT JOIN (
        SELECT date_trunc('MONTH', invoice_date) AS month_start, salesperson_person_id, sum(net_amount) AS net_sales
        FROM {catalog}.finance.sales_invoice GROUP BY 1, 2
    ) s ON s.month_start = c.month_start AND s.salesperson_person_id = e.person_id AND e.is_salesperson
),
pools AS (
    SELECT c.month_start, c.last_business_day, CAST(NULL AS INT) AS person_id,
           concat(p.role, ' (', p.fte, ' FTE)') AS payee, p.role, p.department,
           p.gross_pay AS salary, CAST(0 AS DECIMAL(18, 2)) AS commission
    FROM {catalog}.finance.staff_pool_monthly p
    JOIN {catalog}.finance.calendar_month c USING (month_start)
)
SELECT
    concat('PAY-', date_format(month_start, 'yyyyMM'), '-', coalesce(CAST(person_id AS STRING), role)) AS payroll_line_id,
    month_start, last_business_day AS pay_date,
    add_months(month_start, 1) + ({payroll_tax_remittance_day} - 1)                     AS tax_remittance_date,
    person_id, payee, role, department, salary, commission,
    CAST((salary + commission) * {payroll_tax_rate} AS DECIMAL(18, 2))                 AS payroll_tax,
    person_id IS NULL                                                                    AS is_staff_pool,
    TRUE                                                                                 AS is_generated
FROM (SELECT * FROM named UNION ALL SELECT * FROM pools)
