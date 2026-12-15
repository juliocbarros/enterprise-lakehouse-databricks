"""End-to-end Spark test: WWI Parquet extract → Bronze → Silver for all 48 tables.

Runs locally on small slices of the real WWI sample database (tests/fixtures/wwi, MIT license) with the same
code the Databricks job runs. Skipped when PySpark is not installed.
"""

import json
from dataclasses import replace
from pathlib import Path

import pytest

pyspark = pytest.importorskip("pyspark")

from pyspark.sql import SparkSession  # noqa: E402
from pyspark.sql import functions as F  # noqa: E402

from common.config import source_tables  # noqa: E402
from common.silver_framework import SilverRunStats, schema_coverage_issues  # noqa: E402
from common.silver_runner import transform  # noqa: E402
from common.silver_specs import SPECS, SPECS_BY_CODE  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "wwi"
FIXTURE_ROWS = {f"{t['schema']}.{t['table']}": t["rows"]
                for t in json.loads((FIXTURES / "fixture_index.json").read_text())["tables"]}
# The fixture keeps 1 of the 3 zero-duration versions of application.people_archive
FIXTURE_DUPLICATES = {"application.people_archive": 1, "application.state_provinces_archive": 0}


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[1]").appName("enterprise-lakehouse-e2e")
        .config("spark.sql.ansi.enabled", "true").config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "1").config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    yield session
    session.stop()


def bronze(spark, code):
    """Same reader and lineage columns as src/bronze/01_load_bronze_snapshot.py."""
    return (
        spark.read.parquet(str(FIXTURES / source_tables()[code].landing_subpath))
        .withColumn("_source_file", F.col("_metadata.file_path"))
        .withColumn("_file_modified_at", F.col("_metadata.file_modification_time"))
        .withColumn("_ingested_at", F.current_timestamp())
        .withColumn("_extract_id", F.lit("test"))
    )


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.code)
def test_every_table_flows_from_bronze_to_silver_without_losing_rows(spark, spec):
    st = source_tables()[spec.code]
    df = bronze(spark, spec.code)
    assert df.count() == FIXTURE_ROWS[f"{st.schema}.{st.table}"]
    assert schema_coverage_issues(spec, df.columns) == []

    if spec.code in FIXTURE_DUPLICATES:
        spec = replace(spec, expected_duplicates=FIXTURE_DUPLICATES[spec.code])
    result = transform(df, spec)
    silver_rows = result.silver.count()
    stats = SilverRunStats(
        code=spec.code,
        bronze_rows=df.count(),
        quarantined_rows=result.quarantine.count(),
        duplicates_removed=result.valid_before_dedup.count() - silver_rows,
        silver_rows=silver_rows,
        expected_duplicates=spec.expected_duplicates,
    )
    assert stats.check() == []
    assert stats.quarantined_rows == 0


def test_types_survive_the_text_round_trip(spark):
    row = transform(bronze(spark, "sales.invoice_lines"), SPECS_BY_CODE["sales.invoice_lines"]).silver.first()
    assert type(row.unit_price).__name__ == "Decimal" and row.quantity > 0
    inv = transform(bronze(spark, "sales.invoices"), SPECS_BY_CODE["sales.invoices"]).silver
    types = dict(inv.dtypes)
    assert types["invoice_date"] == "date" and types["confirmed_delivery_time"] == "timestamp"
    assert types["is_credit_note"] == "boolean"


def test_personal_data_is_masked_and_secrets_dropped(spark):
    people = transform(bronze(spark, "application.people"), SPECS_BY_CODE["application.people"]).silver
    assert "hashed_password" not in people.columns and "photo" not in people.columns
    row = people.filter("email_address IS NOT NULL").first()
    assert len(row.email_address) == 64 and "@" not in row.email_address
    assert row.phone_number is None or len(row.phone_number) <= 4


def test_zero_duration_versions_are_removed_from_history(spark):
    spec = replace(SPECS_BY_CODE["application.people_archive"], expected_duplicates=1)
    silver = transform(bronze(spark, "application.people_archive"), spec).silver
    versions = silver.filter("person_id = 8").orderBy("valid_from").collect()
    assert all(v.valid_to > v.valid_from for v in versions)
    assert silver.groupBy("person_id", "valid_from").count().filter("count > 1").count() == 0
