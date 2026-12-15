from common.quality import TableFacts, contract_issues, reconcile


def facts(**overrides) -> TableFacts:
    base = dict(
        code="sales.invoices",
        expected_rows=70_510,
        bronze_rows=70_510,
        expected_file="sales/Invoices/Invoices.parquet",
        landed_files=frozenset({"Invoices.parquet"}),
        expected_sha256="abc",
        actual_sha256="abc",
    )
    base.update(overrides)
    return TableFacts(**base)


def test_reconciled_table_has_no_issues():
    assert reconcile(facts()) == []


def test_missing_file_is_reported():
    issues = reconcile(facts(landed_files=frozenset(), actual_sha256=None, bronze_rows=0))
    assert any("missing" in i for i in issues) and any("rows in Bronze" in i for i in issues)


def test_extra_file_in_table_folder_is_reported():
    issues = reconcile(facts(landed_files=frozenset({"Invoices.parquet", "old.parquet"})))
    assert issues == ["sales.invoices: unexpected file(s) in the landing folder: ['old.parquet']"]


def test_changed_file_is_reported():
    assert any("SHA-256" in i for i in reconcile(facts(actual_sha256="xyz")))


def test_row_count_mismatch_is_reported():
    assert any("!=" in i for i in reconcile(facts(bronze_rows=70_000)))


def test_contract_change_is_reported_both_ways():
    issues = contract_issues({"Sales.Invoices", "Sales.NewTable"}, {"Sales.Invoices", "Sales.Orders"})
    assert any("Sales.NewTable" in i for i in issues) and any("Sales.Orders" in i for i in issues)
    assert contract_issues({"A.B"}, {"A.B"}) == []
