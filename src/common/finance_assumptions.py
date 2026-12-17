"""Finance layer assumptions: every number that is NOT in the WWI source lives here.

The finance layer builds a general ledger from WWI operations (see docs/finance_layer_design.md). Sales,
receivables, standard costs, suppliers, lead times, payment terms, employees and commission rates come from the
source; everything below is an explicit, reviewed assumption. The values are rendered into the SQL models and
published as the table finance.assumption, so every figure in the statements can be traced to a driver.

Pure Python (no Spark) so it is unit tested in CI.
"""

from __future__ import annotations

from dataclasses import dataclass

# ---------------------------------------------------------------------------------------------- calendar
PERIOD_START = "2013-01-01"
PERIOD_END = "2016-05-31"           # last day with WWI transactions (FY2016 is partial)
SEED = 20130101                     # deterministic "noise" in generated amounts (xxhash64 of keys + seed)

# ---------------------------------------------------------------------------------------------- opening balance
OPENING_CASH = 6_000_000.00

# ---------------------------------------------------------------------------------------------- replenishment (ADR-002)
STOCK_COVER_MONTHS = 1              # target stock at month end = next month's demand

# ---------------------------------------------------------------------------------------------- payroll
SALARY_BY_TITLE = {                 # annual base salary in FY2013, USD
    "General Manager": 185_000,
    "Manager": 115_000,
    "Warehouse Supervisor": 72_000,
    "Team Member": 58_000,
}
ANNUAL_RAISE = 0.03                 # every January from FY2014
PAYROLL_TAX_RATE = 0.24             # employer payroll taxes and benefits, % of gross pay

# Department of each WWI employee (Application.People, IsEmployee = 1). Salespeople go to Sales.
EMPLOYEE_DEPARTMENT = {
    9: "EXEC",    # Alica Fatnowna, General Manager
    20: "SALES",  # Jack Potter, General Manager (sales)
    10: "WHSE", 11: "WHSE", 19: "WHSE",          # warehouse supervisors and team
    17: "PURCH", 12: "PURCH", 18: "PURCH",       # purchasing manager and team
    4: "FIN", 5: "FIN",                          # finance & administration team
}
DEFAULT_SALES_DEPARTMENT = "SALES"  # every IsSalesperson = 1 not listed above


@dataclass(frozen=True)
class StaffPool:
    department: str
    role: str
    driver: str          # monthly volume measure from Silver (see finance SQL 09_staff_pool_monthly)
    units_per_fte: int   # monthly volume one full-time employee handles
    annual_cost: int     # FY2013 salary per FTE, before payroll taxes


# The source only lists managers, supervisors and salespeople: hourly staff is sized from operational volume
STAFF_POOLS = (
    StaffPool("WHSE", "Warehouse associate", "order_lines_picked", 200, 42_000),
    StaffPool("WHSE", "Delivery driver", "invoices_delivered", 60, 48_000),
    StaffPool("FIN", "Billing and collections clerk", "invoices_issued", 250, 48_000),
)


@dataclass(frozen=True)
class ExpenseDriver:
    account: str
    department: str
    payee: str                 # WWI supplier name, or a fictitious payee for vendors not in the source
    driver: str                # fixed_monthly | per_invoice | pct_revenue | pct_cash_received | per_chiller_unit
    rate: float
    annual_inflation: float = 0.0
    noise: float = 0.0         # +/- share of month-to-month variation (deterministic hash of month and driver)


