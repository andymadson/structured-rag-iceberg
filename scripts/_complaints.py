"""Deterministic synthetic passenger-complaint generator.

The trips and zones are REAL NYC TLC data; complaints are SYNTHETIC (generated
here with a fixed seed) because the public trip data contains no free text and
the demo needs documents for hybrid (vector + BM25) retrieval.

The text is engineered so the retrieval comparison on stage is repeatable:

* PARAPHRASE CLUSTER ("route inflation") - same meaning, almost no shared
  keywords. A semantic query like "driver took a longer route than necessary"
  should surface these; keyword search mostly misses them.
* EXACT-TOKEN DOCS - medallion ids (e.g. "medallion 4J77"), refund-form codes
  ("overcharge code 7A", "form TLC-9100"). BM25 nails these; embeddings often
  don't.
* HYBRID GOLDENS - combine a paraphrased concept with an exact token so
  reciprocal-rank fusion visibly beats either method alone.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta

CHANNELS = ["311_call", "tlc_portal", "app", "email"]
STATUSES = ["open", "under_review", "resolved", "dismissed"]

# --- golden documents (fixed ids, used by docs/DEMO_WALKTHROUGH.md) -----------

PARAPHRASE_CLUSTER = [
    # concept: driver inflated the fare by not driving directly
    "The cabbie went way out of the way and the meter kept climbing the whole time.",
    "I was driven in circles around midtown before we finally headed downtown.",
    "Instead of going straight there, the driver looped through side streets and the fare nearly doubled.",
    "My ride home is normally fifteen minutes but he zigzagged across the bridge twice.",
    "Felt like a scenic tour I never asked for - we passed the same bakery three times.",
    "The route on my receipt looks like a pretzel. No reason it should cost that much.",
]

EXACT_TOKEN_DOCS = [
    "Requesting refund under overcharge code 7A for trip on medallion 4J77. Receipt attached.",
    "Filed form TLC-9100 for medallion 4J77 - meter showed $84 for a ten block ride.",
    "Second complaint about medallion 9Y31. Same overcharge code 7A issue as last week.",
    "Dispatcher told me to cite overcharge code 7A when disputing the airport flat-fare error.",
]

HYBRID_GOLDENS = [
    # paraphrased concept (overcharging) + exact token (JFK Airport)
    "Picked up at JFK Airport and the final amount was way beyond the flat rate - felt seriously ripped off.",
    "From JFK Airport to Brooklyn the meter ran wild; I paid almost double what the posted rate says.",
    "Driver at JFK Airport insisted the flat fare did not apply and charged me whatever he wanted.",
]

# --- bulk templates ------------------------------------------------------------

TEMPLATES = {
    "overcharge": [
        "I was charged {amount} for a ride that usually costs half that from {zone}.",
        "The meter jumped in big increments near {zone}. Something is wrong with it.",
        "Extra night surcharge applied at noon on a trip from {zone}.",
        "Tolls were added twice on my receipt for the trip starting in {zone}.",
    ],
    "driver_conduct": [
        "Driver was on a speakerphone argument the entire ride from {zone}.",
        "The driver refused to take me to {zone} once he heard the destination.",
        "Driver demanded a cash tip before unlocking the trunk at {zone}.",
        "Got yelled at for asking to roll a window down near {zone}.",
    ],
    "safety": [
        "Driver ran two red lights getting out of {zone}. I asked him to slow down and he sped up.",
        "No seatbelts in the back seat of the cab I took from {zone}.",
        "The car smelled like gasoline the whole way to {zone}; something is leaking.",
        "Driver was texting at highway speed on the way from {zone}.",
    ],
    "cleanliness": [
        "Back seat in the taxi from {zone} was sticky and covered in crumbs.",
        "The cab from {zone} reeked of smoke despite the no-smoking sticker.",
        "There was trash from previous passengers all over the floor leaving {zone}.",
    ],
    "lost_item": [
        "Left my umbrella in a cab near {zone}; no response from lost property line.",
        "Lost a blue backpack on a trip ending at {zone}. Need driver contact.",
        "My phone slid out in the back seat around {zone}; tried calling, it is off.",
    ],
    "payment": [
        "Card reader was 'broken' again on a pickup at {zone} and the driver demanded cash.",
        "I was double charged on my credit card for one trip from {zone}.",
        "Receipt printer did not work at {zone} and I need it for reimbursement.",
    ],
    "accessibility": [
        "Driver refused my service dog at {zone}.",
        "Requested a wheelchair accessible vehicle near {zone} and waited over an hour.",
        "The ramp on the accessible cab at {zone} was broken and the driver shrugged.",
    ],
}

REFUND_BY_CATEGORY = {
    "overcharge": (8.0, 65.0),
    "payment": (5.0, 45.0),
}


def generate_complaints(zones: list[tuple[int, str]], n: int = 400, seed: int = 42):
    """Return a list of dict rows. `zones` is [(location_id, zone_name), ...]."""
    rng = random.Random(seed)
    rows: list[dict] = []
    start = datetime(2024, 1, 1, 6, 0, 0)

    def add(text: str, category: str, zone_id: int):
        i = len(rows) + 1
        created = start + timedelta(minutes=rng.randint(0, 44_000))
        lo, hi = REFUND_BY_CATEGORY.get(category, (0.0, 0.0))
        refund = round(rng.uniform(lo, hi), 2) if hi else 0.0
        rows.append(
            {
                "complaint_id": i,
                "created_at": created,
                "zone_id": zone_id,
                "channel": rng.choice(CHANNELS),
                "category": category,
                "complaint_text": text,
                "status": rng.choice(STATUSES),
                "refund_amount": refund,
            }
        )

    jfk = next((zid for zid, name in zones if "JFK" in name), zones[0][0])

    # golden docs first => stable complaint_ids 1..13 for the walkthrough
    for text in PARAPHRASE_CLUSTER:
        add(text, "overcharge", rng.choice(zones)[0])
    for text in EXACT_TOKEN_DOCS:
        add(text, "overcharge", rng.choice(zones)[0])
    for text in HYBRID_GOLDENS:
        add(text, "overcharge", jfk)

    categories = list(TEMPLATES)
    while len(rows) < n:
        category = rng.choice(categories)
        template = rng.choice(TEMPLATES[category])
        zone_id, zone_name = rng.choice(zones)
        text = template.format(
            zone=zone_name,
            amount=f"${rng.randint(30, 140)}",
        )
        add(text, category, zone_id)

    return rows
