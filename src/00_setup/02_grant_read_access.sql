-- Databricks notebook source
-- MAGIC %md
-- MAGIC # 02 · Setup — Read access for analysts and dashboards
-- MAGIC
-- MAGIC Silver and Gold tables are created by the pipeline, which runs as a **service principal** (ADR-005).
-- MAGIC In Unity Catalog the creator owns a table, so nobody else can read it until access is granted —
-- MAGIC not even the catalog owner.
-- MAGIC
-- MAGIC Run this **once**, after the first pipeline run, as the catalog owner. A grant on the catalog is inherited
-- MAGIC by every current and future schema and table, so new Gold tables are readable without further grants.
-- MAGIC
-- MAGIC | Principal | Privileges | Why |
-- MAGIC |---|---|---|
-- MAGIC | Analysts / dashboard authors | `USE CATALOG`, `USE SCHEMA`, `SELECT` | Read only: data changes only through the pipeline (PR → CI → CD) |
-- MAGIC | Pipeline service principal | read + write (see ADR-005) | The only identity that creates or modifies tables |

-- COMMAND ----------

-- Who am I? Use the returned value (usually your email) as the principal below.
SELECT current_user() AS principal;

-- COMMAND ----------

-- Replace the principal with a user email or, preferably, a group such as `analysts`.
GRANT USE CATALOG, USE SCHEMA, SELECT ON CATALOG enterprise_lake TO `analyst@example.com`;

-- COMMAND ----------

SHOW GRANTS ON CATALOG enterprise_lake;
