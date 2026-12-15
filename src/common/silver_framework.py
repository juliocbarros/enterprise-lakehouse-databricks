"""Metadata-driven Silver framework.

Each source table is described by a `TableSpec` (column mapping, types, keys, dedup and PII rules).
This module turns a spec into Spark SQL expressions. It has no Spark dependency, so every rule
is unit tested in CI; the Silver notebook only executes the generated expressions.

Processing steps for one table:
  1. stage  - clean every mapped source column (trim, '' and 'NULL' -> null)
  2. typed  - cast / parse / mask into business-named columns + collect data quality errors
  3. derive - add derived columns computed from typed columns
  4. split  - rows with errors go to quarantine, the rest continue
  5. dedup  - keep one row per primary key (deterministic order)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

STAGE_PREFIX = "src__"
LINEAGE_COLUMNS = ("_source_file", "_ingested_at")
BRONZE_METADATA_COLUMNS = {"_source_file", "_file_modified_at", "_ingested_at", "_rescued_data", "_extract_id"}

_SNAKE_CASE = re.compile(r"^[a-z][a-z0-9_]*$")
_DECIMAL = re.compile(r"^decimal\((\d+),\s*(\d+)\)$")
_SIMPLE_TYPES = {"string", "smallint", "int", "bigint", "double", "boolean", "date", "timestamp"}

# --- PII masking templates ({c} = cleaned source column) --------------------------------------------
MASK_LAST4 = "right(regexp_replace({c}, '[^0-9A-Za-z]', ''), 4)"
MASK_HASH = "sha2({c}, 256)"

# --- Typed sources (Parquet) --------------------------------------------------------------------------
# The stage step turns every value into trimmed text, so dates and timestamps that arrived typed are
# parsed back from their canonical text form ('2016-05-31', '2016-05-31 12:00:00.123456').
DATE_NATIVE = "try_cast({c} AS DATE)"
TIMESTAMP_NATIVE = "try_cast({c} AS TIMESTAMP)"
ISO_DATE = "yyyy-MM-dd"


@dataclass(frozen=True)
class Col:
    source: str                    # column name in Bronze (source system)
    target: str                    # business name in Silver
    dtype: str = "string"          # Spark SQL type of the target column
    fmt: str | None = None         # source format for date / timestamp parsing
    transform: str | None = None   # custom SQL template using {c}; overrides dtype-based casting
    pii: str | None = None         # masking applied, for documentation (e.g. "initial", "hash")


@dataclass(frozen=True)
class TableSpec:
    code: str
    entity: str
    primary_key: tuple[str, ...]                     # target column names
    columns: tuple[Col, ...]
    dropped: tuple[str, ...] = ()                    # source columns intentionally not carried to Silver
    derived: tuple[tuple[str, str], ...] = ()        # (target name, SQL over typed columns)
    dedup_order: tuple[str, ...] = ()                # extra ORDER BY terms before the lineage tie-breakers
    expected_duplicates: int | None = 0              # known duplicate rows on the key (None = not checked)
    notes: str = ""

    # -- helpers ------------------------------------------------------------------------------------
    @property
    def mapped_sources(self) -> set[str]:
        return {c.source for c in self.columns}

    @property
    def targets(self) -> list[str]:
        return [c.target for c in self.columns] + [name for name, _ in self.derived]

    def validate(self) -> None:
        """Raise ValueError if the spec is internally inconsistent."""
        errors = []
        targets = self.targets
        if len(targets) != len(set(targets)):
            errors.append("duplicate target column names")
        bad = [t for t in targets if not _SNAKE_CASE.match(t)]
        if bad:
            errors.append(f"target names not snake_case: {bad}")
        overlap = self.mapped_sources & set(self.dropped)
        if overlap:
            errors.append(f"columns both mapped and dropped: {sorted(overlap)}")
        if len(self.mapped_sources) != len(self.columns):
            errors.append("a source column is mapped more than once")
        missing_pk = [k for k in self.primary_key if k not in targets]
        if not self.primary_key or missing_pk:
            errors.append(f"primary key not in targets: {missing_pk or '(empty)'}")
        for c in self.columns:
            if not is_valid_type(c.dtype):
                errors.append(f"{c.source}: unsupported type {c.dtype}")
            if c.dtype in ("date", "timestamp") and not c.fmt and not c.transform:
                errors.append(f"{c.source}: {c.dtype} needs a source format")
        if errors:
            raise ValueError(f"{self.code}: " + "; ".join(errors))


def is_valid_type(dtype: str) -> bool:
    return dtype in _SIMPLE_TYPES or bool(_DECIMAL.match(dtype))


def _q(name: str) -> str:
    return f"`{name}`"


def stage_column(source: str) -> str:
    return f"{STAGE_PREFIX}{source}"


# --- Step 1: stage ----------------------------------------------------------------------------------
def clean_expr(source: str) -> str:
    """Trim and turn empty strings and the literal text 'NULL' into real nulls."""
    return f"nullif(nullif(trim({_q(source)}), ''), 'NULL') AS {_q(stage_column(source))}"


def stage_exprs(spec: TableSpec) -> list[str]:
    return [clean_expr(c.source) for c in spec.columns] + [_q(c) for c in LINEAGE_COLUMNS]


# --- Step 2: typed ----------------------------------------------------------------------------------
def value_expr(col: Col) -> str:
    """SQL expression producing the target value from the cleaned stage column."""
    c = _q(stage_column(col.source))
    if col.transform:
        return col.transform.format(c=c)
    if col.dtype == "string":
        return c
    if col.dtype == "timestamp":
        return f"try_to_timestamp({c}, '{col.fmt}')"
    if col.dtype == "date":
        return f"to_date(try_to_timestamp({c}, '{col.fmt}'))"
    m = _DECIMAL.match(col.dtype)
    if m:
        scale = int(m.group(2))
        return f"cast(round(try_cast({c} AS DECIMAL(28,10)), {scale}) AS {col.dtype.upper()})"
    return f"try_cast({c} AS {col.dtype.upper()})"


def dq_checks(spec: TableSpec) -> list[str]:
    """One CASE expression per rule; each yields an error label or NULL."""
    checks = []
    for col in spec.columns:
        expr = value_expr(col)
        c = _q(stage_column(col.source))
        if col.target in spec.primary_key:
            checks.append(f"CASE WHEN ({expr}) IS NULL THEN 'missing_key:{col.target}' END")
        elif col.dtype != "string" or col.transform:
            checks.append(f"CASE WHEN {c} IS NOT NULL AND ({expr}) IS NULL THEN 'invalid_value:{col.target}' END")
    return checks


def typed_exprs(spec: TableSpec) -> list[str]:
    values = [f"{value_expr(c)} AS {_q(c.target)}" for c in spec.columns]
    lineage = [_q(c) for c in LINEAGE_COLUMNS]
    raw = ", ".join(_q(stage_column(c.source)) for c in spec.columns)
    errors = f"filter(array({', '.join(dq_checks(spec))}), x -> x IS NOT NULL) AS `_dq_errors`"
    return values + lineage + [f"to_json(struct({raw})) AS `_raw_record`", errors]


# --- Step 3: derive ---------------------------------------------------------------------------------
def derived_exprs(spec: TableSpec) -> list[str]:
    return ["*"] + [f"{expr} AS {_q(name)}" for name, expr in spec.derived]


# --- Step 5: dedup ----------------------------------------------------------------------------------
def dedup_window_sql(spec: TableSpec) -> str:
    """ROW_NUMBER() expression: 1 = row kept for its primary key."""
    partition = ", ".join(_q(k) for k in spec.primary_key)
    order = list(spec.dedup_order) + ["`_ingested_at` DESC", "`_source_file` DESC"]
    return f"row_number() OVER (PARTITION BY {partition} ORDER BY {', '.join(order)})"


def silver_output_columns(spec: TableSpec) -> list[str]:
    return spec.targets + list(LINEAGE_COLUMNS)


# --- Runtime guard ----------------------------------------------------------------------------------
def schema_coverage_issues(spec: TableSpec, bronze_columns: list[str]) -> list[str]:
    """Every Bronze data column must be mapped or explicitly dropped (protects against silent loss)."""
    data_cols = set(bronze_columns) - BRONZE_METADATA_COLUMNS
    accounted = spec.mapped_sources | set(spec.dropped)
    issues = []
    unknown = sorted(data_cols - accounted)
    if unknown:
        issues.append(f"{spec.code}: Bronze columns not mapped nor dropped: {unknown}")
    missing = sorted(spec.mapped_sources - data_cols)
    if missing:
        issues.append(f"{spec.code}: mapped columns missing in Bronze: {missing}")
    return issues


@dataclass
class SilverRunStats:
    code: str
    bronze_rows: int
    quarantined_rows: int
    duplicates_removed: int
    silver_rows: int
    expected_duplicates: int | None = None
    issues: list[str] = field(default_factory=list)

    def check(self) -> list[str]:
        issues = []
        total = self.silver_rows + self.quarantined_rows + self.duplicates_removed
        if total != self.bronze_rows:
            issues.append(
                f"{self.code}: rows not conserved: bronze {self.bronze_rows:,} != silver {self.silver_rows:,}"
                f" + quarantine {self.quarantined_rows:,} + duplicates {self.duplicates_removed:,}"
            )
        if self.expected_duplicates is not None and self.duplicates_removed != self.expected_duplicates:
            issues.append(
                f"{self.code}: duplicates removed {self.duplicates_removed:,}"
                f" != expected {self.expected_duplicates:,}"
            )
        return issues
