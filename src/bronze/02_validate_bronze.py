# Databricks notebook source
# MAGIC %md
# MAGIC # 02 · Bronze — Reconciliation with the extract manifest
# MAGIC
# MAGIC Quality gate that runs right after the load. The job **fails** if any check fails, so bad data never reaches Silver.
# MAGIC
# MAGIC | Check | Rule |
# MAGIC |---|---|
# MAGIC | Contract | The extract and the pipeline agree on the table list (no new or missing table) |
# MAGIC | Files | Every table folder holds exactly the file listed in the manifest |
# MAGIC | Integrity | The landed file has the SHA-256 recorded at extraction (nothing changed in transit) |
# MAGIC | Row counts | Bronze rows = `COUNT(*)` measured in SQL Server at extraction time |
# MAGIC
# MAGIC Rules live in [`src/common/quality.py`](../common/quality.py) and are unit tested in CI.

# COMMAND ----------

dbutils.widgets.text("catalog", "enterprise_lake", "Catalog")
catalog = dbutils.widgets.get("catalog")

# COMMAND ----------

import hashlib
import json
import os
import sys

sys.path.append(os.path.abspath(".."))

from common.config import bronze_table_name, landing_path, landing_root, source_tables
from common.quality import TableFacts, contract_issues, reconcile

with open(f"{landing_root(catalog)}/manifest.json", encoding="utf-8") as fh:
    manifest = json.load(fh)
by_code = {}
for t in manifest["tables"]:
    for code, st in source_tables().items():
        if (st.schema, st.table) == (t["schema"], t["table"]):
            by_code[code] = t
all_issues = contract_issues(
    {f"{t['schema']}.{t['table']}" for t in manifest["tables"]},
    {f"{st.schema}.{st.table}" for st in source_tables().values()},
)


def sha256(path: str) -> str | None:
    try:
        with open(path, "rb") as fh:
            return hashlib.file_digest(fh, "sha256").hexdigest()
    except FileNotFoundError:
        return None


# COMMAND ----------

results = []
for code, t in sorted(by_code.items()):
    folder = landing_path(code, catalog)
    landed = frozenset(f.name for f in dbutils.fs.ls(folder) if f.name.endswith(".parquet"))
    expected_name = t["file"].rsplit("/", 1)[-1]
    facts = TableFacts(
        code=code,
        expected_rows=t["rows"],
        bronze_rows=spark.table(bronze_table_name(code, catalog)).count(),
        expected_file=t["file"],
        landed_files=landed,
        expected_sha256=t["file_sha256"],
        actual_sha256=sha256(f"{folder}/{expected_name}"),
    )
    issues = reconcile(facts)
    all_issues.extend(issues)
    results.append((code, facts.expected_rows, facts.bronze_rows, "PASS" if not issues else "FAIL"))

display(spark.createDataFrame(results, "code string, source_rows long, bronze_rows long, status string"))

# COMMAND ----------

if all_issues:
    raise AssertionError("Bronze reconciliation failed:\n- " + "\n- ".join(all_issues))

print(f"✅ Bronze reconciled with extract {manifest['exported_at']}: {len(results)} tables, "
      f"{sum(r[2] for r in results):,} rows.")
