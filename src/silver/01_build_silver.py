# Databricks notebook source
# MAGIC %md
# MAGIC # 01 · Silver — Clean, typed, deduplicated and PII-minimized tables
# MAGIC
# MAGIC Metadata-driven: every table is described by a spec in [`src/common/silver_specs.py`](../common/silver_specs.py)
# MAGIC (business names, types, source formats, keys, dedup and masking rules). This notebook only executes the specs.
# MAGIC
# MAGIC | Step | What happens |
# MAGIC |---|---|
# MAGIC | Schema guard | Every Bronze column must be mapped or explicitly dropped, otherwise the run fails |
# MAGIC | Clean | Trim; empty strings and the literal text `NULL` become real nulls |
# MAGIC | Type & mask | snake_case business names, SQL Server types mapped to Spark types, personal and banking data masked, secrets and binaries dropped |
# MAGIC | Quarantine | Rows with a missing key or an unparseable value go to `silver.dq_quarantine` with the reason |
# MAGIC | Deduplicate | One row per primary key (history tables: per key and `valid_from`, zero-duration versions removed) |
# MAGIC | Conservation | `bronze = silver + quarantine + duplicates`, and duplicates must match the expected counts |
# MAGIC
# MAGIC Full refresh from Bronze on every run. Data model: [`docs/silver_data_model.md`](../../docs/silver_data_model.md).

# COMMAND ----------

dbutils.widgets.text("catalog", "enterprise_lake", "Catalog")
dbutils.widgets.text("tables", "ALL", "Tables (ALL, a schema like 'sales', or codes like 'sales.invoices')")

catalog = dbutils.widgets.get("catalog")
table_selection = dbutils.widgets.get("tables")

# COMMAND ----------

import os
import sys

sys.path.append(os.path.abspath(".."))

from common.config import bronze_table_name, parse_table_selection
from common.silver_framework import SilverRunStats, schema_coverage_issues
from common.silver_runner import transform
from common.silver_specs import SPECS_BY_CODE

codes = parse_table_selection(table_selection)
quarantine_table = f"{catalog}.silver.dq_quarantine"

spark.sql(f"""
    CREATE TABLE IF NOT EXISTS {quarantine_table} (
        entity STRING, raw_record STRING, dq_errors ARRAY<STRING>,
        source_file STRING, quarantined_at TIMESTAMP
    )
    COMMENT 'Rows rejected by Silver data quality rules, with the failed rule names'
""")

# COMMAND ----------

stats, all_issues = [], []

for code in codes:
    spec = SPECS_BY_CODE[code]
    target = f"{catalog}.silver.{spec.entity}"
    bronze = spark.table(bronze_table_name(code, catalog))

    coverage = schema_coverage_issues(spec, bronze.columns)
    if coverage:
        all_issues.extend(coverage)
        print(f"✗ {code}: schema guard failed, table skipped")
        continue

    result = transform(bronze, spec)

    result.silver.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(target)
    (
        result.quarantine.write.mode("overwrite")
        .option("replaceWhere", f"entity = '{spec.entity}'")
        .saveAsTable(quarantine_table)
    )
    comment = f"Silver · {spec.entity} · source WWI {code}. {spec.notes}".replace("'", "")
    spark.sql(f"COMMENT ON TABLE {target} IS '{comment}'")

    bronze_rows = bronze.count()
    valid_rows = result.valid_before_dedup.count()
    silver_rows = spark.table(target).count()
    quarantined = spark.table(quarantine_table).filter(f"entity = '{spec.entity}'").count()

    run = SilverRunStats(
        code=code,
        bronze_rows=bronze_rows,
        quarantined_rows=quarantined,
        duplicates_removed=valid_rows - silver_rows,
        silver_rows=silver_rows,
        expected_duplicates=spec.expected_duplicates,
    )
    issues = run.check()
    all_issues.extend(issues)
    stats.append(run)
    print(f"{'✓' if not issues else '✗'} {code} → {target}: {silver_rows:,} rows")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Run summary

# COMMAND ----------

display(
    spark.createDataFrame(
        [(s.code, SPECS_BY_CODE[s.code].entity, s.bronze_rows, s.quarantined_rows, s.duplicates_removed,
          s.silver_rows) for s in stats],
        "code string, silver_table string, bronze_rows long, quarantined long, duplicates_removed long, "
        "silver_rows long",
    ).orderBy("code")
)

# COMMAND ----------

if all_issues:
    raise AssertionError("Silver build failed:\n- " + "\n- ".join(all_issues))

print(f"✅ Silver built: {len(stats)} tables, {sum(s.silver_rows for s in stats):,} rows.")
