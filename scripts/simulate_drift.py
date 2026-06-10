"""Append a fresh batch of complaints - a new Nessie commit while everything runs.

Use on stage to show the lakehouse is ALIVE: after this script, the Spice
acceleration refresh picks up the new rows (or restart spiced / wait for the
refresh interval), while `complaints@before-drift` still reads the old state.
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import pyarrow as pa

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _lake import get_catalog
from seed_lakehouse import tag_current_state

FRESH_COMPLAINTS = [
    "Driver circled the block three times before dropping me at the terminal - fare nearly doubled.",
    "Filed under overcharge code 7A: medallion 2K88 charged the airport fee twice.",
    "The new cab smelled great but the card reader was 'broken' yet again. Cash only, no receipt.",
    "Wheelchair ramp on the accessible van at JFK Airport jammed; waited 40 minutes for another.",
    "Meter kept running while we sat at the curb 'waiting for dispatch clearance'. Felt scammed.",
]


def main() -> None:
    catalog = get_catalog()
    table = catalog.load_table("raw.complaints")
    current = table.scan().to_arrow()
    next_id = max(current.column("complaint_id").to_pylist()) + 1

    tag_current_state("before-drift")
    print('tagged current catalog state as "before-drift"')

    rows = [
        {
            "complaint_id": next_id + i,
            "created_at": datetime(2024, 2, 1, 9, 30 + i),
            "zone_id": 132,  # JFK Airport
            "channel": "tlc_portal",
            "category": "overcharge",
            "complaint_text": text,
            "status": "open",
            "refund_amount": 0.0,
        }
        for i, text in enumerate(FRESH_COMPLAINTS)
    ]
    table.append(pa.Table.from_pylist(rows, schema=current.schema))
    print(f"appended {len(rows)} fresh complaints (ids {next_id}-{next_id + len(rows) - 1})")
    print(f"raw.complaints: {len(current):,} -> {len(current) + len(rows):,} rows")
    print("\nnew Nessie commit created. Spice picks the rows up on its next")
    print("acceleration refresh (python demo.py spice restarts it immediately);")
    print("complaints@before-drift still reads the pre-drift state.")


if __name__ == "__main__":
    main()
