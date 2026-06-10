# Stage walkthrough

Beat-by-beat script for the live demo. Every beat is < 2 minutes, has a known
expected output, and a fallback. Total stage time: ~10 minutes.

## Before you leave the hotel (10+ minutes before stage)

```bash
python demo.py check        # everything green
python demo.py verify       # all 12 checks pass
python demo.py preflight    # warms BOTH models so the first answer is fast
```

Set `OLLAMA_KEEP_ALIVE=2h` in your host environment so Ollama does not evict
the chat model after 5 idle minutes (cold reload = 10–30 s on stage).
Optional: keep a terminal with `docker compose ps` visible — three green boxes
beat any slide.

---

## Beat 1 — Iceberg foundations: ACID to time travel (~2 min)

> "This is a real lakehouse on my laptop: MinIO for storage, Iceberg tables,
> Nessie as the catalog. 2.96 million real NYC taxi trips. And the catalog is
> versioned like git."

```bash
python demo.py timetravel
```

**Expected:** the Nessie commit log (every table change is a commit), the
`jan-first-half` tag, and the punchline:

```
raw.yellow_trips on main (now):              2,964,606 rows
raw.yellow_trips @ jan-first-half (then):    1,363,570 rows
```

**Say:** one table name, two provable answers. An agent pinned to a tag cannot
be gaslit by late-arriving data.

**Fallback:** screenshot of this output in slides; or open http://localhost:19120
and show the commit log in the Nessie UI.

## Beat 2 — From rows to relationships: the semantic layer (~2 min)

> "Agents don't fail at SQL syntax. They fail at *which* SQL. The semantic
> layer is where definitions live."

```bash
python demo.py metrics
```

**Expected:** weekly `revenue / trip_count / tip_rate` table, then the
`--explain` output — MetricFlow compiling the metric into SQL. That compiled
SQL **is** semantic query translation, on screen.

**Say:** `tip_rate` is a governed ratio — tips over fares, card-only, with the
caveat encoded in the description. No agent should be re-deriving that from
tribal knowledge.

**Fallback:** `dbt/target/` contains the parsed semantic manifest; the
compiled SQL is also in slides.

## Beat 3a — Hybrid retrieval (~2 min)

> "Now the RAG part. Passenger complaints — free text. Watch the difference
> between vector search, keyword search, and hybrid."

```bash
python demo.py search "driver took a longer route than necessary" --compare
```

**Expected:** VECTOR finds the paraphrase cluster (ids 1–6: "looped through
side streets", "route looks like a pretzel" — no shared keywords). BM25 finds
literal token matches. HYBRID (RRF) puts the paraphrases on top.

Then flip it — exact tokens win the other way:

```bash
python demo.py search "overcharge code 7A" --compare
```

**Expected:** BM25 nails the code-7A/medallion documents (ids 7, 9, 10) that
pure vector search ranks poorly. Hybrid keeps them on top. That's why you need
both legs.

**Say:** this is one `/v1/search` call against the Iceberg table — embeddings
by a local model through Ollama, BM25 by Tantivy, fused with reciprocal-rank
fusion. All open source, all offline.

**Fallback:** plain `python demo.py search "<query>"` (no --compare) hits only
the HTTP endpoint; or curl the endpoint from slides.

## Beat 3b — Governed agent reasoning (~3 min)

> "Finally: the agent. It does NOT get a connection string and a prayer. It
> gets a protocol: read the agents schema first."

```bash
python demo.py ask "Which borough had the most complaints in January 2024, and what was that borough's revenue?"
```

**Expected:** the tool-call trace prints first — the agent reads
`lake.agents.*` context, then queries `lake.marts.daily_zone_metrics` — then
the grounded answer: **Manhattan, with its complaint count and revenue** (the
numbers are deterministic — complaints use a fixed seed — so rehearse once and
the figures you see are the figures you'll get on stage).

**Say:** the trace is the point. Schema-aware agents are not a prompt trick —
the context layer is *in the warehouse*, versioned like everything else
(`SELECT * FROM lake.agents.root` is a fine encore if asked).

Rehearsed alternates (tested, reliable):
- "How many yellow taxi trips are in the lakehouse in total?"
- "What is the governed definition of revenue?" (reads agents.osi_metric)
- "What are passengers saying about being overcharged at JFK?" (search tool)

**Fallback:** if the LLM stumbles live (small local models have moods), re-run once
(temperature is 0, but tool order can vary), or pivot to
`python demo.py verify` — watching 12 green checks roll by is its own demo.

## Beat 4 (encore) — the lakehouse is alive (~1 min)

```bash
python demo.py drift     # appends 5 fresh complaints = new Nessie commit
python demo.py spice     # restart -> re-embed -> searchable
python demo.py search "wheelchair ramp jammed at the airport"
```

**Say:** new data landed as a catalog commit, got embedded by a local model,
and is instantly retrievable — while `complaints@before-drift` still reads
yesterday's truth.
