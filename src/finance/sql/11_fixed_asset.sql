-- Property, plant and equipment register: the opening fleet/racking/IT (in service on day one, part of the
-- opening balance sheet) plus capital purchases every January from FY2014. Straight-line, no salvage value.
SELECT concat('FA-', asset_class, '-OPEN') AS asset_id, asset_class, asset_class_name, department,
       DATE '{period_start}' AS in_service_date, useful_life_years,
       CAST(opening_cost AS DECIMAL(18, 2)) AS cost, payee, TRUE AS is_opening_balance
FROM ({ref_asset_class})
WHERE opening_cost > 0
UNION ALL
SELECT concat('FA-', a.asset_class, '-', c.fiscal_year), a.asset_class, a.asset_class_name, a.department,
       c.month_start, a.useful_life_years, CAST(a.yearly_capex AS DECIMAL(18, 2)), a.payee, FALSE
FROM ({ref_asset_class}) a
JOIN {catalog}.finance.calendar_month c ON c.fiscal_month = 1 AND c.fiscal_year > year(DATE '{period_start}')
WHERE a.yearly_capex > 0
