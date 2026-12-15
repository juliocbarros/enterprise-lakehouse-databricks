# Data extraction and upload

The source data is **not** stored in this repository (only small test slices under `tests/fixtures`).

## 1. Restore the source database

Restore **WideWorldImporters-Full.bak** (Microsoft sample databases, MIT license) on a SQL Server 2016+ instance:
[Wide World Importers sample databases](https://learn.microsoft.com/en-us/sql/samples/wide-world-importers-what-is).

## 2. Extract to Parquet

```powershell
pip install pyodbc pyarrow
python scripts/export_wwi_to_parquet.py --server localhost --out "<path>\Dataset WWI\raw"
```

The script exports the 48 tables of the Application, Purchasing, Sales and Warehouse schemas and writes
`manifest.json` (row counts checked against `COUNT(*)`, columns, keys, foreign keys, SHA-256 of every file).
Use `--server ".\SQLEXPRESS"` for a named instance or `--user` / `--password` for a SQL login.

## 3. Create the Unity Catalog objects

Run [`src/00_setup/01_create_catalog_schemas_volume.sql`](../src/00_setup/01_create_catalog_schemas_volume.sql).

## 4. Upload

```powershell
winget install Databricks.DatabricksCLI
databricks auth login --host https://<your-workspace>.cloud.databricks.com
.\scripts\upload_to_volume.ps1 -SourceDir "<path>\Dataset WWI\raw"
```

Resulting layout:

```
/Volumes/enterprise_lake/landing/raw_files/wwi/
├── manifest.json
├── application/Cities/Cities.parquet
├── ...
└── warehouse/VehicleTemperatures/VehicleTemperatures.parquet
```

## 5. Refresh the committed manifest (only when the source schema changes)

```powershell
Copy-Item "<path>\Dataset WWI\raw\manifest.json" docs\source\wwi_manifest.json
python scripts/generate_silver_specs.py
python scripts/generate_silver_docs.py
```
