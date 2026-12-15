"""Generate src/common/silver_specs.py from the extract manifest (docs/source/wwi_manifest.json).

The WWI source has 48 tables and ~560 columns: the mechanical part of the Silver contract (names, types, keys)
is generated from the database metadata, and every **decision** (dropped columns, masking, renames) lives in the
explicit rule tables below, so it is reviewed in code. Re-run after a new extract:

    python scripts/generate_silver_specs.py            # writes the file
    python scripts/generate_silver_specs.py --check    # CI: fails if the committed file is stale
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from common.config import MANIFEST_PATH, SourceTable, snake_case, source_tables  # noqa: E402

OUT = ROOT / "src" / "common" / "silver_specs.py"

# --- Decisions ---------------------------------------------------------------------------------------------------
# Columns never carried to Silver: secrets, binaries and full-text helper columns computed by the database
DROPPED = {
    "HashedPassword": "secret (password hash)",
    "Photo": "binary, empty in the source",
    "SearchName": "computed full-text helper",
    "SearchDetails": "computed full-text helper",
    "CompressedSensorData": "binary sensor payload (FullSensorData keeps the readable version)",
}
# Personal / banking data masked in Silver: column -> (template constant, pii label)
MASKED = {
    "EmailAddress": ("MASK_HASH", "sha-256 hash"),
    "LogonName": ("MASK_HASH", "sha-256 hash"),
    "PhoneNumber": ("MASK_LAST4", "last 4 digits"),
    "FaxNumber": ("MASK_LAST4", "last 4 digits"),
    "BankAccountNumber": ("MASK_LAST4", "last 4 digits"),
    "BankAccountCode": ("MASK_LAST4", "last 4 digits"),
}
# People and suppliers are organizations' contacts and employees; customers' phone numbers are business lines
MASKED_TABLES = {"Application.People", "Purchasing.Suppliers"}
# History (*_Archive) tables: one row per previous version -> key = business key + valid_from.
# SQL Server keeps zero-duration versions (valid_from = valid_to) when a row is updated twice in one transaction:
# they were never visible, so the version with the latest valid_to wins (ADR-003).
HISTORY_KEY_SUFFIX = ("ValidFrom",)
HISTORY_DEDUP_ORDER = ("`valid_to` DESC",)
ZERO_DURATION_VERSIONS = {"application.people_archive": 3, "application.state_provinces_archive": 2}

INT_TYPES = {"int": "int", "smallint": "int", "tinyint": "int", "bigint": "bigint", "bit": "boolean",
             "float": "double", "real": "double"}


def dtype_and_transform(col: dict) -> tuple[str, str | None]:
    t = col["sql_type"]
    if t in INT_TYPES:
        return INT_TYPES[t], None
    if t in ("decimal", "numeric"):
        return f"decimal({col['precision']},{col['scale']})", None
    if t == "money":
        return "decimal(19,4)", None
    if t == "date":
        return "date", "DATE_NATIVE"
    if t in ("datetime2", "datetime", "smalldatetime"):
        return "timestamp", "TIMESTAMP_NATIVE"
    return "string", None  # (n)varchar, char, geography (WKT text), uniqueidentifier


def render_table(st: SourceTable, columns: list[dict]) -> str:
    key = f"{st.schema}.{st.table.removesuffix('_Archive')}"
    lines, dropped = [], []
    for c in columns:
        name = c["name"]
        if name in DROPPED or c["sql_type"] in ("varbinary", "binary", "image"):
            dropped.append(name)
            continue
        dtype, transform = dtype_and_transform(c)
        args = [repr(name), repr(snake_case(name))]
        if dtype != "string":
            args.append(repr(dtype))
        if transform:
            args.append(f"transform={transform}")
        if name in MASKED and key in MASKED_TABLES:
            const, label = MASKED[name]
            args.append(f"transform={const}")
            args.append(f"pii={label!r}")
        lines.append(f"            Col({', '.join(args)}),")
    if st.is_history:
        pk_source = [*source_tables()[st.code.removesuffix("_archive")].primary_key, *HISTORY_KEY_SUFFIX]
    else:
        pk_source = list(st.primary_key)
    pk = tuple(snake_case(k) for k in pk_source)
    notes = (st.description or "").replace('"', "'")
    out = [
        "    TableSpec(",
        f"        code={st.code!r},",
        f"        entity={st.entity!r},",
        f"        primary_key={pk!r},",
        "        columns=(",
        *lines,
        "        ),",
    ]
    if dropped:
        out.append(f"        dropped={tuple(dropped)!r},")
    if st.is_history:
        out.append(f"        dedup_order={HISTORY_DEDUP_ORDER!r},")
        out.append(f"        expected_duplicates={ZERO_DURATION_VERSIONS.get(st.code, 0)},")
    out += [f"        notes={notes!r},", "    ),"]
    return "\n".join(out)


def render() -> str:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    by_name = {f"{t['schema']}.{t['table']}": t for t in manifest["tables"]}
    tables = source_tables()
    blocks = []
    for code in sorted(tables, key=lambda c: (tables[c].is_history, c)):
        st = tables[code]
        blocks.append(render_table(st, by_name[f"{st.schema}.{st.table}"]["columns"]))
    header = '''"""Silver specifications: one TableSpec per WWI source table.

GENERATED by scripts/generate_silver_specs.py from docs/source/wwi_manifest.json — do not edit by hand.
Decisions (dropped and masked columns) are declared in the generator; see docs/silver_data_model.md.
"""

from common.silver_framework import (
    DATE_NATIVE,
    MASK_HASH,
    MASK_LAST4,
    TIMESTAMP_NATIVE,
    Col,
    TableSpec,
)

SPECS: list[TableSpec] = [
'''
    return header + "\n".join(blocks) + "\n]\n\nSPECS_BY_CODE: dict[str, TableSpec] = {s.code: s for s in SPECS}\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    content = render()
    if args.check:
        if OUT.read_text(encoding="utf-8") != content:
            sys.exit("silver_specs.py is stale: run python scripts/generate_silver_specs.py")
        print("silver_specs.py is up to date")
        return
    OUT.write_text(content, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
