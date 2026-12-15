# Finance layer design — from operations to the general ledger

Wide World Importers (WWI) records **operations** (sales, purchasing, stock) and the **customer and supplier
sub-ledgers** (receivables and payables), but it has no general ledger, chart of accounts, payroll, operating
expenses or budget. This layer builds them **from the operational data**, the way an ERP posts every business event
to accounting, so that the P&L, balance sheet and cash flow reconcile to the source systems.

Status: **design validated with a prototype on the full source data** (see [Validation](#validation-prototype)).

---

## 1. Principles

1. **Event-driven postings.** Every journal entry comes from one business event (an invoice, a receipt, a payment,
   a payroll run) and keeps a link to it (`source`, `source_document_id`). No manual or plug entries, except the
   opening balance sheet.
2. **Double entry, always balanced.** Each journal sums to zero; the trial balance sums to zero every day.
3. **Sub-ledgers reconcile to the GL.** AR, AP and inventory balances in the GL equal the sum of their sub-ledgers.
4. **Real data where it exists, documented assumptions where it does not.** Sales, receivables, standard costs,
   suppliers, lead times, payment terms and salespeople come from WWI. Everything generated is driven by a
   versioned assumptions table (`finance_assumptions`) and a fixed random seed, so every run is reproducible.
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
| 5100 | Inventory adjustments (stocktake) | COGS | P&L | Debit |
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

**Departments (cost centers):** Executive, Sales, Warehouse & Logistics, Purchasing, Finance & Administration.
Employees are mapped from their title and salesperson flag; expenses carry the department that consumes them.

---

## 4. Posting rules

| # | Business event (source) | Date | Debit | Credit |
|---|---|---|---|---|
| P1 | Customer invoice (`Sales.Invoices` + lines) | Invoice date | 1100 AR (total incl. tax) | 4000 Revenue (net) · 2200 Sales tax payable |
| P2 | Cost of the invoice (standard cost) | Invoice date | 5000 COGS | 1200 Inventory |
| P3 | Customer payment (`CustomerTransactions`, type 3) | Payment date | 1000 Cash | 1100 AR |
| P4 | Goods receipt (replenishment, generated) | Receipt date | 1200 Inventory | 2050 GRNI |
| P5 | Supplier invoice for the receipt | Receipt date | 2050 GRNI · 1310 Sales tax recoverable | 2000 AP |
| P6 | Supplier payment | Invoice date + supplier `PaymentDays` | 2000 AP | 1000 Cash |
| P7 | Stocktake adjustment (`StockItemTransactions`, type 12) | Transaction date | 5100 / 1200 | 1200 / 5100 |
| P8 | Monthly sales tax settlement | 20th of next month | 2200 Sales tax payable | 1310 Recoverable · 1000 Cash (net) |
| P9 | Monthly payroll | Last business day | 6000 · 6010 · 6020 | 1000 Cash (net pay) · 2210 Payroll taxes |
| P10 | Payroll taxes remittance | 15th of next month | 2210 Payroll taxes payable | 1000 Cash |
| P11 | Operating expense bills (generated, service suppliers) | Bill date | 61xx–69xx expense · 1400 Prepaid (insurance) | 2000 AP |
| P12 | Payment of expense bills | Bill date + supplier `PaymentDays` | 2000 AP | 1000 Cash |
| P13 | Prepaid amortization (insurance, annual policy) | Monthly | 6400 Insurance | 1400 Prepaid |
| P14 | Depreciation (straight line) | Monthly | 6700 Depreciation | 1510 Accumulated depreciation |
| P15 | Capital expenditure (vans, racking, cold room) | Purchase date | 1500 PP&E | 2000 AP |
| P16 | Income tax accrual (21% of monthly pre-tax profit) | Month end | 8000 Income tax expense | 2300 Income tax payable |
| P17 | Income tax payment (quarterly estimates) | 15th after quarter | 2300 Income tax payable | 1000 Cash |
| P18 | Year-end close | 31 Dec | P&L accounts | 3100 Retained earnings |
| P0 | Opening balance sheet | 2013-01-01 | 1000 · 1200 · 1500 | 1510 · 3000 |

---

## 5. Generated sub-ledgers

### 5.1 Replenishment purchasing (ADR-002)

WWI receipts cannot support the sales volume (most items were bought once, in Q1 2013). Purchases are rebuilt
**proportionally to sales**, per stock item and month:

- **Target stock** at month end = next month's demand in units (≈ 30 days of cover).
- **Receipt** at the start of month M = `demand(M) + target(M) − target(M−1)`, floored at zero.
- **Opening stock** (2013-01-01) = January 2013 demand.
- Supplier = the item's usual supplier (`StockItems.SupplierID`); unit cost = its standard cost; purchase order date =
  receipt date − `LeadTimeDays`; one purchase order per supplier and month; tax at the item's tax rate.
- Original WWI purchase orders stay in Silver for operational analysis but are **not** posted to the GL.

### 5.2 Payroll

- **Named employees (19)** from `People` (`IsEmployee`), with hire date, title and commission rate from `CustomFields`.
- **Annual base salary by title** (assumption): General Manager $185k · Manager $115k · Warehouse Supervisor $72k ·
  Team Member $58k, +3% each January.
- **Department staff pools** (assumption, the database only lists managers, supervisors and salespeople):
  warehouse associates, delivery drivers and office staff, sized from operational volume (order lines picked,
  invoices delivered), so headcount grows with the business.
- **Commissions** = `CommissionRate %` × the salesperson's net invoiced sales of the month (≈ $1.1M per year).
- **Payroll taxes and benefits** = 24% of gross pay.

### 5.3 Operating expenses

Each line is a driver in `finance_assumptions` (budget rate and actual rate can differ):

| Expense | Driver | Assumption (actual) |
|---|---|---|
| Freight and fleet | per invoice delivered | $85, +4% per year |
| Rent and occupancy | fixed monthly | $175k, +3% per year |
| Utilities | fixed monthly + chiller items | $35k + $0.40 per chiller unit |
| Marketing | % of net revenue | 4.0% |
| Insurance | annual policy, prepaid in January | $540k per year |
| IT and software | fixed monthly | $40k |
| Professional fees | fixed monthly + year-end audit | $25k + $60k |
| Bank fees | % of cash received | 0.15% |
| Other G&A | % of net revenue | 1.5% |
| Depreciation | PP&E 7-year straight line | opening PP&E $9.0M + yearly capex |

Bills are issued to the WWI service suppliers (courier, marketing, insurance, financial services) and paid on their
payment terms, so operating expenses flow through AP like any real company.

**Calibration target:** gross margin ≈ 50% (from WWI), operating expenses ≈ 38% of revenue, operating margin ≈ 12%.

### 5.4 Budget (plan)

- One budget per fiscal year, by account, department and month.
- Revenue plan = prior-year actual × (1 + growth target) with the prior-year monthly seasonality; FY2013 plan is
  built from a 2012 baseline estimated from 2013 actuals.
- Cost plan = budget driver rates × planned volumes, so **variances split into volume and rate** effects.

---

## 6. Gold outputs

| Table | Grain | Purpose |
|---|---|---|
| `dim_account`, `dim_department`, `dim_fiscal_period` | account / department / month | GL dimensions |
| `fact_gl_journal_line` | journal line | Every posting, with source document links |
| `fact_trial_balance_monthly` | account × department × month | Opening, debits, credits, closing |
| `fact_budget_monthly` | account × department × month | Plan |
| `rpt_income_statement`, `rpt_balance_sheet`, `rpt_cash_flow` | line × month | Financial statements (cash flow: indirect method) |
| `fact_ar_aging`, `fact_ap_aging` | customer / supplier × month-end | Aging buckets (current, 1–30, 31–60, 61–90, 90+) |
| `fact_sales`, `fact_inventory_monthly`, `fact_purchases`, `fact_payroll` | operational grains | Sales, stock, purchasing, HR analytics |

## 7. Controls (data tests on every run)

1. Every journal balances; the trial balance sums to zero at every month end.
2. Assets = liabilities + equity at every month end.
3. GL AR = open customer transactions; GL AP = open supplier bills; GL inventory = stock quantity × standard cost.
4. GL revenue = net invoiced sales from `Sales.InvoiceLines`; GL COGS = Σ(quantity × price − line profit).
5. Cash flow statement: opening cash + net cash flow = closing cash, every month.
6. No negative inventory, no negative cash (or a documented credit line).

---

## Validation (prototype)

Run on the full WWI extract (2013-01-01 → 2016-05-31) before writing the pipeline:

| Check | Result |
|---|---|
| Sales, COGS, receivables, purchases and payables journals balance | ✅ 0.00 difference |
| AR at 2016-05-31 = open customer invoices | ✅ $267,011 (84 invoices) |
| Inventory never negative with the replenishment rule (227 items × 41 months) | ✅ 0 negative cells |
| Purchases vs COGS by year (2013 · 2014 · 2015 · Jan–May 2016) | $23.1M vs $22.9M · $25.3M vs $25.1M · $27.1M vs $27.0M · $11.8M vs $11.5M |
| Inventory: opening → closing | $1.88M → $2.53M (≈ 1 month of cost) |
| Replenishment volume | 9,027 receipt lines, 252 purchase orders (supplier × month) |
| Net revenue / gross margin | $172.3M / 49.8% |
