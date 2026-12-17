"""End-to-end Spark test of the finance layer: fixture Silver → every finance model → controls.

Builds Silver from the WWI fixtures (same code as the job), then renders and runs every SQL model in
src/finance/sql and every control declared in common.finance_models. The full-data run is documented in
docs/finance_layer_design.md (validation section). Skipped when PySpark is not installed.
"""

import shutil
from pathlib import Path

import pytest

pyspark = pytest.importorskip("pyspark")

from pyspark.sql import SparkSession  # noqa: E402
from pyspark.sql import functions as F  # noqa: E402

from common.config import source_tables  # noqa: E402
from common.finance_models import MODELS_BY_NAME, build_controls, render_sql, sql_files  # noqa: E402
from common.silver_runner import transform  # noqa: E402
from common.silver_specs import SPECS  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "wwi"
SQL = sql_files(ROOT / "src" / "finance" / "sql")
CATALOG = "spark_catalog"

# Controls that only hold on the full extract:
# - the fixture keeps a few customer payments, while WWI's open balances reflect every payment in the source;
# - a few dozen invoices cannot pay a full-size company's rent and payroll, so the fixture company runs out of cash.
FULL_DATA_ONLY = {
    ("gl_journal_line", "control:ar_equals_open_customer_balances"),
    ("trial_balance_monthly", "control:cash_never_negative"),
}


@pytest.fixture(scope="module")
def spark(tmp_path_factory):
    warehouse = tmp_path_factory.mktemp("warehouse")
    session = (
        SparkSession.builder.master("local[1]").appName("enterprise-lakehouse-finance")
        .config("spark.sql.ansi.enabled", "true").config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "1").config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.warehouse.dir", str(warehouse))
        .getOrCreate()
    )
    session.sql("CREATE DATABASE IF NOT EXISTS silver")
    session.sql("CREATE DATABASE IF NOT EXISTS finance")
    for spec in SPECS:
        bronze = (
            session.read.parquet(str(FIXTURES / source_tables()[spec.code].landing_subpath))
            .withColumn("_source_file", F.col("_metadata.file_path"))
            .withColumn("_file_modified_at", F.col("_metadata.file_modification_time"))
            .withColumn("_ingested_at", F.current_timestamp())
            .withColumn("_extract_id", F.lit("test"))
        )
        transform(bronze, spec).silver.write.mode("overwrite").saveAsTable(f"silver.{spec.entity}")
    for name, path in SQL.items():
        session.sql(render_sql(path.read_text(), CATALOG)).write.mode("overwrite").saveAsTable(f"finance.{name}")
    yield session
    session.stop()
    shutil.rmtree(warehouse, ignore_errors=True)


def scalar(spark, sql):
    return spark.sql(sql).first()[0]


@pytest.mark.parametrize("name", list(SQL))
def test_every_model_builds_and_passes_its_controls(spark, name):
    assert spark.table(f"finance.{name}").count() > 0
    failing = {
        c.name: n
        for c in build_controls(MODELS_BY_NAME[name], CATALOG)
        if (name, c.name) not in FULL_DATA_ONLY and (n := scalar(spark, c.sql))
    }
    assert failing == {}


def test_ledger_balances_and_trial_balance_is_zero(spark):
    assert scalar(spark, "SELECT sum(debit) - sum(credit) FROM finance.gl_journal_line") == 0
    assert scalar(spark, "SELECT max(abs(b)) FROM (SELECT sum(closing_balance) b FROM finance.trial_balance_monthly "
                         "GROUP BY month_start)") == 0


def test_every_invoice_posts_revenue_tax_receivable_and_cost(spark):
    invoices = scalar(spark, "SELECT count(*) FROM silver.invoice")
    posted = scalar(spark, "SELECT count(DISTINCT document_id) FROM finance.gl_journal_line "
                           "WHERE source = 'SALES_INVOICE' AND account = '4000'")
    assert posted == invoices


def test_opening_balance_is_funded_by_capital(spark):
    rows = {r.account: r.amount for r in spark.sql(
        "SELECT account, sum(debit - credit) AS amount FROM finance.gl_journal_line "
        "WHERE source = 'OPENING_BALANCE' GROUP BY account").collect()}
    assert set(rows) == {"1000", "1200", "1500", "3000"}
    assert rows["3000"] == -(rows["1000"] + rows["1200"] + rows["1500"])


def test_generated_rows_are_flagged(spark):
    for table in ("replenishment_receipt", "supplier_bill", "payroll_monthly", "expense_bill"):
        assert scalar(spark, f"SELECT count(*) FROM finance.{table} WHERE NOT is_generated") == 0


def test_build_is_deterministic(spark):
    first = spark.table("finance.expense_bill").select("bill_id", "amount")
    again = spark.sql(render_sql(SQL["expense_bill"].read_text(), CATALOG)).select("bill_id", "amount")
    assert first.exceptAll(again).count() == 0 and again.exceptAll(first).count() == 0
