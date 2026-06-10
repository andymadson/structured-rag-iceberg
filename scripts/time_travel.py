"""Catalog-level time travel with Nessie.

Nessie versions the WHOLE catalog like git: every table change is a commit on
a branch, and tags pin a moment in time. (Nessie serves Iceberg metadata with
the current snapshot; history lives in the commit log - so time travel here
is `table@tag` / `table@branch#commit`, not raw Iceberg snapshot ids.)

The seed step tagged the catalog as `jan-first-half` after loading Jan 1-15.
"""

from __future__ import annotations

import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _lake import get_catalog, load_env

TABLE = "raw.yellow_trips"
TAG = "jan-first-half"


def main() -> None:
    env = load_env()
    base = f"http://localhost:{env.get('NESSIE_PORT', '19120')}/api/v2"

    print("== Nessie commit log (catalog history, newest first) ==")
    log = requests.get(f"{base}/trees/main/history", timeout=10).json()
    for entry in log.get("logEntries", [])[:8]:
        meta = entry["commitMeta"]
        print(f"  {meta['hash'][:12]}  {meta.get('commitTime', '')[:19]}  {meta.get('message', '')}")

    print("\n== references (branches + tags) ==")
    refs = requests.get(f"{base}/trees", timeout=10).json()
    for ref in refs.get("references", []):
        print(f"  {ref['type']:<6} {ref['name']:<16} {ref['hash'][:12]}")

    catalog = get_catalog()
    now_rows = len(catalog.load_table(TABLE).scan().to_arrow())
    print(f"\n{TABLE} on main (now):              {now_rows:>9,} rows")
    then_rows = len(catalog.load_table(f"{TABLE}@{TAG}").scan().to_arrow())
    print(f"{TABLE} @ {TAG} (then): {then_rows:>9,} rows")
    print(f"\nsame table name, two answers {now_rows - then_rows:,} rows apart -")
    print("agents grounded on a tagged ref cannot be surprised by late-arriving data.")


if __name__ == "__main__":
    main()
