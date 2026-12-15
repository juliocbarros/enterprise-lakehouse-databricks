"""Project configuration: source tables and Unity Catalog naming conventions.

The source is the WideWorldImporters (WWI) OLTP database, extracted as a **full snapshot** to Parquet by
scripts/export_wwi_to_parquet.py. Each extract ships a manifest.json (row counts, columns, keys) that is the
contract the Bronze gate checks against (ADR-001).

Pure Python (no Spark imports) so it can be unit tested in CI.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

DEFAULT_CATALOG = "enterprise_lake"
LANDING_SCHEMA = "landing"
LANDING_VOLUME = "raw_files"
SOURCE_SYSTEM = "wwi"
BRONZE_SCHEMA = "bronze"
SILVER_SCHEMA = "silver"

# Committed copy of the extract manifest: the table list and schemas the pipeline is built for
MANIFEST_PATH = Path(__file__).resolve().parents[2] / "docs" / "source" / "wwi_manifest.json"

# Business schemas extracted from WWI (the others hold website, integration and reporting objects)
SOURCE_SCHEMAS = ("Application", "Purchasing", "Sales", "Warehouse")

# Silver entity names that differ from the singular of the table name
ENTITY_OVERRIDES = {
    "Sales.Orders": "sales_order",              # ORDER is a reserved word
    "Sales.OrderLines": "sales_order_line",
    "Application.People": "person",
    "Application.Cities": "city",
    "Application.Countries": "country",
    "Warehouse.StockItemHoldings": "stock_item_holding",
}


def snake_case(name: str) -> str:
    """CityID -> city_id, IsoAlpha3Code -> iso_alpha3_code, WebsiteURL -> website_url."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name).lower()


def singular(name: str) -> str:
    if name.endswith("ies"):
        return name[:-3] + "y"
    if name.endswith("ses") or name.endswith("xes"):
        return name[:-2]
    return name[:-1] if name.endswith("s") else name


@dataclass(frozen=True)
class SourceTable:
    schema: str           # Application | Purchasing | Sales | Warehouse
    table: str            # e.g. InvoiceLines, Customers_Archive
    is_history: bool      # *_Archive table of a system-versioned (temporal) table
    primary_key: tuple[str, ...]
    description: str

    @property
    def code(self) -> str:
        """Selection code used by the notebooks, e.g. 'sales.invoice_lines'."""
        return f"{self.schema.lower()}.{snake_case(self.table)}"

    @property
    def entity(self) -> str:
        """Silver table name, e.g. 'invoice_line', 'customer_history'."""
        base = f"{self.schema}.{self.table.removesuffix('_Archive')}"
        name = ENTITY_OVERRIDES.get(base, singular(snake_case(self.table.removesuffix("_Archive"))))
        return f"{name}_history" if self.is_history else name

    @property
    def landing_subpath(self) -> str:
        """Folder of the table inside the extract, e.g. 'sales/InvoiceLines'."""
        return f"{self.schema.lower()}/{self.table}"


@cache
def load_manifest(path: str | None = None) -> dict:
    return json.loads(Path(path or MANIFEST_PATH).read_text(encoding="utf-8"))


@cache
def source_tables() -> dict[str, SourceTable]:
    tables = {}
    for t in load_manifest()["tables"]:
        st = SourceTable(
            schema=t["schema"],
            table=t["table"],
            is_history=t["is_history_table"],
            primary_key=tuple(c["name"] for c in t["columns"] if c["is_primary_key"]),
            description=t["description"] or f"History (previous versions) of {t['schema']}.{t['table']}",
        )
        tables[st.code] = st
    return tables


def parse_table_selection(selection: str, include_history: bool = True) -> list[str]:
    """Turn a widget value like 'ALL', 'sales' or 'sales.invoices, warehouse.stock_items' into table codes."""
    tables = source_tables()
    value = (selection or "").strip().lower()
    if value in ("", "all"):
        codes = sorted(tables)
    else:
        codes = []
        for token in (t.strip() for t in value.split(",") if t.strip()):
            if token in tables:
                codes.append(token)
            elif token in {s.lower() for s in SOURCE_SCHEMAS}:
                codes.extend(sorted(c for c in tables if c.startswith(token + ".")))
            else:
                raise ValueError(f"Unknown table or schema: {token}")
        codes = list(dict.fromkeys(codes))
    return [c for c in codes if include_history or not tables[c].is_history]


def landing_root(catalog: str = DEFAULT_CATALOG) -> str:
    return f"/Volumes/{catalog}/{LANDING_SCHEMA}/{LANDING_VOLUME}/{SOURCE_SYSTEM}"


def landing_path(code: str, catalog: str = DEFAULT_CATALOG) -> str:
    return f"{landing_root(catalog)}/{source_tables()[code].landing_subpath}"


def bronze_table_name(code: str, catalog: str = DEFAULT_CATALOG) -> str:
    """Bronze mirrors the source: enterprise_lake.bronze.wwi_sales_invoice_lines"""
    return f"{catalog}.{BRONZE_SCHEMA}.{SOURCE_SYSTEM}_{code.replace('.', '_')}"


def silver_table_name(code: str, catalog: str = DEFAULT_CATALOG) -> str:
    return f"{catalog}.{SILVER_SCHEMA}.{source_tables()[code].entity}"
