# Architecture Decision Records

Short records of the main engineering decisions, their context and trade-offs.

---

## ADR-001 · Full-snapshot extraction to Parquet, with a manifest as the extraction contract

**Status:** Accepted

**Context**
The source is the WideWorldImporters OLTP database on a local SQL Server. Databricks Free Edition cannot reach
an on-premises database, and the data set is small (4.7M rows, ~90 MB in Parquet).

**Decision**
- `scripts/export_wwi_to_parquet.py` extracts every table of the business schemas (Application, Purchasing,
  Sales, Warehouse, including the `_Archive` history tables) as a **full snapshot**, one Parquet file per table.
  Parquet keeps the SQL Server types (dates, decimals) instead of a lossy text round-trip.
- Every extract ships a `manifest.json`: per table the `COUNT(*)` measured in SQL Server, the columns with types,
  keys and Microsoft's descriptions, the foreign keys and the file's SHA-256.
- `upload_to_volume.ps1` uploads the files first and the manifest last.
- Bronze is **overwritten** with each snapshot (Delta time travel keeps the previous ones), and a gate reconciles
  every table with the manifest: same table list, same file, same hash, same row count.

**Alternatives considered**
- *Auto Loader on the Parquet files*: built for append-only file drops; a re-extracted snapshot with the same file
  names would be skipped or, with overwrites allowed, appended twice.
- *CSV export*: loses types and needs quoting rules for free-text and JSON columns.

**Consequences**
- ✅ The pipeline proves it loaded exactly what SQL Server held, table by table.
- ✅ The committed copy of the manifest (`docs/source/wwi_manifest.json`) documents the source and drives the
  generated Silver contract (ADR-004).
- ⚠️ Full reloads only; fine at this size, incremental extraction (change tracking) would be the next step.

---

## ADR-002 · Purchasing is rebuilt proportionally to sales for the general ledger

**Status:** Accepted

**Context**
Profiling showed that most stock items were purchased **once**, in Q1 2013, while about 9 items receive
ever-growing quantities: 139.4M units received against 8.95M sold, supplier invoices of $1.09B against $172M of
net sales. Posting these purchases would create a ~$475M inventory and, in a prototype, a negative cash balance of
$88M in January 2013. It is an artefact of Microsoft's data generator, not a business pattern worth modelling.

**Decision**
- The general ledger uses a **generated replenishment**: per stock item and month, receipt =
  `demand(M) + target(M) − target(M−1)` with target stock = next month's demand, from the item's usual supplier, at
  its standard cost, ordered `LeadTimeDays` before the receipt and paid on the supplier's `PaymentDays`.
- WWI's original purchase orders and supplier transactions stay in Silver for operational analysis but are not
  posted.

**Consequences**
- ✅ Purchases follow cost of sales every year (e.g. 2015: $27.1M purchased vs $27.0M COGS); inventory never goes
  negative and stays around one month of cost.
- ⚠️ Generated rows are labelled `is_generated = true`, and the rule is documented in
  [`finance_layer_design.md`](finance_layer_design.md).

---

## ADR-003 · Temporal history tables become `*_history` Silver tables keyed by version

**Status:** Accepted

**Context**
Seventeen WWI tables are system-versioned: the current row lives in the table and previous versions in
`<table>_Archive`, with `ValidFrom` / `ValidTo`. Profiling found versions with `ValidFrom = ValidTo`
(3 in `People_Archive`, 2 in `StateProvinces_Archive`): SQL Server keeps them when a row is updated twice in one
transaction, and they were never visible.

**Decision**
- History tables are loaded to Silver as `<entity>_history`, keyed by business key + `valid_from`.
- Zero-duration versions are removed by the deduplication (latest `valid_to` wins), and the expected counts are
  declared, so the Silver conservation check still proves no other row was lost.

**Consequences**
- ✅ Slowly changing dimensions (customers, stock items, suppliers, people) can be rebuilt as of any date.

---

## ADR-004 · The Silver contract is generated from the source metadata, decisions stay in code

**Status:** Accepted

**Context**
48 tables and ~560 columns: writing every column mapping by hand would be slow and error-prone, but the
interesting decisions (what to drop, what to mask) need review.

**Decision**
- `scripts/generate_silver_specs.py` turns the manifest into `src/common/silver_specs.py`: snake_case names,
  SQL Server types mapped to Spark types, primary keys from the database.
- Decisions are explicit tables in the generator: dropped columns (password hashes, photos, binary sensor
  payloads, computed full-text columns) and masked columns (contact e-mails and phones as hashes or last 4 digits,
  supplier bank accounts as last 4 digits).
- CI fails if the generated file or `docs/silver_data_model.md` is stale.
- The Silver framework from the previous projects is reused unchanged in behaviour: schema guard, quarantine,
  deduplication and the `bronze = silver + quarantine + duplicates` conservation check.

**Consequences**
- ✅ A new extract with a schema change shows up as a reviewable diff in the generated file.

---

## ADR-005 · CI/CD with GitHub Actions, bundles and a dedicated service principal

**Status:** Accepted (same pattern as the previous projects)

**Decision**
- **CI** (every PR): `ruff`, unit tests, generated-code and docs freshness, an **end-to-end Spark test** that runs
  Bronze → Silver for all 48 tables on slices of the real WWI data, and `databricks bundle validate`.
- **CD** (merge to `main`): `databricks bundle deploy -t prod`; running the pipeline is a manual option.
- A dedicated service principal with privileges limited to the `enterprise_lake` catalog runs production jobs.

**Consequences**
- ✅ Production runs are reproducible and auditable.
- ⚠️ Tables are owned by the service principal: analysts get read access through
  [`02_grant_read_access.sql`](../src/00_setup/02_grant_read_access.sql).
