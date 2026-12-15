"""Spark execution of a Silver TableSpec (used by the Silver notebook and by local smoke tests)."""

from __future__ import annotations

from dataclasses import dataclass

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from common.silver_framework import (
    TableSpec,
    dedup_window_sql,
    derived_exprs,
    silver_output_columns,
    stage_exprs,
    typed_exprs,
)


@dataclass
class SilverResult:
    silver: DataFrame       # clean, typed, deduplicated rows
    quarantine: DataFrame   # rows that failed data quality rules
    valid_before_dedup: DataFrame


def transform(bronze: DataFrame, spec: TableSpec) -> SilverResult:
    typed = (
        bronze.selectExpr(*stage_exprs(spec))
        .selectExpr(*typed_exprs(spec))
        .selectExpr(*derived_exprs(spec))
    )

    quarantine = typed.filter(F.size("_dq_errors") > 0).select(
        F.lit(spec.entity).alias("entity"),
        F.col("_raw_record").alias("raw_record"),
        F.col("_dq_errors").alias("dq_errors"),
        F.col("_source_file").alias("source_file"),
        F.current_timestamp().alias("quarantined_at"),
    )

    valid = typed.filter(F.size("_dq_errors") == 0)

    silver = (
        valid.withColumn("_rn", F.expr(dedup_window_sql(spec)))
        .filter("_rn = 1")
        .select(*[F.col(f"`{c}`") for c in silver_output_columns(spec)])
        .withColumn("_silver_processed_at", F.current_timestamp())
    )
    return SilverResult(silver=silver, quarantine=quarantine, valid_before_dedup=valid)
