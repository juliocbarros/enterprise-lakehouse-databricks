-- Every driver behind a generated figure, published as a table so statements can be traced to assumptions.
-- Values come from src/common/finance_assumptions.py (rendered at build time).
SELECT assumption, value, unit, area FROM VALUES
    ('period_start', '{period_start}', 'date', 'Calendar'),
    ('period_end', '{period_end}', 'date', 'Calendar'),
    ('opening_cash', '{opening_cash}', 'USD', 'Opening balance'),
    ('annual_raise', '{annual_raise}', 'rate', 'Payroll'),
    ('payroll_tax_rate', '{payroll_tax_rate}', 'rate of gross pay', 'Payroll'),
    ('insurance_annual_premium', '{insurance_annual_premium}', 'USD per year', 'Operating expenses'),
    ('audit_fee', '{audit_fee}', 'USD per year', 'Operating expenses'),
    ('volume_driven_budget_accounts', "{volume_driven_accounts}", 'accounts', 'Budget'),
    ('income_tax_rate', '{income_tax_rate}', 'rate of pre-tax profit', 'Taxes'),
    ('sales_tax_settlement_day', '{sales_tax_settlement_day}', 'day of next month', 'Taxes'),
    ('revenue_growth_target', '{revenue_growth_target}', 'rate', 'Budget'),
    ('fy2013_baseline_growth', '{fy2013_baseline_growth}', 'rate', 'Budget'),
    ('random_seed', '{seed}', 'integer', 'Reproducibility')
    AS t(assumption, value, unit, area)
UNION ALL
SELECT concat('salary:', title), CAST(annual_salary AS STRING), 'USD per year (FY2013)', 'Payroll'
FROM ({ref_salary_by_title})
UNION ALL
SELECT concat('staff_pool:', role), concat(units_per_fte, ' ', driver, ' per FTE per month, $', annual_cost, ' per year'),
       'capacity and cost', 'Payroll'
FROM ({ref_staff_pool})
UNION ALL
SELECT concat('expense:', account, ':', driver, ':', payee),
       concat('rate ', rate, ' · inflation ', annual_inflation, ' · noise ', noise),
       driver, 'Operating expenses'
FROM ({ref_expense_driver})
UNION ALL
SELECT concat('asset_class:', asset_class), concat(useful_life_years, ' years, opening $', opening_cost,
       ', capex $', yearly_capex, ' per year, ', department), 'straight line', 'Fixed assets'
FROM ({ref_asset_class})
