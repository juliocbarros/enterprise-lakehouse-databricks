import pytest

from common.config import load_manifest, source_tables
from common.silver_specs import SPECS, SPECS_BY_CODE

MANIFEST = {f"{t['schema']}.{t['table']}": t for t in load_manifest()["tables"]}


def source_columns(code: str) -> set[str]:
    st = source_tables()[code]
    return {c["name"] for c in MANIFEST[f"{st.schema}.{st.table}"]["columns"]}


def test_one_spec_per_source_table():
    assert sorted(SPECS_BY_CODE) == sorted(source_tables()) and len(SPECS) == 48


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.code)
def test_spec_is_valid_and_covers_every_source_column(spec):
    spec.validate()
    assert spec.mapped_sources | set(spec.dropped) == source_columns(spec.code)
    assert spec.entity == source_tables()[spec.code].entity


def test_secrets_and_binaries_never_reach_silver():
    for spec in SPECS:
        assert not {"HashedPassword", "Photo", "CompressedSensorData"} & spec.mapped_sources, spec.code


@pytest.mark.parametrize("code", ["application.people", "application.people_archive", "purchasing.suppliers"])
def test_contact_and_banking_data_is_masked(code):
    sensitive = {"EmailAddress", "LogonName", "PhoneNumber", "FaxNumber", "BankAccountNumber", "BankAccountCode"}
    for col in SPECS_BY_CODE[code].columns:
        if col.source in sensitive:
            assert col.pii and col.transform, f"{code}.{col.source} is not masked"


def test_history_tables_are_keyed_by_version():
    spec = SPECS_BY_CODE["sales.customers_archive"]
    assert spec.primary_key == ("customer_id", "valid_from")
    assert spec.dedup_order == ("`valid_to` DESC",)
    assert SPECS_BY_CODE["application.people_archive"].expected_duplicates == 3


def test_money_and_dates_keep_their_types():
    cols = {c.target: c for c in SPECS_BY_CODE["sales.invoice_lines"].columns}
    assert cols["unit_price"].dtype == "decimal(18,2)"
    assert cols["line_profit"].dtype == "decimal(18,2)"
    assert {c.target: c.dtype for c in SPECS_BY_CODE["sales.invoices"].columns}["invoice_date"] == "date"
