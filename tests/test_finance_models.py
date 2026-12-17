"""Unit tests for the finance layer registry, SQL rendering and assumptions (no Spark)."""

import re
from pathlib import Path

import pytest

from common import finance_assumptions as A
from common.finance_models import (
    ACCOUNTS,
    CHART_OF_ACCOUNTS,
    MODELS,
    MODELS_BY_NAME,
    build_controls,
    render_params,
    render_sql,
    sql_files,
)

SQL_DIR = Path(__file__).resolve().parents[1] / "src" / "finance" / "sql"
FILES = sql_files(SQL_DIR)


def test_every_sql_file_has_a_registered_model_in_the_same_order():
    assert list(FILES) == [m.name for m in MODELS]


@pytest.mark.parametrize("name", list(FILES))
def test_sql_renders_without_leftover_placeholders(name):
    sql = render_sql(FILES[name].read_text(), "enterprise_lake")
    assert not re.search(r"\{[a-z_0-9]+\}", sql)


@pytest.mark.parametrize("name", list(FILES))
def test_models_are_single_select_statements(name):
    body = "\n".join(ln for ln in FILES[name].read_text().splitlines() if not ln.strip().startswith("--"))
    assert ";" not in body
    assert body.lstrip().upper().startswith(("SELECT", "WITH"))


@pytest.mark.parametrize("name", list(FILES))
def test_models_only_read_silver_and_finance_models_built_earlier(name):
    sql = FILES[name].read_text()
    order = list(FILES)
    for ref in re.findall(r"\{catalog\}\.finance\.([a-z_]+)", sql):
        assert ref in order[: order.index(name)], f"{name} reads {ref} before it is built"
    assert not re.search(r"\{catalog\}\.(bronze|gold)\.", sql)


def test_render_rejects_unknown_placeholders():
    with pytest.raises(KeyError, match="nope"):
        render_sql("SELECT {nope}", "c")


def test_render_uses_the_catalog_and_assumptions():
    sql = render_sql(FILES["gl_tax"].read_text(), "my_cat")
    assert "my_cat.finance.gl_operational" in sql
    assert str(A.INCOME_TAX_RATE) in sql


def test_chart_of_accounts_is_consistent():
    accounts = [a[0] for a in CHART_OF_ACCOUNTS]
    assert len(accounts) == len(set(accounts))
    for account, _, account_type, statement, normal, _ in CHART_OF_ACCOUNTS:
        assert statement == ("BS" if account < "4000" else "PL")
        assert normal in ("D", "C")
        if account_type in ("Revenue", "Liability", "Equity", "Contra-asset"):
            assert normal == "C", account


def test_assumptions_reference_known_accounts_and_departments():
    for e in A.EXPENSES:
        assert e.account in ACCOUNTS and e.department in A.DEPARTMENTS
        assert e.driver in {"fixed_monthly", "per_invoice", "per_chiller_unit", "pct_revenue", "pct_cash_received"}
    for a in A.VOLUME_DRIVEN_ACCOUNTS:
        assert a in ACCOUNTS
    for c in A.ASSET_CLASSES:
        assert c.department in A.DEPARTMENTS and c.useful_life_years > 0
    for p in A.STAFF_POOLS:
        assert p.department in A.DEPARTMENTS and p.units_per_fte > 0
    assert set(A.EMPLOYEE_DEPARTMENT.values()) <= set(A.DEPARTMENTS)


def test_reference_tables_escape_quotes():
    sql = A.sql_values([("O'Hara", 1)], ["name", "n"])
    assert "'O''Hara'" in sql


def test_reference_tables_are_rendered():
    params = render_params("c")
    assert "VALUES" in params["ref_chart_of_accounts"]
    assert params["ref_chart_of_accounts"].count("(") >= len(CHART_OF_ACCOUNTS)


def test_controls_cover_keys_and_ledger_reconciliations():
    gl = {c.name for c in build_controls(MODELS_BY_NAME["gl_journal_line"], "c")}
    assert {"primary_key_unique", "control:every_journal_balances", "control:revenue_equals_invoiced_sales",
            "control:ar_equals_open_customer_balances", "control:inventory_equals_stock_at_standard_cost",
            "control:ap_equals_unpaid_bills"} <= gl
    tb = {c.name for c in build_controls(MODELS_BY_NAME["trial_balance_monthly"], "c")}
    assert {"control:trial_balance_is_zero_every_month", "control:cash_never_negative"} <= tb


def test_controls_are_fully_rendered():
    for model in MODELS:
        for control in build_controls(model, "my_cat"):
            assert "{" not in control.sql, (control.model, control.name)
            assert control.sql.upper().startswith("SELECT")
