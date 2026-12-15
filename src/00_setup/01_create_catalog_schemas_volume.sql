-- Databricks notebook source
-- MAGIC %md
-- MAGIC # 01 · Setup — Catalog, Schemas and Landing Volume
-- MAGIC
-- MAGIC Creates the Unity Catalog objects of the Enterprise Lakehouse (Wide World Importers: operations to the general ledger).
-- MAGIC
-- MAGIC | Object  | Name                                   | Purpose                                                       |
-- MAGIC |---------|----------------------------------------|---------------------------------------------------------------|
-- MAGIC | Catalog | `enterprise_lake`                      | Project boundary                                              |
-- MAGIC | Schema  | `enterprise_lake.landing`              | Raw extracts exactly as delivered                             |
-- MAGIC | Volume  | `enterprise_lake.landing.raw_files`    | `/wwi/manifest.json` + one Parquet folder per source table    |
-- MAGIC | Schema  | `enterprise_lake.bronze`               | Source snapshot as Delta tables + lineage columns             |
-- MAGIC | Schema  | `enterprise_lake.silver`               | Cleaned, typed, business-named tables; personal data masked   |
-- MAGIC | Schema  | `enterprise_lake.finance`              | Generated finance layer: replenishment, payroll, expenses, budget, general ledger |
-- MAGIC | Schema  | `enterprise_lake.gold`                 | Star schemas and financial statements for BI                  |
-- MAGIC
-- MAGIC **Idempotent:** safe to run multiple times (`IF NOT EXISTS`).

-- COMMAND ----------

CREATE CATALOG IF NOT EXISTS enterprise_lake
COMMENT 'Enterprise Lakehouse — Wide World Importers: sales, purchasing, inventory, HR and the general ledger';

-- COMMAND ----------

USE CATALOG enterprise_lake;

-- COMMAND ----------

CREATE SCHEMA IF NOT EXISTS landing COMMENT 'Landing zone: raw source extracts stored in Unity Catalog volumes, untouched';
CREATE SCHEMA IF NOT EXISTS bronze  COMMENT 'Bronze layer: source snapshot as Delta tables, plus lineage columns';
CREATE SCHEMA IF NOT EXISTS silver  COMMENT 'Silver layer: cleaned, typed and business-named tables; personal and banking data masked';
CREATE SCHEMA IF NOT EXISTS finance COMMENT 'Finance layer: generated sub-ledgers and the general ledger built from operations';
CREATE SCHEMA IF NOT EXISTS gold    COMMENT 'Gold layer: dimensional models and financial statements for analytics and BI';

-- COMMAND ----------

CREATE VOLUME IF NOT EXISTS landing.raw_files
COMMENT 'Source extracts. Layout: /wwi/manifest.json and /wwi/<schema>/<Table>/<Table>.parquet';

-- COMMAND ----------

SHOW SCHEMAS IN enterprise_lake;
