import pytest

from common.config import (
    bronze_table_name,
    landing_path,
    load_manifest,
    parse_table_selection,
    silver_table_name,
    snake_case,
    source_tables,
)


@pytest.mark.parametrize(
    "name, expected",
    [("CityID", "city_id"), ("IsoAlpha3Code", "iso_alpha3_code"), ("WebsiteURL", "website_url"),
     ("TransactionOccurredWhen", "transaction_occurred_when"), ("SalespersonPersonID", "salesperson_person_id")],
)
def test_snake_case(name, expected):
    assert snake_case(name) == expected


def test_every_manifest_table_is_a_source_table():
    manifest = load_manifest()
    assert len(source_tables()) == len(manifest["tables"]) == 48
    assert {t["schema"] for t in manifest["tables"]} == {"Application", "Purchasing", "Sales", "Warehouse"}


def test_entities_are_unique_and_history_tables_are_flagged():
    tables = source_tables().values()
    entities = [t.entity for t in tables]
    assert len(entities) == len(set(entities))
    assert sum(t.is_history for t in tables) == 17
    assert all(t.entity.endswith("_history") == t.is_history for t in tables)


def test_current_tables_have_a_primary_key():
    assert all(t.primary_key for t in source_tables().values() if not t.is_history)


def test_reserved_words_and_irregular_plurals_are_renamed():
    t = source_tables()
    assert t["sales.orders"].entity == "sales_order"
    assert t["application.people"].entity == "person"
    assert t["application.cities"].entity == "city"
    assert t["sales.customers_archive"].entity == "customer_history"


def test_selection_accepts_all_schema_and_codes():
    assert len(parse_table_selection("ALL")) == 48
    assert len(parse_table_selection("ALL", include_history=False)) == 31
    sales = parse_table_selection("sales")
    assert sales and all(c.startswith("sales.") for c in sales)
    assert parse_table_selection(" Sales.Invoices, sales.invoices") == ["sales.invoices"]
    with pytest.raises(ValueError, match="nope"):
        parse_table_selection("sales.nope")


def test_naming_conventions():
    assert bronze_table_name("sales.invoice_lines") == "enterprise_lake.bronze.wwi_sales_invoice_lines"
    assert landing_path("sales.invoice_lines") == "/Volumes/enterprise_lake/landing/raw_files/wwi/sales/InvoiceLines"
    assert silver_table_name("warehouse.stock_items_archive", "dev") == "dev.silver.stock_item_history"
