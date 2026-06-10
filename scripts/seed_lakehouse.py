"""Seed the lakehouse: real NYC TLC data + synthetic complaints into Iceberg.

Creates (namespace `raw`):
  raw.taxi_zones    - official TLC zone lookup (265 rows)
  raw.yellow_trips  - yellow_tripdata_2024-01.parquet (~2.96M rows), appended in
                      TWO Nessie commits (Jan 1-15, Jan 16-31) so a fresh
                      lakehouse already has two catalog states for time travel
  raw.complaints    - ~400 synthetic passenger complaints (see _complaints.py)

Downloads are cached in data/ — after the first run this script works offline.
"""

from __future__ import annotations

import sys
import urllib.request
from datetime import datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.csv as pa_csv
import pyarrow.parquet as pq
import pyarrow.compute as pc

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _lake import DATA_DIR, NAMESPACE_RAW, drop_table_if_exists, get_catalog
from _complaints import generate_complaints

TRIPS_URL = "https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2024-01.parquet"
ZONES_URL = "https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv"

TRIPS_FILE = DATA_DIR / "yellow_tripdata_2024-01.parquet"
ZONES_FILE = DATA_DIR / "taxi_zone_lookup.csv"


def download_if_missing(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        print(f"  cached: {dest.name}")
        return
    print(f"  downloading {url} ...")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    urllib.request.urlretrieve(url, tmp)  # noqa: S310 - fixed https URLs
    tmp.replace(dest)
    print(f"  saved {dest.name} ({dest.stat().st_size:,} bytes)")


def load_zones() -> pa.Table:
    table = pa_csv.read_csv(ZONES_FILE)
    return table.rename_columns(["location_id", "borough", "zone", "service_zone"]).cast(
        pa.schema(
            [
                pa.field("location_id", pa.int32()),
                pa.field("borough", pa.string()),
                pa.field("zone", pa.string()),
                pa.field("service_zone", pa.string()),
            ]
        )
    )


def load_trips() -> pa.Table:
    table = pq.read_table(TRIPS_FILE)
    # normalize column names (TLC files vary in casing across months)
    table = table.rename_columns([c.lower() for c in table.column_names])
    # the source parquet uses int32/int64 mixes and us-timestamps; cast explicitly
    schema = pa.schema(
        [
            pa.field("vendor_id", pa.int32()),
            pa.field("pickup_at", pa.timestamp("us")),
            pa.field("dropoff_at", pa.timestamp("us")),
            pa.field("passenger_count", pa.int64()),
            pa.field("trip_distance", pa.float64()),
            pa.field("rate_code_id", pa.int64()),
            pa.field("store_and_fwd_flag", pa.string()),
            pa.field("pickup_zone_id", pa.int32()),
            pa.field("dropoff_zone_id", pa.int32()),
            pa.field("payment_type", pa.int64()),
            pa.field("fare_amount", pa.float64()),
            pa.field("extra", pa.float64()),
            pa.field("mta_tax", pa.float64()),
            pa.field("tip_amount", pa.float64()),
            pa.field("tolls_amount", pa.float64()),
            pa.field("improvement_surcharge", pa.float64()),
            pa.field("total_amount", pa.float64()),
            pa.field("congestion_surcharge", pa.float64()),
            pa.field("airport_fee", pa.float64()),
        ]
    )
    renames = {
        "vendorid": "vendor_id",
        "tpep_pickup_datetime": "pickup_at",
        "tpep_dropoff_datetime": "dropoff_at",
        "ratecodeid": "rate_code_id",
        "pulocationid": "pickup_zone_id",
        "dolocationid": "dropoff_zone_id",
    }
    table = table.rename_columns([renames.get(c, c) for c in table.column_names])
    table = table.select(schema.names).cast(schema)
    # TLC files famously contain stray rows from other months; keep January 2024
    jan_start = pa.scalar(datetime(2024, 1, 1), type=pa.timestamp("us"))
    feb_start = pa.scalar(datetime(2024, 2, 1), type=pa.timestamp("us"))
    return table.filter((pc.field("pickup_at") >= jan_start) & (pc.field("pickup_at") < feb_start))


def complaints_table(zones: pa.Table) -> pa.Table:
    pairs = list(
        zip(
            zones.column("location_id").to_pylist(),
            zones.column("zone").to_pylist(),
        )
    )
    # real zones only (264/265 are Unknown/N-A placeholders)
    pairs = [(zid, name) for zid, name in pairs if name and zid <= 263]
    rows = generate_complaints(pairs, n=400, seed=42)
    schema = pa.schema(
        [
            pa.field("complaint_id", pa.int64()),
            pa.field("created_at", pa.timestamp("us")),
            pa.field("zone_id", pa.int32()),
            pa.field("channel", pa.string()),
            pa.field("category", pa.string()),
            pa.field("complaint_text", pa.string()),
            pa.field("status", pa.string()),
            pa.field("refund_amount", pa.float64()),
        ]
    )
    return pa.Table.from_pylist(rows, schema=schema)


def tag_current_state(tag: str) -> None:
    """Create (or move) a Nessie tag pointing at the current tip of main."""
    import requests

    from _lake import load_env

    env = load_env()
    base = f"http://localhost:{env.get('NESSIE_PORT', '19120')}/api/v2"
    head = requests.get(f"{base}/trees/main", timeout=10).json()["reference"]["hash"]
    existing = requests.get(f"{base}/trees/{tag}", timeout=10)
    if existing.status_code == 200:
        old_hash = existing.json()["reference"]["hash"]
        requests.delete(f"{base}/trees/{tag}@{old_hash}", params={"type": "TAG"}, timeout=10)
    resp = requests.post(
        f"{base}/trees",
        params={"name": tag, "type": "TAG"},
        json={"type": "BRANCH", "name": "main", "hash": head},
        timeout=10,
    )
    resp.raise_for_status()


def recreate(catalog, name: str, data: pa.Table) -> None:
    identifier = f"{NAMESPACE_RAW}.{name}"
    drop_table_if_exists(catalog, identifier)
    table = catalog.create_table(identifier, schema=data.schema)
    table.append(data)
    print(f"  {identifier}: {data.num_rows:,} rows")


def main() -> None:
    print("[1/4] fetching source data (cached in data/)")
    download_if_missing(TRIPS_URL, TRIPS_FILE)
    download_if_missing(ZONES_URL, ZONES_FILE)

    print("[2/4] connecting to Nessie Iceberg REST catalog")
    catalog = get_catalog()
    catalog.create_namespace_if_not_exists(NAMESPACE_RAW)

    print("[3/4] writing raw.taxi_zones and raw.complaints")
    zones = load_zones()
    recreate(catalog, "taxi_zones", zones)
    recreate(catalog, "complaints", complaints_table(zones))

    print("[4/4] writing raw.yellow_trips in two commits (time-travel demo)")
    trips = load_trips()
    cutoff = pa.scalar(datetime(2024, 1, 16), type=pa.timestamp("us"))
    first_half = trips.filter(pc.field("pickup_at") < cutoff)
    second_half = trips.filter(pc.field("pickup_at") >= cutoff)

    identifier = f"{NAMESPACE_RAW}.yellow_trips"
    drop_table_if_exists(catalog, identifier)
    table = catalog.create_table(identifier, schema=trips.schema)
    table.append(first_half)
    print(f"  commit 1: {first_half.num_rows:,} rows (Jan 1-15)")

    # Nessie keeps history in its git-like commit log (the Iceberg metadata it
    # serves only carries the current snapshot). Tag this point in time so the
    # demo can read the table "as of" the first batch: raw.yellow_trips@jan-first-half
    tag_current_state("jan-first-half")
    print('  tagged catalog state as "jan-first-half"')

    table.append(second_half)
    print(f"  commit 2: +{second_half.num_rows:,} rows (Jan 16-31)")

    total = first_half.num_rows + second_half.num_rows
    print(f"  raw.yellow_trips total: {total:,} rows across 2 Nessie commits")
    print("seed complete")


if __name__ == "__main__":
    main()
