# Enterprise Lakehouse on Databricks — from operations to the general ledger

End-to-end data engineering project that takes a company's **operational systems** (sales, purchasing,
inventory, HR) and builds, on top of them, the **accounting**: a double-entry general ledger, financial statements
that reconcile to the source, budget vs actual, receivables and payables aging. Built with the **Medallion
Architecture** on **Databricks** with **Unity Catalog**, **Delta Lake** and **PySpark**, deployed as code.

> 🚧 **Status — milestone 2 of 4 complete:** extraction, Bronze and Silver for all 48 source tables, and a
> double-entry general ledger built from operations (414k journal lines, every control green). Next: Gold financial
> statements and star schemas. See the [roadmap](#roadmap).

---

## Business context

**Wide World Importers (WWI)** is a wholesale distributor of novelty goods (Microsoft's sample OLTP database):
663 customers, 13 suppliers, 227 products, 70,510 invoices and $172M of net sales between January 2013 and May
2016. Like many mid-size companies, its operational system records sales, stock movements and customer and
supplier balances, but **finance lives elsewhere**: there is no general ledger, payroll, operating expenses or
budget in the database.

This project answers the questions a CFO and an operations director would ask, from one governed platform:

- What is the P&L, balance sheet and cash flow, month by month, and do they reconcile to sales and stock?
- How do actuals compare with the budget, and is the variance volume or price?
- Which customers pay late, which suppliers do we owe, how much cash is tied up in inventory?
- Which products, customers and salespeople drive margin?

## Architecture

```mermaid
flowchart LR
    A[(SQL Server<br/>WideWorldImporters)] -->|export_wwi_to_parquet.py<br/>Parquet + manifest| B[(Landing<br/>UC Volume)]
    B -->|snapshot load| C[(Bronze<br/>48 tables)]
    C -->|reconciliation gate<br/>rows · files · SHA-256| C
    C -->|generated specs<br/>quarantine · masking| D[(Silver<br/>31 current + 17 history)]
    D -->|replenishment · payroll ·<br/>expenses · budget · postings| E[(Finance<br/>general ledger)]
    D --> F[(Gold<br/>star schemas)]
    E --> F
    F --> G[Dashboards]
```

| Layer   | Unity Catalog                     | Responsibility | Status |
|---------|-----------------------------------|----------------|--------|
| Landing | `enterprise_lake.landing.raw_files` | Extract as delivered: Parquet + manifest | ✅ |
| Bronze  | `enterprise_lake.bronze`          | Source snapshot + lineage; reconciled with the manifest | ✅ |
| Silver  | `enterprise_lake.silver`          | snake_case names, typed, deduplicated, personal data masked, history versions | ✅ |
| Finance | `enterprise_lake.finance`         | Generated sub-ledgers, general ledger, trial balance, budget ([design](docs/finance_layer_design.md)) | ✅ |
| Gold    | `enterprise_lake.gold`            | Star schemas and financial statements | 🔜 |

## The finance layer

WWI records operations; the finance layer turns every business event into accounting, the way an ERP posts to the
general ledger. Real data is used wherever it exists (invoices, customer payments, standard costs, suppliers,
payment terms, employees and commission rates); everything else is an explicit assumption in
[`finance_assumptions.py`](src/common/finance_assumptions.py), published as `finance.assumption`.

| | Source | How |
|---|---|---|
| Sales, AR, cost of sales | WWI invoices and customer payments | Posted as-is; standard cost from the source |
| Purchasing and AP | Generated | Replenishment proportional to sales (ADR-002), billed and paid on supplier terms |
| Payroll | WWI employees + generated staff | Salaries by title, commissions on each salesperson's sales, staff sized from volume |
| Operating expenses | Generated | Drivers per invoice, % of revenue or fixed, billed to WWI service suppliers |
| PP&E, taxes, dividends | Generated | Depreciation schedule, sales tax settlement, 21% income tax, 60% payout |
| Budget | Derived | Prior-year actual × growth target |

Results on the full data (FY2015): net revenue **$54.0M**, gross margin **49.9%**, operating margin **14.0%**, net
income **$6.0M**. Every journal balances, the trial balance is zero in all 41 months, and the ledger reconciles to
the source: **AR = $267,011.44** of open WWI invoices, inventory = stock × standard cost, revenue = invoice lines.

## Tech stack

SQL Server · Python (pyodbc, PyArrow) · Databricks (Free Edition) · Unity Catalog · Delta Lake · PySpark ·
Spark SQL · Declarative Automation Bundles · GitHub Actions

## Repository structure

```
├── databricks.yml        # Bundle definition (jobs as code)
├── resources/            # Orchestration job
├── src/
│   ├── common/           # Config, quality rules, Silver framework, specs, finance assumptions and controls
│   ├── 00_setup/         # Catalog, schemas, volume, grants
│   ├── bronze/           # Snapshot load + reconciliation gate
│   ├── silver/           # Metadata-driven Silver build
│   └── finance/          # 18 SQL models: sub-ledgers → general ledger → trial balance, budget + controls
├── scripts/              # SQL Server extraction, upload, spec and docs generators
├── tests/                # Unit tests + end-to-end Spark tests (Bronze → Silver → finance) on slices of the real data
├── docs/                 # Decisions (ADRs), finance design, data model, source manifest
└── .github/workflows/    # CI / CD
```

## Key engineering decisions

Full records in [`docs/decisions.md`](docs/decisions.md).

- **ADR-001** · Full-snapshot extraction to Parquet with a manifest as the extraction contract (rows, files, SHA-256)
- **ADR-002** · Purchasing rebuilt proportionally to sales: the source's purchases are 6× its sales (data artefact)
- **ADR-003** · Temporal history tables as `*_history` Silver tables; zero-duration versions removed and counted
- **ADR-004** · Silver contract generated from database metadata; drop and masking decisions reviewed in code
- **ADR-005** · CI/CD with bundles and a least-privilege service principal
- **ADR-006** · Finance layer as SQL models driven by an assumptions module, gated by accounting controls

## Data quality

The data was profiled before any code was written (data dictionary with 368 fields, 98 foreign keys, 16 findings).
Highlights that shaped the design:

- All 98 foreign keys match 100%; 70,510 invoices tie to the receivables ledger to the cent ($198.0M incl. tax);
  every invoiced line has exactly one stock issue (228,265).
- Unit cost is constant per product and equals the purchase price → standard costing for COGS and inventory.
- Purchases are 6× sales in the source (139M units bought vs 9M sold) → ADR-002.

Every run checks: Bronze = `COUNT(*)` in SQL Server for all 48 tables and the files are byte-identical to the
extract; Silver conserves every row (`bronze = silver + quarantine + duplicates`); the finance layer passes its
accounting controls (balanced journals, zero trial balance, no negative cash or stock, GL = sub-ledgers).

## How to run

1. Extract and upload the data — see [`docs/data_upload.md`](docs/data_upload.md).
2. Deploy and run: `databricks bundle deploy` then `databricks bundle run enterprise_pipeline`
   (or let CD deploy it to `prod`).
3. Grant read access with [`src/00_setup/02_grant_read_access.sql`](src/00_setup/02_grant_read_access.sql).

Locally: `pip install ruff pytest pyspark==3.5.3` (Java 17), then `ruff check . && pytest -q`.

## Roadmap

- [x] **1 · Foundation:** extraction with manifest, Bronze snapshot + reconciliation, Silver for 48 tables, CI/CD
- [x] **2 · Finance layer:** replenishment, payroll, operating expenses, PP&E, taxes, budget, posting rules → general ledger
- [ ] **3 · Gold:** P&L, balance sheet, cash flow, AR/AP aging, sales, inventory and HR star schemas
- [ ] **4 · Dashboards:** CFO and operations views; budget vs actual

## Dataset

[WideWorldImporters](https://learn.microsoft.com/en-us/sql/samples/wide-world-importers-what-is) sample database
by Microsoft (MIT license). All data is fictitious; contact and banking details are masked in Silver to demonstrate
good practice. Finance figures that are not in the source (purchasing, payroll, expenses, taxes) are generated from
documented assumptions and flagged `is_generated`.

## Author

**Julio Barros** — Data Engineer / BI Developer · [GitHub](https://github.com/juliocbarros)
