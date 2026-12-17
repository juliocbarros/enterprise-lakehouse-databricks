"""Finance layer: model registry, SQL rendering and controls.

Each model is a SELECT in src/finance/sql/<order>_<name>.sql. The notebook renders the parameters below,
materializes each result as <catalog>.finance.<name> in file order and then runs the controls: every journal
balances, the trial balance is zero, and the GL reconciles to the operational sub-ledgers.
Pure Python (no Spark) so rendering and controls are unit tested in CI.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from common import finance_assumptions as A

CHART_OF_ACCOUNTS = [
    # account, name, type, statement, normal balance, cash flow section (indirect method)
    ("1000", "Cash - operating account", "Asset", "BS", "D", "Cash"),
    ("1100", "Accounts receivable", "Asset", "BS", "D", "Operating"),
    ("1200", "Inventory", "Asset", "BS", "D", "Operating"),
    ("1310", "Sales tax recoverable (input)", "Asset", "BS", "D", "Operating"),
    ("1400", "Prepaid expenses", "Asset", "BS", "D", "Operating"),
    ("1500", "Property, plant and equipment", "Asset", "BS", "D", "Investing"),
    ("1510", "Accumulated depreciation", "Contra-asset", "BS", "C", "Operating"),
    ("2000", "Accounts payable", "Liability", "BS", "C", "Operating"),
    ("2050", "Goods received not invoiced", "Liability", "BS", "C", "Operating"),
    ("2100", "Accrued payroll and commissions", "Liability", "BS", "C", "Operating"),
    ("2200", "Sales tax payable (output)", "Liability", "BS", "C", "Operating"),
    ("2210", "Payroll taxes payable", "Liability", "BS", "C", "Operating"),
    ("2300", "Income tax payable", "Liability", "BS", "C", "Operating"),
    ("3000", "Paid-in capital", "Equity", "BS", "C", "Financing"),
    ("3100", "Retained earnings", "Equity", "BS", "C", "Net income"),
    ("4000", "Sales revenue", "Revenue", "PL", "C", "Net income"),
    ("5000", "Cost of goods sold", "COGS", "PL", "D", "Net income"),
    ("6000", "Salaries and wages", "Opex - Personnel", "PL", "D", "Net income"),
    ("6010", "Sales commissions", "Opex - Personnel", "PL", "D", "Net income"),
    ("6020", "Payroll taxes and benefits", "Opex - Personnel", "PL", "D", "Net income"),
    ("6100", "Rent and occupancy", "Opex - Facilities", "PL", "D", "Net income"),
    ("6110", "Utilities", "Opex - Facilities", "PL", "D", "Net income"),
    ("6200", "Freight and fleet", "Opex - Logistics", "PL", "D", "Net income"),
    ("6300", "Marketing", "Opex - Sales & Marketing", "PL", "D", "Net income"),
    ("6400", "Insurance", "Opex - G&A", "PL", "D", "Net income"),
    ("6500", "IT and telecom", "Opex - G&A", "PL", "D", "Net income"),
    ("6600", "Professional fees", "Opex - G&A", "PL", "D", "Net income"),
    ("6700", "Depreciation", "Opex - G&A", "PL", "D", "Net income"),
    ("6800", "Bank fees", "Opex - G&A", "PL", "D", "Net income"),
    ("6900", "Other general and administrative", "Opex - G&A", "PL", "D", "Net income"),
    ("8000", "Income tax expense", "Income tax", "PL", "D", "Net income"),
]
ACCOUNTS = {a[0] for a in CHART_OF_ACCOUNTS}

_PLACEHOLDER = re.compile(r"\{([a-z_0-9]+)\}")


def reference_tables() -> dict[str, str]:
    """Small reference tables rendered as inline VALUES."""
    sv = A.sql_values
    return {
        "ref_chart_of_accounts": sv(CHART_OF_ACCOUNTS, ["account", "account_name", "account_type", "statement",
                                                        "normal_balance", "cash_flow_section"]),
        "ref_department": sv(list(A.DEPARTMENTS.items()), ["department", "department_name"]),
        "ref_salary_by_title": sv(list(A.SALARY_BY_TITLE.items()), ["title", "annual_salary"]),
        "ref_employee_department": sv(list(A.EMPLOYEE_DEPARTMENT.items()), ["person_id", "department"]),
        "ref_staff_pool": sv([(p.department, p.role, p.driver, p.units_per_fte, p.annual_cost) for p in A.STAFF_POOLS],
                             ["department", "role", "driver", "units_per_fte", "annual_cost"]),
        "ref_expense_driver": sv(
            [(i, e.account, e.department, e.payee, e.driver, float(e.rate), float(e.annual_inflation),
              float(e.noise)) for i, e in enumerate(A.EXPENSES, 1)],
            ["driver_id", "account", "department", "payee", "driver", "rate", "annual_inflation", "noise"]),
        "ref_payee_payment_days": sv(list(A.PAYEE_PAYMENT_DAYS.items()), ["payee", "payment_days"]),
        "ref_asset_class": sv([(c.code, c.name, c.department, c.useful_life_years, float(c.opening_cost),
                                float(c.yearly_capex), c.payee) for c in A.ASSET_CLASSES],
                              ["asset_class", "asset_class_name", "department", "useful_life_years",
                               "opening_cost", "yearly_capex", "payee"]),
    }


def render_params(catalog: str) -> dict[str, str]:
    params = {
        "catalog": catalog,
        "period_start": A.PERIOD_START,
        "period_end": A.PERIOD_END,
        "seed": str(A.SEED),
        "opening_cash": f"{A.OPENING_CASH:.2f}",
        "annual_raise": str(A.ANNUAL_RAISE),
        "payroll_tax_rate": str(A.PAYROLL_TAX_RATE),
        "default_sales_department": A.DEFAULT_SALES_DEPARTMENT,
        "insurance_annual_premium": f"{A.INSURANCE_ANNUAL_PREMIUM:.2f}",
        "insurance_payee": A.INSURANCE_PAYEE,
        "audit_fee": f"{A.AUDIT_FEE:.2f}",
        "audit_payee": A.AUDIT_PAYEE,
        "volume_driven_accounts": ", ".join(f"'{a}'" for a in A.VOLUME_DRIVEN_ACCOUNTS),
        "sales_tax_settlement_day": str(A.SALES_TAX_SETTLEMENT_DAY),
        "payroll_tax_remittance_day": str(A.PAYROLL_TAX_REMITTANCE_DAY),
        "income_tax_rate": str(A.INCOME_TAX_RATE),
        "income_tax_payment_day": str(A.INCOME_TAX_PAYMENT_DAY),
        "dividend_payout_ratio": str(A.DIVIDEND_PAYOUT_RATIO),
        "dividend_payment_day": A.DIVIDEND_PAYMENT_DAY,
        "revenue_growth_target": str(A.REVENUE_GROWTH_TARGET),
        "fy2013_baseline_growth": str(A.FY2013_BASELINE_GROWTH),
    }
    params.update(reference_tables())
    return params


def render_sql(template: str, catalog: str) -> str:
    params = render_params(catalog)
    missing = sorted(set(_PLACEHOLDER.findall(template)) - set(params))
    if missing:
        raise KeyError(f"Unknown SQL placeholders: {missing}")
    return _PLACEHOLDER.sub(lambda m: params[m.group(1)], template)


def sql_files(sql_dir: Path) -> dict[str, Path]:
    """Map model name -> SQL file ('05_replenishment_receipt.sql' -> 'replenishment_receipt'), in build order."""
    return {f.stem.split("_", 1)[1]: f for f in sorted(sql_dir.glob("[0-9][0-9]_*.sql"))}


@dataclass(frozen=True)
class FinanceModel:
    name: str
    primary_key: tuple[str, ...]
    description: str
    not_null: tuple[str, ...] = ()
    # Controls: SQL returning the number of offending rows (must be 0). {table} = this table, {catalog} = catalog.
    assertions: dict[str, str] = field(default_factory=dict)


GL = "{catalog}.finance.gl_journal_line"
TB = "{catalog}.finance.trial_balance_monthly"


def _gl_balance(account: str, as_of: str = "{period_end}") -> str:
    return (f"(SELECT coalesce(sum(debit - credit), 0) FROM {GL} WHERE account = '{account}' "
            f"AND journal_date <= DATE '{as_of}')")


MODELS: list[FinanceModel] = [
    FinanceModel("assumption", ("assumption",), "Every generated figure's driver, for traceability"),
    FinanceModel("chart_of_accounts", ("account",), "Chart of accounts with statement and cash-flow mapping"),
    FinanceModel("calendar_month", ("month_start",), "Fiscal months 2013-01 to 2016-05"),
    FinanceModel("item_standard_cost", ("stock_item_id",), "Standard unit cost per stock item (from invoice lines)",
                 not_null=("standard_unit_cost", "supplier_id")),
    FinanceModel("sales_invoice", ("invoice_id",), "Invoice totals: net, tax, gross and cost of sales",
                 assertions={"gross_equals_net_plus_tax":
                             "SELECT count(*) FROM {table} WHERE abs(gross_amount - net_amount - tax_amount) > 0.01"}),
    FinanceModel("replenishment_receipt", ("receipt_id",), "Generated goods receipts, proportional to sales (ADR-002)",
                 assertions={"no_negative_stock":
                             "SELECT count(*) FROM {table} WHERE stock_after_month_qty < 0",
                             "quantity_positive": "SELECT count(*) FROM {table} WHERE receipt_qty <= 0"}),
    FinanceModel("supplier_bill", ("bill_id",), "Generated supplier invoices (one per supplier and month)",
                 not_null=("supplier_id", "bill_date", "due_date")),
    FinanceModel("employee", ("person_id",), "WWI employees with title, hire date, commission rate and department",
                 not_null=("department", "annual_salary_fy2013")),
    FinanceModel("staff_pool_monthly", ("month_start", "role"), "Hourly staff sized from operational volume"),
    FinanceModel("payroll_monthly", ("payroll_line_id",), "Monthly payroll: salaries, commissions, payroll taxes"),
    FinanceModel("fixed_asset", ("asset_id",), "Property, plant and equipment register"),
    FinanceModel("depreciation_monthly", ("asset_id", "month_start"), "Straight-line depreciation schedule"),
    FinanceModel("expense_bill", ("bill_id",), "Generated operating expense bills from the driver assumptions",
                 not_null=("account", "department", "bill_date", "amount")),
    FinanceModel("gl_operational", ("journal_line_id",), "Postings from operations, payroll, expenses and assets",
                 not_null=("journal_id", "journal_date", "account", "amount")),
    FinanceModel("gl_tax", ("journal_line_id",), "Sales tax settlement, income tax accrual and payments",
                 not_null=("journal_id", "journal_date", "account", "amount")),
    FinanceModel(
        "gl_journal_line", ("journal_line_id",), "General ledger: every journal line, with its source document",
        not_null=("journal_id", "journal_date", "account", "department", "source"),
        assertions={
            "every_journal_balances":
                "SELECT count(*) FROM (SELECT journal_id FROM {table} GROUP BY journal_id "
                "HAVING abs(sum(debit) - sum(credit)) > 0.005)",
            "one_side_per_line":
                "SELECT count(*) FROM {table} WHERE debit < 0 OR credit < 0 OR (debit > 0 AND credit > 0)",
            "accounts_in_chart":
                "SELECT count(*) FROM {table} t "
                "LEFT ANTI JOIN {catalog}.finance.chart_of_accounts c USING (account)",
            "revenue_equals_invoiced_sales":
                "SELECT CASE WHEN abs((SELECT sum(credit - debit) FROM {table} WHERE account = '4000' "
                "AND source = 'SALES_INVOICE') - (SELECT sum(quantity * unit_price) "
                "FROM {catalog}.silver.invoice_line)) > 0.01 THEN 1 ELSE 0 END",
            "inventory_equals_stock_at_standard_cost":
                "SELECT CASE WHEN abs(" + _gl_balance("1200") + " - (SELECT sum(sc.standard_unit_cost * q.qty) "
                "FROM {catalog}.finance.item_standard_cost sc JOIN (SELECT stock_item_id, sum(qty) AS qty FROM ("
                "SELECT stock_item_id, receipt_qty AS qty FROM {catalog}.finance.replenishment_receipt UNION ALL "
                "SELECT il.stock_item_id, -il.quantity FROM {catalog}.silver.invoice_line il "
                "JOIN {catalog}.silver.invoice i ON i.invoice_id = il.invoice_id "
                "WHERE i.invoice_date >= add_months(DATE '{period_start}', 1)) GROUP BY stock_item_id) q "
                "ON q.stock_item_id = sc.stock_item_id)) > 0.01 THEN 1 ELSE 0 END",
            "ar_equals_open_customer_balances":
                "SELECT CASE WHEN abs(" + _gl_balance("1100") + " - (SELECT sum(outstanding_balance) "
                "FROM {catalog}.silver.customer_transaction)) > 0.01 THEN 1 ELSE 0 END",
            "ap_equals_unpaid_bills":
                "SELECT CASE WHEN abs(-" + _gl_balance("2000") + " - (SELECT sum(total_amount) FROM ("
                "SELECT total_amount, payment_date FROM {catalog}.finance.supplier_bill UNION ALL "
                "SELECT amount, payment_date FROM {catalog}.finance.expense_bill) "
                "WHERE payment_date IS NULL OR payment_date > DATE '{period_end}')) > 0.01 THEN 1 ELSE 0 END",
        },
    ),
    FinanceModel(
        "trial_balance_monthly", ("month_start", "account", "department"),
        "Monthly trial balance: opening, debits, credits and closing balance per account and department",
        assertions={
            "trial_balance_is_zero_every_month":
                "SELECT count(*) FROM (SELECT month_start FROM {table} GROUP BY month_start "
                "HAVING abs(sum(closing_balance)) > 0.01)",
            "cash_never_negative":
                "SELECT count(*) FROM (SELECT month_start, sum(closing_balance) AS b FROM {table} "
                "WHERE account = '1000' GROUP BY month_start) WHERE b < 0",
            "inventory_never_negative":
                "SELECT count(*) FROM (SELECT month_start, sum(closing_balance) AS b FROM {table} "
                "WHERE account = '1200' GROUP BY month_start) WHERE b < -0.01",
        },
    ),
    FinanceModel("budget_monthly", ("fiscal_year", "month_start", "account", "department"),
                 "Annual plan by account, department and month",
                 assertions={"budget_accounts_in_chart":
                             "SELECT count(*) FROM {table} t LEFT ANTI JOIN {catalog}.finance.chart_of_accounts c "
                             "USING (account)"}),
]
MODELS_BY_NAME = {m.name: m for m in MODELS}


@dataclass(frozen=True)
class Control:
    model: str
    name: str
    sql: str


def build_controls(model: FinanceModel, catalog: str) -> list[Control]:
    table = f"{catalog}.finance.{model.name}"
    pk = ", ".join(model.primary_key)
    controls = [Control(model.name, "primary_key_unique",
                        f"SELECT count(*) FROM (SELECT {pk} FROM {table} GROUP BY {pk} HAVING count(*) > 1)")]
    for col in model.primary_key + model.not_null:
        controls.append(Control(model.name, f"not_null:{col}", f"SELECT count(*) FROM {table} WHERE {col} IS NULL"))
    for name, sql in model.assertions.items():
        rendered = sql.replace("{table}", table)
        controls.append(Control(model.name, f"control:{name}", render_sql(rendered, catalog)))
    return controls
