"""
Export the WideWorldImporters OLTP database (SQL Server) to Parquet files + a manifest.

Why: Databricks Free Edition cannot reach a SQL Server on your machine, so the source is extracted
locally and uploaded to a Unity Catalog volume (same pattern as the previous projects).

What it exports:
    - Every base table in the business schemas: Application, Purchasing, Sales, Warehouse
      (including the *_Archive system-versioned history tables, useful for slowly changing dimensions)
    - geography columns as WKT text (e.g. 'POINT (-86.25 32.38)'), every other column with its native type
Outputs (in --out):
    <schema>/<Table>/<Table>.parquet     one folder per table (the layout Auto Loader expects)
    manifest.json                       row counts, columns, types, primary and foreign keys per table

Requirements (Windows):
    pip install pyodbc pyarrow
    An ODBC driver for SQL Server (the script picks the newest one installed)

Usage:
    python export_wwi_to_parquet.py --server localhost --out "C:\\...\\Dataset WWI\\raw"
    python export_wwi_to_parquet.py --server ".\\SQLEXPRESS" --out raw        (named instance)
    python export_wwi_to_parquet.py --server localhost --user sa --password ... --out raw   (SQL login)
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
import time
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pyodbc

SCHEMAS = ("Application", "Purchasing", "Sales", "Warehouse")

BATCH_ROWS = 200_000  # rows fetched and written at a time (ColdRoomTemperatures_Archive has millions)

# SQL Server type -> Arrow type: the Parquet schema is taken from the source metadata, not inferred from data
FIXED_TYPES = {
    "bit": pa.bool_(), "tinyint": pa.int16(), "smallint": pa.int16(), "int": pa.int32(), "bigint": pa.int64(),
    "float": pa.float64(), "real": pa.float32(), "date": pa.date32(), "time": pa.time64("us"),
    "datetime": pa.timestamp("us"), "datetime2": pa.timestamp("us"), "smalldatetime": pa.timestamp("us"),
    "money": pa.decimal128(19, 4), "smallmoney": pa.decimal128(10, 4),
    "varbinary": pa.binary(), "binary": pa.binary(), "image": pa.binary(),
}
AS_TEXT = {"uniqueidentifier", "datetimeoffset", "geography", "geometry", "hierarchyid", "sql_variant", "xml"}


def arrow_type(col: dict) -> pa.DataType:
    if col["sql_type"] in ("decimal", "numeric"):
        return pa.decimal128(col["precision"], col["scale"])
    return FIXED_TYPES.get(col["sql_type"], pa.string())  # char, varchar, nchar, nvarchar, text + AS_TEXT


def pick_driver(requested: str | None) -> str:
    if requested:
        return requested
    drivers = [d for d in pyodbc.drivers() if "SQL Server" in d]
    preferred = [d for d in drivers if d.startswith("ODBC Driver")]
    if not (preferred or drivers):
        sys.exit("No SQL Server ODBC driver found. Install 'ODBC Driver 18 for SQL Server'.")
    return max(preferred or drivers)


def connect(args) -> pyodbc.Connection:
    driver = pick_driver(args.driver)
    parts = [f"DRIVER={{{driver}}}", f"SERVER={args.server}", f"DATABASE={args.database}"]
    parts += [f"UID={args.user}", f"PWD={args.password}"] if args.user else ["Trusted_Connection=yes"]
    if driver.startswith("ODBC Driver") and int(driver.split()[2]) >= 18:
        parts.append("TrustServerCertificate=yes")  # local instance with a self-signed certificate
    print(f"Connecting with {driver} to {args.server}/{args.database} ...")
    return pyodbc.connect(";".join(parts), autocommit=True)


def fetch(cur, sql: str, *params) -> list[dict]:
    cur.execute(sql, *params)
    names = [c[0] for c in cur.description]
    return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]


def list_tables(cur) -> list[dict]:
    placeholders = ", ".join("?" for _ in SCHEMAS)
    return fetch(cur, f"""
        SELECT s.name AS schema_name, t.name AS table_name, t.object_id,
               t.temporal_type_desc AS temporal_type
        FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id
        WHERE s.name IN ({placeholders}) AND t.is_ms_shipped = 0
        ORDER BY s.name, t.name""", *SCHEMAS)


def table_columns(cur, object_id: int) -> list[dict]:
    return fetch(cur, """
        SELECT c.column_id, c.name, ty.name AS sql_type, c.max_length, c.precision, c.scale,
               c.is_nullable, c.is_identity, c.is_computed,
               CASE WHEN ic.column_id IS NOT NULL THEN 1 ELSE 0 END AS is_primary_key,
               CAST(ep.value AS NVARCHAR(4000)) AS description
        FROM sys.columns c
        JOIN sys.types ty ON ty.user_type_id = c.user_type_id
        LEFT JOIN sys.indexes i ON i.object_id = c.object_id AND i.is_primary_key = 1
        LEFT JOIN sys.index_columns ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id
                                       AND ic.column_id = c.column_id
        -- class 1 = object/column descriptions (class 7 = index descriptions reuse minor_id for the index id)
        LEFT JOIN sys.extended_properties ep ON ep.class = 1 AND ep.major_id = c.object_id
                                             AND ep.minor_id = c.column_id AND ep.name = 'Description'
        WHERE c.object_id = ?
        ORDER BY c.column_id""", object_id)


def table_description(cur, object_id: int) -> str | None:
    rows = fetch(cur, """SELECT CAST(value AS NVARCHAR(4000)) AS d FROM sys.extended_properties
                         WHERE class = 1 AND major_id = ? AND minor_id = 0 AND name = 'Description'""", object_id)
    return rows[0]["d"] if rows else None


def foreign_keys(cur, object_id: int) -> list[dict]:
    return fetch(cur, """
        SELECT fk.name AS constraint_name, pc.name AS column_name,
               rs.name AS ref_schema, rt.name AS ref_table, rc.name AS ref_column
        FROM sys.foreign_keys fk
        JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id = fk.object_id
        JOIN sys.columns pc ON pc.object_id = fkc.parent_object_id AND pc.column_id = fkc.parent_column_id
        JOIN sys.tables rt ON rt.object_id = fkc.referenced_object_id
        JOIN sys.schemas rs ON rs.schema_id = rt.schema_id
        JOIN sys.columns rc ON rc.object_id = fkc.referenced_object_id AND rc.column_id = fkc.referenced_column_id
        WHERE fk.parent_object_id = ?
        ORDER BY fk.name, fkc.constraint_column_id""", object_id)


def select_list(columns: list[dict]) -> str:
    parts = []
    for c in columns:
        name = f"[{c['name']}]"
        if c["sql_type"] in ("geography", "geometry"):
            parts.append(f"{name}.STAsText() AS {name}")
        elif c["sql_type"] in ("hierarchyid", "sql_variant", "xml"):
            parts.append(f"CAST({name} AS NVARCHAR(MAX)) AS {name}")
        else:
            parts.append(name)
    return ", ".join(parts)


def to_arrow(values: list, col: dict, typ: pa.DataType) -> pa.Array:
    if col["sql_type"] in AS_TEXT:
        values = [None if v is None else str(v) for v in values]
    return pa.array(values, type=typ)


def export_table(cur, t: dict, out_dir: Path) -> dict:
    schema, table = t["schema_name"], t["table_name"]
    columns = table_columns(cur, t["object_id"])
    names = [c["name"] for c in columns]
    if len(names) != len(set(names)):
        duplicated = sorted({n for n in names if names.count(n) > 1})
        raise RuntimeError(f"{schema}.{table}: duplicated column metadata {duplicated}")
    started = time.time()
    schema_arrow = pa.schema([pa.field(c["name"], arrow_type(c)) for c in columns])
    target = out_dir / schema.lower() / table / f"{table}.parquet"
    target.parent.mkdir(parents=True, exist_ok=True)

    written = 0
    cur.execute(f"SELECT {select_list(columns)} FROM [{schema}].[{table}]")
    with pq.ParquetWriter(target, schema_arrow, compression="snappy") as writer:
        while rows := cur.fetchmany(BATCH_ROWS):
            arrays = [to_arrow([r[i] for r in rows], c, schema_arrow.field(i).type) for i, c in enumerate(columns)]
            writer.write_table(pa.Table.from_arrays(arrays, schema=schema_arrow))
            written += len(rows)

    count = fetch(cur, f"SELECT COUNT_BIG(*) AS n FROM [{schema}].[{table}]")[0]["n"]
    if count != written:
        raise RuntimeError(f"{schema}.{table}: exported {written} rows but the table has {count}")

    print(f"  {schema}.{table:<32} {count:>10,} rows  {target.stat().st_size / 1e6:7.2f} MB"
          f"  {time.time() - started:5.1f}s")
    return {
        "schema": schema,
        "table": table,
        "temporal_type": t["temporal_type"],
        "is_history_table": t["temporal_type"] == "HISTORY_TABLE",
        "description": table_description(cur, t["object_id"]),
        "rows": count,
        "file": target.relative_to(out_dir).as_posix(),
        "file_bytes": target.stat().st_size,
        "file_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "columns": [
            {k: (bool(v) if k.startswith("is_") else v) for k, v in c.items() if k != "column_id"}
            for c in columns
        ],
        "foreign_keys": foreign_keys(cur, t["object_id"]),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", default="localhost")
    ap.add_argument("--database", default="WideWorldImporters")
    ap.add_argument("--driver", help="ODBC driver name (default: newest SQL Server driver installed)")
    ap.add_argument("--user", help="SQL login (default: Windows authentication)")
    ap.add_argument("--password")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    conn = connect(args)
    cur = conn.cursor()
    version = fetch(cur, "SELECT @@VERSION AS v")[0]["v"].splitlines()[0]
    tables = list_tables(cur)
    print(f"{version}\nExporting {len(tables)} tables to {args.out.resolve()}\n")

    exported = [export_table(cur, t, args.out) for t in tables]
    manifest = {
        "source": {"server": args.server, "database": args.database, "sql_server_version": version},
        "exported_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "schemas": list(SCHEMAS),
        "tables": exported,
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")

    total_rows = sum(t["rows"] for t in exported)
    total_mb = sum(t["file_bytes"] for t in exported) / 1e6
    print(f"\nDone: {len(exported)} tables, {total_rows:,} rows, {total_mb:,.1f} MB -> {args.out / 'manifest.json'}")


if __name__ == "__main__":
    main()
