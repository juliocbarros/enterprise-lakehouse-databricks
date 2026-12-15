import pytest

from common.silver_framework import (
    ISO_DATE,
    MASK_HASH,
    TIMESTAMP_NATIVE,
    Col,
    SilverRunStats,
    TableSpec,
    clean_expr,
    dedup_window_sql,
    dq_checks,
    schema_coverage_issues,
    typed_exprs,
    value_expr,
)


def spec(**overrides) -> TableSpec:
    base = dict(
        code="TEST",
        entity="test",
        primary_key=("id",),
        columns=(
            Col("ID", "id"),
            Col("AMT", "amount", "decimal(12,2)"),
            Col("DT", "event_date", "date", ISO_DATE),
            Col("EMAIL", "email_hash", transform=MASK_HASH, pii="sha-256 hash"),
        ),
    )
    base.update(overrides)
    return TableSpec(**base)


def test_clean_expr_turns_blank_and_null_text_into_nulls():
    assert clean_expr("street") == "nullif(nullif(trim(`street`), ''), 'NULL') AS `src__street`"


@pytest.mark.parametrize(
    "col, expected",
    [
        (Col("A", "a"), "`src__A`"),
        (Col("A", "a", "smallint"), "try_cast(`src__A` AS SMALLINT)"),
        (Col("A", "a", "date", "yyyy-MM-dd"), "to_date(try_to_timestamp(`src__A`, 'yyyy-MM-dd'))"),
        (Col("A", "a", "double"), "try_cast(`src__A` AS DOUBLE)"),
        (Col("A", "a", "timestamp", "yyyy-MM-dd HH:mm:ss"), "try_to_timestamp(`src__A`, 'yyyy-MM-dd HH:mm:ss')"),
        (Col("A", "a", "decimal(12,2)"), "cast(round(try_cast(`src__A` AS DECIMAL(28,10)), 2) AS DECIMAL(12,2))"),
        (Col("A", "a", transform="lpad({c}, 3, '0')"), "lpad(`src__A`, 3, '0')"),
        (Col("A", "a", "timestamp", transform=TIMESTAMP_NATIVE), "try_cast(`src__A` AS TIMESTAMP)"),
    ],
)
def test_value_expr_by_type(col, expected):
    assert value_expr(col) == expected


def test_dq_checks_cover_keys_and_typed_columns_but_not_plain_strings():
    checks = dq_checks(spec(columns=spec().columns + (Col("TXT", "free_text"),)))
    joined = " ".join(checks)
    assert "missing_key:id" in joined
    assert "invalid_value:amount" in joined
    assert "invalid_value:event_date" in joined
    assert "invalid_value:email_hash" in joined
    assert "free_text" not in joined


def test_typed_exprs_carry_lineage_raw_record_and_errors():
    exprs = typed_exprs(spec())
    assert "`_source_file`" in exprs and "`_ingested_at`" in exprs
    assert any(e.endswith("AS `_raw_record`") for e in exprs)
    assert any(e.endswith("AS `_dq_errors`") for e in exprs)


def test_dedup_order_puts_spec_terms_before_lineage_tiebreakers():
    sql = dedup_window_sql(spec(primary_key=("id",), dedup_order=("`amount` DESC",)))
    assert sql == (
        "row_number() OVER (PARTITION BY `id` ORDER BY `amount` DESC, `_ingested_at` DESC, `_source_file` DESC)"
    )


def test_validate_rejects_inconsistent_specs():
    with pytest.raises(ValueError, match="primary key"):
        spec(primary_key=("nope",)).validate()
    with pytest.raises(ValueError, match="both mapped and dropped"):
        spec(dropped=("AMT",)).validate()
    with pytest.raises(ValueError, match="needs a source format"):
        spec(columns=(Col("ID", "id"), Col("D", "d", "date"))).validate()
    with pytest.raises(ValueError, match="snake_case"):
        spec(columns=(Col("ID", "id"), Col("X", "BadName"))).validate()
    with pytest.raises(ValueError, match="unsupported type"):
        spec(columns=(Col("ID", "id"), Col("X", "x", "varchar(10)"))).validate()


def test_schema_guard_flags_unmapped_and_missing_columns():
    s = spec(dropped=("SECRET",))
    bronze = ["ID", "AMT", "DT", "EMAIL", "SECRET", "_source_file", "_ingested_at", "_extract_id"]
    assert schema_coverage_issues(s, bronze) == []
    issues = schema_coverage_issues(s, ["ID", "AMT", "EMAIL", "SECRET", "NEW_COL"])
    assert any("NEW_COL" in i for i in issues)
    assert any("DT" in i for i in issues)


def test_run_stats_conservation_and_expected_duplicates():
    ok = SilverRunStats("X", bronze_rows=100, quarantined_rows=2, duplicates_removed=3, silver_rows=95,
                        expected_duplicates=3)
    assert ok.check() == []
    lost = SilverRunStats("X", bronze_rows=100, quarantined_rows=0, duplicates_removed=0, silver_rows=99)
    assert any("not conserved" in i for i in lost.check())
    dup = SilverRunStats("X", bronze_rows=10, quarantined_rows=0, duplicates_removed=1, silver_rows=9,
                         expected_duplicates=0)
    assert any("expected" in i for i in dup.check())
