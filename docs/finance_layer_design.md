# Finance layer design — from operations to the general ledger

Wide World Importers (WWI) records **operations** (sales, purchasing, stock) and the **customer and supplier
sub-ledgers** (receivables and payables), but it has no general ledger, chart of accounts, payroll, operating
expenses or budget. This layer builds them **from the operational data**, the way an ERP posts every business event
to accounting, so that the P&L, balance sheet and cash flow reconcile to the source systems.

Status: **implemented** in [`src/finance/`](../src/finance/) (milestone 2) and validated on the full source data
(see [Validation](#8-validation-on-the-full-source-data)).

---

## 1. Principles

1. **Event-driven postings.** Every journal entry comes from one business event (an invoice, a receipt, a payment,
   a payroll run) and keeps a link to it (`source`, `document_id`). No manual or plug entries, except the
   opening balance sheet.
2. **Double entry, always balanced.** Each journal sums to zero; the trial balance sums to zero every month.
3. **Sub-ledgers reconcile to the GL.** AR, AP and inventory balances in the GL equal the sum of their sub-ledgers.
4. **Real data where it exists, documented assumptions where it does not.** Sales, receivables, standard costs,
   suppliers, lead times, payment terms and salespeople come from WWI. Everything generated is driven by a
   versioned assumptions module ([`finance_assumptions.py`](../src/common/finance_assumptions.py), published as
   `finance.assumption`); month-to-month variation is a hash of the keys and a fixed seed, so every run is reproducible.
5. **Generated data is labeled.** Generated tables and journal sources carry `is_generated = true`.

---

## 2. Source facts that shape the design

| Fact (from the data dictionary) | Consequence |
|---|---|
| 70,510 invoices tie exactly to 70,510 AR invoice transactions ($198.0M incl. tax) | Sales and AR are posted from WWI as-is |
| Unit cost is constant per stock item and equals the purchase price (227 of 227 items) | **Standard costing** without purchase price variance: COGS = `quantity × unit price − line profit` |
| Most items were purchased **once**, in Q1 2013; ~9 items get ever-growing receipts (139M units bought vs 9M sold) | WWI purchasing cannot feed accounting → **replenishment is rebuilt proportionally to sales** (ADR) |
| Supplier invoices are paid 0–6 days after the invoice; customers pay 1 day after the invoice | Payment timing patterns reused; terms come from `PaymentDays` |
| 19 employees (10 salespeople) with hire date, title and commission rate in JSON | Payroll and commissions are built on real people and real sales |
| Service suppliers exist (courier, financial, marketing, insurance) but have almost no transactions | Operating expense bills are generated against those suppliers |
| Data ends 2016-05-31 | Fiscal year = calendar year; FY2016 is partial (5 months) |

---

## 3. Chart of accounts (US GAAP style)

| Account | Name | Type | Statement | Normal balance |
|---|---|---|---|---|
| 1000 | Cash — operating account | Asset | Balance sheet | Debit |
| 1100 | Accounts receivable | Asset | Balance sheet | Debit |
| 1200 | Inventory | Asset | Balance sheet | Debit |
| 1310 | Sales tax recoverable (input) | Asset | Balance sheet | Debit |
| 1400 | Prepaid expenses | Asset | Balance sheet | Debit |
| 1500 | Property, plant & equipment | Asset | Balance sheet | Debit |
| 1510 | Accumulated depreciation | Contra-asset | Balance sheet | Credit |
| 2000 | Accounts payable | Liability | Balance sheet | Credit |
| 2050 | Goods received not invoiced (GRNI) | Liability | Balance sheet | Credit |
| 2100 | Accrued payroll and commissions | Liability | Balance sheet | Credit |
| 2200 | Sales tax payable (output) | Liability | Balance sheet | Credit |
| 2210 | Payroll taxes payable | Liability | Balance sheet | Credit |
| 2300 | Income tax payable | Liability | Balance sheet | Credit |
| 3000 | Paid-in capital | Equity | Balance sheet | Credit |
| 3100 | Retained earnings | Equity | Balance sheet | Credit |
| 4000 | Sales revenue | Revenue | P&L | Credit |
| 5000 | Cost of goods sold | COGS | P&L | Debit |
| 6000 | Salaries and wages | Opex — personnel | P&L | Debit |
| 6010 | Sales commissions | Opex — personnel | P&L | Debit |
| 6020 | Payroll taxes and benefits | Opex — personnel | P&L | Debit |
| 6100 | Rent and occupancy | Opex — facilities | P&L | Debit |
| 6110 | Utilities (incl. cold rooms) | Opex — facilities | P&L | Debit |
| 6200 | Freight and fleet | Opex — logistics | P&L | Debit |
| 6300 | Marketing | Opex — sales & marketing | P&L | Debit |
| 6400 | Insurance | Opex — G&A | P&L | Debit |
| 6500 | IT and software | Opex — G&A | P&L | Debit |
| 6600 | Professional fees | Opex — G&A | P&L | Debit |
| 6700 | Depreciation | Opex — G&A | P&L | Debit |
| 6800 | Bank fees | Opex — G&A | P&L | Debit |
| 6900 | Other general and administrative | Opex — G&A | P&L | Debit |
| 8000 | Income tax expense | Tax | P&L | Debit |

**Departments (cost centers):** Executive, Sales, Warehouse & Logistics, Purchasing, Finance & Administration, plus
`CORP` for balance-sheet lines. Employees are mapped by person (salespeople default to Sales); expenses carry the
department that consumes them. Stocktake adjustments are not posted: inventory comes from the rebuilt replenishment
(ADR-002), not from WWI stock movements.

---

## 4. Posting rules

`amount > 0` is a debit. Implemented in [`14_gl_operational.sql`](../src/finance/sql/14_gl_operational.sql),
[`15_gl_tax.sql`](../src/finance/sql/15_gl_tax.sql) and [`16_gl_journal_line.sql`](../src/finance/sql/16_gl_journal_line.sql).

| # | Business event (`source`) | Date | Debit | Credit |
|---|---|---|---|---|
| P0 | Opening balance sheet (`OPENING_BALANCE`) | 2013-01-01 | 1000 Cash · 1200 Inventory (Jan-2013 demand at standard cost) · 1500 PP&E | 3000 Paid-in capital |
| P1 | Customer invoice (`SALES_INVOICE`) | Invoice date | 1100 AR (incl. tax) | 4000 Revenue (net) · 2200 Sales tax payable |
| P2 | Cost of the invoice, same journal | Invoice date | 5000 COGS | 1200 Inventory |
| P3 | Customer payment, WWI transaction type 3 (`CUSTOMER_RECEIPT`) | Payment date | 1000 Cash | 1100 AR |
| P4 | Goods receipt, generated (`GOODS_RECEIPT`) | 1st of the month | 1200 Inventory | 2050 GRNI |
| P5 | Supplier invoice for the purchase order (`SUPPLIER_BILL`) | Receipt + 3 days | 2050 GRNI · 1310 Sales tax recoverable | 2000 AP |
| P6 | Supplier and expense payments (`AP_PAYMENT`) | Bill date + `PaymentDays` | 2000 AP | 1000 Cash |
| P7 | Payroll accrual (`PAYROLL`) | Last business day | 6000 · 6010 · 6020 (by department) | 2100 Accrued payroll · 2210 Payroll taxes |
| P8 | Net pay (`PAYROLL_PAYMENT`) | Last business day | 2100 Accrued payroll | 1000 Cash |
| P9 | Payroll taxes remittance (`PAYROLL_TAX_PAYMENT`) | 15th of next month | 2210 Payroll taxes payable | 1000 Cash |
| P10 | Expense, prepaid and capex bills (`OPEX_BILL`, `PREPAID_BILL`, `CAPEX_BILL`) | Bill date | 6100–6900 · 1400 Prepaid · 1500 PP&E | 2000 AP |
| P11 | Prepaid insurance amortization (`PREPAID_AMORTIZATION`) | Month end | 6400 Insurance | 1400 Prepaid |
| P12 | Depreciation (`DEPRECIATION`) | Month end | 6700 Depreciation | 1510 Accumulated depreciation |
| P13 | Monthly sales tax settlement (`SALES_TAX_SETTLEMENT`) | 20th of next month | 2200 Sales tax payable | 1310 Recoverable · 1000 Cash (net) |
| P14 | Income tax accrual, 21% of monthly pre-tax profit (`INCOME_TAX_ACCRUAL`) | Month end | 8000 Income tax expense | 2300 Income tax payable |
| P15 | Income tax payment, quarterly estimates (`INCOME_TAX_PAYMENT`) | 15th after the quarter | 2300 Income tax payable | 1000 Cash |
| P16 | Year-end close (`YEAR_END_CLOSE`) | 31 Dec | P&L accounts | 3100 Retained earnings |
| P17 | Dividend, 60% of the prior year's net income (`DIVIDEND`) | 31 Mar | 3100 Retained earnings | 1000 Cash |

Statements must exclude `YEAR_END_CLOSE` when they report a year's profit and loss.

---

## 5. Generated sub-ledgers

### 5.1 Replenishment purchasing (ADR-002) — `replenishment_receipt`, `supplier_bill`

WWI receipts cannot support the sales volume (most items were bought once, in Q1 2013). Purchases are rebuilt
**proportionally to sales**, per stock item and month:

- **Target stock** at month end = next month's demand in units (≈ 30 days of cover).
- **Receipt** on the 1st of month M = `demand(M) + target(M) − target(M−1)`, floored at zero.
- **Opening stock** (2013-01-01) = January 2013 demand.
- Supplier = the item's usual supplier (`StockItems.SupplierID`); unit cost = its standard cost; order date =
  receipt date − `LeadTimeDays`; one purchase order and one supplier invoice per supplier and month; input tax at the
  item's tax rate; paid on the supplier's `PaymentDays`.
- Original WWI purchase orders stay in Silver for operational analysis but are **not** posted to the GL.

### 5.2 Payroll — `employee`, `staff_pool_monthly`, `payroll_monthly`

- **Named employees (19)** from `People` (`IsEmployee`), with hire date, title and commission rate from `CustomFields`.
- **Annual base salary by title**: General Manager $185k · Manager $115k · Warehouse Supervisor $72k ·
  Team Member $58k, +3% each January.
- **Staff pools** (the database only lists managers, supervisors and salespeople), sized every month from volume:
  warehouse associates (1 FTE per 200 order lines picked, $42k), delivery drivers (1 per 60 invoices delivered, $48k),
  billing and collections clerks (1 per 250 invoices issued, $48k). Headcount: 19–35, 20–36 and 5–9 FTE.
- **Commissions** = `CommissionRate %` × the salesperson's net invoiced sales of the month.
- **Payroll taxes and benefits** = 24% of gross pay.

### 5.3 Operating expenses — `expense_bill`, `fixed_asset`, `depreciation_monthly`

Each line is a driver in `finance_assumptions.EXPENSES`; noise is a deterministic ± share per month.

| Expense | Payee | Driver | Assumption |
|---|---|---|---|
| Freight and fleet | Consolidated Messenger (WWI) | per invoice | $85, +4% per year, ±6% |
| Rent and occupancy | Bayview Industrial Properties | fixed monthly | $220k, +3% per year |
| Utilities | Pacific Grid Utilities | fixed monthly + chilled units sold | $40k (±8%) + $0.40 per unit |
| Marketing | Trey Research (WWI) | % of net revenue | 4.0%, ±10% |
| IT and telecom | The Phone Company (WWI) | fixed monthly | $60k, +3% per year |
| Professional fees | Woodgrove Bank (WWI) · Northbridge Audit LLP | fixed monthly + annual audit (March) | $30k + $60k |
| Bank fees | Woodgrove Bank (WWI) | % of cash received | 0.15% |
| Other G&A | Various vendors | % of net revenue | 2.0%, ±15% |
| Insurance | Humongous Insurance (WWI) | annual premium, prepaid in January | $540k |
| Depreciation | — | straight line by asset class | racking 10y · cold rooms 10y · vans 5y · IT 3y |

Opening PP&E is $6.4M (in service on 2013-01-01); capex every January from 2014 is $0.8M (racking $150k, vans
$450k from Northwind Electric Cars, IT $200k).

### 5.4 Budget — `budget_monthly`

Plan = actual of the same month in the prior year × (1 + growth), by account and department. Volume-driven
accounts (revenue, COGS, commissions, utilities, freight, marketing, bank fees, other G&A) grow with the 8% sales
target; the others with the 3% annual raise. FY2013 has no prior year, so its baseline is FY2013 actual ÷ 1.06.
All 12 months of FY2016 are planned (actuals stop in May).

---

## 6. Finance tables (`enterprise_lake.finance`)

| # | Table | Grain | Content |
|---|---|---|---|
| 01 | `assumption` | assumption | Every driver behind a generated figure |
| 02 | `chart_of_accounts` | account | Type, statement, normal balance, cash-flow section |
| 03 | `calendar_month` | month | Fiscal months, last business day |
| 04 | `item_standard_cost` | stock item | Standard unit cost, supplier, lead time, tax rate |
| 05 | `sales_invoice` | invoice | Net, tax, gross, cost of sales, chilled units |
| 06 | `replenishment_receipt` | item × month | Generated receipts with stock after the month |
| 07 | `supplier_bill` | supplier × month | Generated supplier invoices and payment dates |
| 08 | `employee` | person | Title, hire date, commission rate, department, salary |
| 09 | `staff_pool_monthly` | role × month | Volume, FTE and pay of hourly staff |
| 10 | `payroll_monthly` | person or pool × month | Salary, commission, payroll tax |
| 11 | `fixed_asset` | asset | PP&E register |
| 12 | `depreciation_monthly` | asset × month | Straight-line schedule |
| 13 | `expense_bill` | bill | Opex, prepaid and capex bills with due and payment dates |
| 14 | `gl_operational` | journal line | P0–P12 |
| 15 | `gl_tax` | journal line | P13–P15 |
| 16 | `gl_journal_line` | journal line | The general ledger: debit, credit, source document |
| 17 | `trial_balance_monthly` | account × department × month | Opening, debits, credits, closing |
| 18 | `budget_monthly` | account × department × month | Plan |
| — | `control_result` | run × control | History of control results (appended by the notebook) |

Gold (milestone 3) builds the financial statements (income statement, balance sheet, cash flow by the indirect
method), AR/AP aging and the operational star schemas on top of these tables.

## 7. Controls (run after every build; any failure fails the job)

| Model | Control |
|---|---|
| every model | primary key unique and not null; required columns not null |
| `sales_invoice` | gross = net + tax |
| `replenishment_receipt` | stock never negative; receipt quantity positive |
| `gl_journal_line` | every journal balances; one side per line; every account is in the chart |
| `gl_journal_line` | revenue = Σ quantity × unit price of `silver.invoice_line` |
| `gl_journal_line` | AR = Σ WWI open customer balances (`customer_transaction.outstanding_balance`) |
| `gl_journal_line` | inventory = Σ stock quantity × standard cost |
| `gl_journal_line` | AP = Σ unpaid supplier and expense bills |
| `trial_balance_monthly` | sums to zero every month (assets = liabilities + equity); cash and inventory never negative |
| `budget_monthly` | every account is in the chart |

---

## 8. Validation on the full source data

Local Spark run of the same SQL on the full WWI extract (2013-01-01 → 2016-05-31): 18 models, **all controls pass**.

| Fiscal year | Net revenue | Gross margin | Opex % revenue | Operating margin | Net income |
|---|---|---|---|---|---|
| 2013 | $45.7M | 49.8% | 36.5% | 13.3% | $4.80M |
| 2014 | $49.9M | 49.7% | 36.0% | 13.7% | $5.40M |
| 2015 | $54.0M | 49.9% | 35.9% | 14.0% | $5.97M |
| 2016 (Jan–May) | $22.6M | 49.4% | 36.7% | 12.7% | $2.26M |

| Check | Result |
|---|---|
| General ledger | 414,166 lines, 100,028 journals, 19 sources; every journal balances |
| Trial balance | zero in all 41 months |
| AR at 2016-05-31 = WWI open customer balances | ✅ $267,011.44 |
| Inventory at 2016-05-31 = stock × standard cost | ✅ $2,527,484.10 (opening $1.39M) |
| AP at 2016-05-31 = unpaid bills | ✅ $3.38M |
| Cash | never negative: $6.0M opening, lowest month-end $8.97M, $19.3M at 2016-05-31 after $9.7M of dividends |
| Replenishment | 9,027 receipt lines, 252 purchase orders; purchases ≈ COGS every year |
