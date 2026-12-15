# Databricks notebook source
# MAGIC %md
# MAGIC # 01 · Bronze — Load the WWI snapshot
# MAGIC
# MAGIC Loads every table of the latest WideWorldImporters extract from the landing volume into a **Bronze Delta table**.
# MAGIC
# MAGIC | Aspect | Choice | Why |
# MAGIC |---|---|---|
# MAGIC | Source | Parquet files + `manifest.json`, extracted from SQL Server by `scripts/export_wwi_to_parquet.py` | Databricks Free Edition cannot reach an on-premises database |
# MAGIC | Load type | **Full snapshot, overwrite** | Each extract is a complete copy of the source; Delta time travel keeps every previous snapshot (ADR-001) |
# MAGIC | Types | As extracted (Parquet keeps SQL Server types) | No text round-trip for dates and decimals |
# MAGIC | Lineage | `_source_file`, `_file_modified_at`, `_ingested_at`, `_extract_id` | Every row traces back to its file and extract |
# MAGIC
# MAGIC **Source:** `/Volumes/enterprise_lake/landing/raw_files/wwi/<schema>/<Table>/` → **Target:** `enterprise_lake.bronze.wwi_<schema>_<table>`

# COMMAND ----------

dbutils.widgets.text("catalog", "enterprise_lake", "Catalog")
dbutils.widgets.text("tables", "ALL", "Tables (ALL, a schema like 'sales', or codes like 'sales.invoices')")

catalog = dbutils.widgets.get("catalog")
table_selection = dbutils.widgets.get("tables")

# COMMAND ----------

import json
import os
import sys

sys.path.append(os.path.abspath(".."))

from pyspark.sql import functions as F

from common.config import bronze_table_name, landing_path, landing_root, parse_table_selection, source_tables

with open(f"{landing_root(catalog)}/manifest.json", encoding="utf-8") as fh:
    manifest = json.load(fh)
extract_id = manifest["exported_at"]
codes = parse_table_selection(table_selection)
print(f"Extract {extract_id} from {manifest['source']['database']} · {len(codes)} tables")

# COMMAND ----------

results = []
for code in codes:
    target = bronze_table_name(code, catalog)
    df = (
        spark.read.parquet(landing_path(code, catalog))
        .withColumn("_source_file", F.col("_metadata.file_path"))
        .withColumn("_file_modified_at", F.col("_metadata.file_modification_time"))
        .withColumn("_ingested_at", F.current_timestamp())
        .withColumn("_extract_id", F.lit(extract_id))
    )
    df.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(target)
    description = source_tables()[code].description.replace("'", "")
    spark.sql(f"COMMENT ON TABLE {target} IS 'Bronze · WWI {code} · {description}'")
    rows = spark.table(target).count()
    results.append((code, target, rows))
    print(f"✓ {code:<45} {rows:>10,} rows")

# COMMAND ----------

display(spark.createDataFrame(results, "code string, bronze_table string, rows long").orderBy("code"))