EXPENSES = (
    ExpenseDriver("6200", "WHSE", "Consolidated Messenger", "per_invoice", 85.0, 0.04, 0.06),
    ExpenseDriver("6100", "FIN", "Bayview Industrial Properties", "fixed_monthly", 220_000, 0.03),
    ExpenseDriver("6110", "WHSE", "Pacific Grid Utilities", "fixed_monthly", 40_000, 0.02, 0.08),
    ExpenseDriver("6110", "WHSE", "Pacific Grid Utilities", "per_chiller_unit", 0.40, 0.02),
    ExpenseDriver("6300", "SALES", "Trey Research", "pct_revenue", 0.040, 0.0, 0.10),
    ExpenseDriver("6500", "FIN", "The Phone Company", "fixed_monthly", 60_000, 0.03, 0.05),
    ExpenseDriver("6600", "FIN", "Woodgrove Bank", "fixed_monthly", 30_000, 0.03, 0.10),
    ExpenseDriver("6800", "FIN", "Woodgrove Bank", "pct_cash_received", 0.0015),
    ExpenseDriver("6900", "EXEC", "Various vendors", "pct_revenue", 0.020, 0.0, 0.15),
)
PAYEE_PAYMENT_DAYS = {             # payees that are not WWI suppliers (WWI suppliers use their PaymentDays)
    "Bayview Industrial Properties": 0,
    "Pacific Grid Utilities": 21,
    "Northbridge Audit LLP": 30,
    "Various vendors": 30,
}
INSURANCE_ANNUAL_PREMIUM = 540_000  # prepaid every January to Humongous Insurance, amortized monthly
INSURANCE_PAYEE = "Humongous Insurance"
AUDIT_FEE = 60_000                  # professional fees, billed every March for the prior-year audit
AUDIT_PAYEE = "Northbridge Audit LLP"


@dataclass(frozen=True)
class AssetClass:
    code: str
    name: str
    department: str
    useful_life_years: int
    opening_cost: float              # in service on 2013-01-01 (opening balance sheet)
    yearly_capex: float              # bought every January from FY2014
    payee: str


ASSET_CLASSES = (
    AssetClass("RACK", "Warehouse racking and equipment", "WHSE", 10, 2_400_000, 150_000, "Various vendors"),
    AssetClass("COLD", "Cold rooms", "WHSE", 10, 1_300_000, 0, "Various vendors"),
    AssetClass("VAN", "Delivery vans", "WHSE", 5, 2_100_000, 450_000, "Northwind Electric Cars"),
    AssetClass("IT", "Computers and software", "FIN", 3, 600_000, 200_000, "Various vendors"),
)

# ---------------------------------------------------------------------------------------------- taxes
SALES_TAX_SETTLEMENT_DAY = 20       # net sales tax paid on this day of the next month
PAYROLL_TAX_REMITTANCE_DAY = 15
INCOME_TAX_RATE = 0.21              # US federal corporate rate
INCOME_TAX_PAYMENT_DAY = 15         # quarterly estimates, the month after each quarter

# ---------------------------------------------------------------------------------------------- equity
DIVIDEND_PAYOUT_RATIO = 0.60        # share of each fiscal year's net income paid to shareholders
DIVIDEND_PAYMENT_DAY = "03-31"      # paid on this date of the following year

# ---------------------------------------------------------------------------------------------- budget
# Plan = same month of the prior year (actuals) x (1 + growth). Volume-driven accounts grow with the sales
# target; fixed and personnel accounts with the annual raise. FY2012 has no data: FY2013's baseline is
# FY2013 actual / (1 + FY2013_BASELINE_GROWTH).
REVENUE_GROWTH_TARGET = 0.08
FY2013_BASELINE_GROWTH = 0.06
VOLUME_DRIVEN_ACCOUNTS = ("4000", "5000", "6010", "6110", "6200", "6300", "6800", "6900")


# ---------------------------------------------------------------------------------------------- departments
DEPARTMENTS = {
    "EXEC": "Executive",
    "SALES": "Sales",
    "WHSE": "Warehouse & Logistics",
    "PURCH": "Purchasing",
    "FIN": "Finance & Administration",
    "CORP": "Corporate (balance sheet)",
}


def sql_values(rows: list[tuple], columns: list[str]) -> str:
    """Render Python rows as an inline SQL VALUES table (used for small reference tables)."""
    def lit(v):
        if v is None:
            return "NULL"
        if isinstance(v, bool):
            return "TRUE" if v else "FALSE"
        if isinstance(v, (int, float)):
            return repr(v)
        return "'" + str(v).replace("'", "''") + "'"

    body = ",\n    ".join("(" + ", ".join(lit(v) for v in r) + ")" for r in rows)
    return f"SELECT * FROM VALUES\n    {body}\n    AS t({', '.join(columns)})"
