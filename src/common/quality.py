"""Bronze gate: reconcile each loaded table with the extract manifest (the extraction contract).

The source is extracted as a full snapshot with a manifest.json that records, per table, the row count measured
with COUNT(*) in SQL Server, the file name and its SHA-256. Bronze must match it exactly (ADR-001).
Pure Python (no Spark) so the rules are unit tested in CI; the notebook only gathers the facts.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TableFacts:
    code: str
    expected_rows: int          # manifest: COUNT(*) in SQL Server at extraction time
    bronze_rows: int
    expected_file: str          # manifest: relative path of the Parquet file
    landed_files: frozenset[str]  # Parquet files found in the table's landing folder
    expected_sha256: str
    actual_sha256: str | None   # None when the file is missing


def reconcile(f: TableFacts) -> list[str]:
    """Human-readable issues; an empty list means the table is reconciled."""
    issues = []
    name = f.expected_file.rsplit("/", 1)[-1]
    if name not in f.landed_files:
        issues.append(f"{f.code}: file {name} missing in the landing volume")
    extra = sorted(f.landed_files - {name})
    if extra:
        issues.append(f"{f.code}: unexpected file(s) in the landing folder: {extra}")
    if f.actual_sha256 is not None and f.actual_sha256 != f.expected_sha256:
        issues.append(f"{f.code}: {name} differs from the extracted file (SHA-256 mismatch)")
    if f.bronze_rows != f.expected_rows:
        issues.append(f"{f.code}: {f.bronze_rows:,} rows in Bronze != {f.expected_rows:,} in the source")
    return issues


def contract_issues(manifest_codes: set[str], configured_codes: set[str]) -> list[str]:
    """The extract and the pipeline must agree on the table list (a new or dropped table is a contract change)."""
    issues = []
    new = sorted(manifest_codes - configured_codes)
    gone = sorted(configured_codes - manifest_codes)
    if new:
        issues.append(f"tables in the extract but not in the pipeline: {new}")
    if gone:
        issues.append(f"tables expected by the pipeline but missing in the extract: {gone}")
    return issues
