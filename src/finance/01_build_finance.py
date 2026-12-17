# Databricks notebook source
# MAGIC %md
# MAGIC # 01 · Finance — Sub-ledgers, general ledger, trial balance and budget
# MAGIC
# MAGIC Turns Wide World Importers operations into a double-entry general ledger. Every table is a plain `SELECT` in
# MAGIC [`src/finance/sql/`](sql/) (one model per file, numbered in build order); every number that is not in the source
# MAGIC is an explicit assumption in [`src/common/finance_assumptions.py`](../common/finance_assumptions.py), published
# MAGIC as `finance.assumption`. Design and posting rules: [`docs/finance_layer_design.md`](../../docs/finance_layer_design.md).
# MAGIC
# MAGIC | Layer | Models |
# MAGIC |---|---|
# MAGIC | Reference | assumptions, chart of accounts, fiscal calendar |
# MAGIC | Sub-ledgers | standard cost, sales invoices, replenishment receipts and supplier bills (ADR-002), employees, payroll, expense bills, fixed assets and depreciation |
# MAGIC | Ledger | operational postings, tax postings, general ledger with year-end close and dividends |
# MAGIC | Reporting | monthly trial balance, budget |
# MAGIC
# MAGIC After the build, the **controls** run and any failure fails the job: every journal balances, the trial balance is
# MAGIC zero every month, cash and inventory never go negative, and the ledger reconciles to the sub-ledgers (revenue to
# MAGIC invoice lines, receivables to WWI open customer balances, inventory to stock at standard cost, payables to unpaid
# MAGIC bills). Results are kept in `finance.control_result`.

# COMMAND ----------

dbutils.widgets.text("catalog", "enterprise_lake", "Catalog")
catalog = dbutils.widgets.get("catalog")

# COMMAND ----------

import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.append(os.path.abspath(".."))

from common.finance_models import MODELS_BY_NAME, build_controls, render_sql, sql_files

files = sql_files(Path(os.path.abspath("sql")))
out_of_sync = set(MODELS_BY_NAME) ^ set(files)
if out_of_sync:
    raise ValueError(f"SQL files and model registry are out of sync: {sorted(out_of_sync)}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Build

# COMMAND ----------

built = []
for name, path in files.items():
    model = MODELS_BY_NAME[name]
    target = f"{catalog}.finance.{name}"
    start = time.time()
    (
        spark.sql(render_sql(path.read_text(encoding="utf-8"), catalog))
        .write.mode("overwrite")
        .option("overwriteSchema", "true")
        .saveAsTable(target)
    )
    description = model.description.replace("'", "")
    spark.sql(f"COMMENT ON TABLE {target} IS 'Finance · {description}'")
    rows = spark.table(target).count()
    built.append((name, rows, round(time.time() - start, 1)))
    print(f"✓ {target}: {rows:,} rows")

display(spark.createDataFrame(built, "model string, rows long, seconds double"))

# COMMAND ----------

# MAGIC %md
# MAGIC ## Controls

# COMMAND ----------

run_at = datetime.now(timezone.utc).replace(tzinfo=None)
results = []
for name in files:
    for control in build_controls(MODELS_BY_NAME[name], catalog):
        failing = int(spark.sql(control.sql).first()[0])
        results.append((run_at, control.model, control.name, failing, "PASS" if failing == 0 else "FAIL"))

result_df = spark.createDataFrame(results, "run_at timestamp, model string, control string, failing_rows long, status string")
result_df.write.mode("append").saveAsTable(f"{catalog}.finance.control_result")
display(result_df)

failures = [r for r in results if r[4] == "FAIL"]
if failures:
    raise AssertionError(
        "Finance controls failed:\n- " + "\n- ".join(f"{m} · {c}: {n:,}" for _, m, c, n, _ in failures)
    )
print(f"✅ Finance layer built: {len(built)} models, {len(results)} controls passed.")
