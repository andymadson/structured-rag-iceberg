"""Publish dbt-built marts from the local DuckDB file back to Iceberg.

dbt materializes marts in dbt/warehouse.duckdb (fast, local). This script
copies them into the Nessie catalog under the `marts` namespace so every
engine - Spice, DuckDB, PyIceberg, anything that speaks Iceberg REST - sees
the same governed tables.
"""

from __future__ import annotations

import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _lake import NAMESPACE_MARTS, REPO_ROOT, drop_table_if_exists, get_catalog

MARTS = ["dim_zones", "fct_trips", "fct_complaints", "daily_zone_metrics"]
DUCKDB_FILE = REPO_ROOT / "dbt" / "warehouse.duckdb"


def main() -> None:
    if not DUCKDB_FILE.exists():
        raise SystemExit(f"{DUCKDB_FILE} not found - run `dbt build` first (demo.py transform)")

    catalog = get_catalog()
    catalog.create_namespace_if_not_exists(NAMESPACE_MARTS)

    con = duckdb.connect(str(DUCKDB_FILE), read_only=True)
    try:
        for name in MARTS:
            data = con.execute(f"SELECT * FROM main.{name}").to_arrow_table()
            # Iceberg has no tz-aware timestamptz need here; dbt/duckdb dates come
            # back as date32/timestamp[us] which map cleanly.
            identifier = f"{NAMESPACE_MARTS}.{name}"
            drop_table_if_exists(catalog, identifier)
            table = catalog.create_table(identifier, schema=data.schema)
            table.append(data)
            print(f"  published {identifier}: {data.num_rows:,} rows")
    finally:
        con.close()
    print("marts published to Iceberg")


if __name__ == "__main__":
    main()
