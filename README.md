# Structured RAG on Apache Iceberg

**A fully open-source, fully local lakehouse where AI agents get structured,
governed context instead of raw data access.**

AI agents fail in production because they're overwhelmed with data but starved
for context. The model isn't the bottleneck — the data stack is. This repo is
the live demo for the session *"Structured RAG on Apache Iceberg"*: it elevates
Iceberg from a storage format to a **live context layer** that powers
structured RAG, schema-aware agents, and reasoning grounded in truth.

Everything runs on your laptop (Windows or macOS, incl. Apple Silicon), works
**offline after a one-time setup**, and contains no cloud services or API keys.

```
┌─────────────────────────── docker compose ───────────────────────────┐
│                                                                      │
│   MinIO ◄────────── Project Nessie ◄──────────── Spice.ai OSS        │
│   (S3 storage)      (Iceberg REST catalog,       (federated SQL,     │
│    :9000/:9001       git-like commits/tags)       hybrid search,     │
│                      :19120                       agent runtime)     │
│        ▲                  ▲                       :8090              │
└────────┼──────────────────┼──────────────────────────┬───────────────┘
         │                  │                          │ openai-compatible API
   ┌─────┴──────────────────┴─────────┐         ┌──────▼─────────┐
   │ host Python                      │         │ host Ollama    │
   │  PyIceberg  → seeds raw.*        │         │  qwen2.5:7b    │
   │  dbt-duckdb → builds marts.*     │         │  nomic-embed   │
   │  MetricFlow → governed metrics   │         └────────────────┘
   │  agents-schema builder → agents.*│
   └──────────────────────────────────┘
```

## What's inside

| Layer | Tool | Role |
|---|---|---|
| Object storage | [MinIO](https://min.io) | S3-compatible storage for all Iceberg data/metadata |
| Table format | [Apache Iceberg](https://iceberg.apache.org) | ACID tables, schema evolution, time travel |
| Catalog | [Project Nessie](https://projectnessie.org) | Iceberg REST catalog with git-like commits, branches, tags |
| Ingestion | [PyIceberg](https://py.iceberg.apache.org) | Seeds real NYC TLC data — no Spark required |
| Transformation | [dbt](https://www.getdbt.com) + [dbt-duckdb](https://github.com/duckdb/dbt-duckdb) | Reads Iceberg via DuckDB `ATTACH`, builds documented marts |
| Semantic layer | [MetricFlow](https://github.com/dbt-labs/metricflow) (Apache-2.0) | Governed metric definitions, compiled to SQL locally |
| Context layer | [Agents Schema](https://www.opendatainfrastructure.com/agents-schema) | Metadata tables agents read BEFORE querying business data |
| Agent runtime | [Spice.ai OSS](https://spiceai.org) | Federated SQL over the whole catalog, hybrid search, LLM gateway |
| Query/accel engine | [DuckDB](https://duckdb.org) | dbt's engine, Spice's acceleration store, Iceberg `ATTACH` reads |
| Keyword search | [Tantivy](https://github.com/quickwit-oss/tantivy) | BM25 full-text index inside Spice (the other half of hybrid) |
| Local LLM | [Ollama](https://ollama.com) | qwen2.5:7b (tool calling) + nomic-embed-text (embeddings) |

**The data:** real NYC TLC yellow-taxi trips (January 2024, ~2.96M rows) and
the official taxi zone lookup, plus ~400 *synthetic* passenger complaints
(the public trip data has no free text; complaints provide documents for
hybrid retrieval — they are deterministic and clearly labeled synthetic).

## Quickstart

Prerequisites: [Docker Desktop](https://www.docker.com/products/docker-desktop/),
[Ollama](https://ollama.com), Python 3.10–3.12, ~12 GB free disk, 16 GB RAM
recommended. (macOS: use `python3` wherever the commands below say `python`.)

```bash
git clone https://github.com/andymadson/structured-rag-iceberg.git
cd structured-rag-iceberg          # NOT inside OneDrive/Dropbox/Google Drive

ollama pull qwen2.5:7b             # chat model (tool calling), Apache-2.0
ollama pull nomic-embed-text       # embedding model, Apache-2.0

python demo.py setup               # create .venv, install pinned deps
python demo.py check               # preflight: docker, ollama, ports
python demo.py all                 # up -> seed -> transform -> publish -> agents -> spice -> verify
```

`demo.py all` takes ~5–10 minutes on first run (downloads one 48 MB parquet
file from NYC TLC, then builds everything). It finishes by running the
12-check verification suite. After that, **everything works offline**.

Windows note: the commands are identical (`python demo.py ...` in PowerShell).

## Try it

```bash
# Hybrid search: semantic + keyword retrieval, fused with RRF
python demo.py search "driver took a longer route than necessary" --compare

# Ask the agent a metrics question - it consults agents.* first, then SQL
python demo.py ask "Which borough had the most complaints, and what was its revenue?"

# Governed metrics through the semantic layer (and the SQL it compiles)
python demo.py metrics

# Catalog time travel: same table, two moments in time
python demo.py timetravel

# Live data drift: append complaints as a new Nessie commit
python demo.py drift
python demo.py spice
```

Useful endpoints while it runs:

| URL | What |
|---|---|
| http://localhost:8090/v1/sql | Spice SQL over the whole lakehouse (`POST` a query) |
| http://localhost:8090/v1/search | Hybrid search API |
| http://localhost:8090/v1/chat/completions | OpenAI-compatible agent endpoint |
| http://localhost:9001 | MinIO console (minioadmin/minioadmin) |
| http://localhost:19120 | Nessie UI (commit log, branches, tags) |

## The three talk beats

### 1. Iceberg foundations for AI — from ACID to time travel

`raw.yellow_trips` is seeded in two commits; Nessie tags the catalog between
them (`jan-first-half`). One table name, two provable states:

```python
catalog.load_table("raw.yellow_trips").scan()                  # 2,964,606 rows
catalog.load_table("raw.yellow_trips@jan-first-half").scan()   # 1,363,570 rows
```

Agents grounded on a tagged ref can't be surprised by late-arriving data —
that's reproducible reasoning, not vibes.

### 2. From rows to relationships — the semantic layer

dbt builds documented marts (`marts.daily_zone_metrics` encodes the governed
rollup); MetricFlow holds the metric definitions (`revenue = SUM(total_amount)`,
a ratio `tip_rate`, a derived `revenue_per_trip`) and compiles them to SQL
locally (`mf query ... --explain`). The same definitions are exported to the
vendor-neutral OSI format ([semantic/nyc_taxi.osi.yaml](semantic/nyc_taxi.osi.yaml)).

### 3. Structured RAG in practice

The [Agents Schema](https://www.opendatainfrastructure.com/agents-schema)
("AGENTS.md for data lakes", MIT spec) is built as Iceberg tables in the
`agents` namespace: `root`, `dbt_model`, `dbt_column`, `dbt_dependency`,
`osi_dataset`, `osi_field`, `osi_metric`, `osi_relationship`. The dbt rows
come straight from `manifest.json`; the OSI rows from the `.osi.yaml`.

The Spice agent's system prompt enforces the protocol: *read `lake.agents.root`
first, use governed metric expressions from `lake.agents.osi_metric`, prefer
marts over raw* — and `demo.py ask` prints the tool-call trace so the audience
sees the agent consult the context layer before touching business data.
Retrieval over complaint text is **hybrid**: vector (nomic-embed-text via
Ollama) + BM25 (Tantivy) fused with reciprocal-rank fusion, both through
`POST /v1/search` and in SQL via `rrf(vector_search(...), text_search(...))`.

## Offline guarantees

After setup (docker pulls, `ollama pull`, `pip install`, one TLC download,
DuckDB extension install on first dbt run), no step requires the network:

- dbt/MetricFlow telemetry is disabled (`flags.send_anonymous_usage_stats: false` + env)
- MinIO update checks are off (`MINIO_UPDATE=off`)
- Models are served by local Ollama; Spice uses no cloud APIs
- TLC source files are cached in `data/`; `demo.py reset` keeps them

**Why no prebuilt "all-in-one" image?** Every service already runs from a
pinned upstream image — the only custom parts are config and scripts, which is
what this repo is. Ollama must run on the host regardless (containers get no
GPU on macOS), and watching the pipeline seed Iceberg live — commits, tags,
time travel — is the point of the demo, not something to hide in a snapshot.

## Repo map

```
docker-compose.yml        MinIO + Nessie + Spice (pinned images, healthchecked)
demo.py                   cross-platform runner (stdlib only)
spice/spicepod.yaml       catalog federation, hybrid search, agent + models
scripts/seed_lakehouse.py PyIceberg seeding + Nessie tagging
scripts/publish_marts.py  dbt marts -> Iceberg
scripts/build_agents_schema.py  manifest.json + OSI yaml -> agents.*
scripts/verify.py         12-check end-to-end verification
dbt/                      models (staging/marts), MetricFlow semantic layer
semantic/nyc_taxi.osi.yaml  OSI semantic model
docs/DESIGN.md            why each piece was chosen (and the sharp edges hit)
docs/DEMO_WALKTHROUGH.md  beat-by-beat stage script with fallbacks
docs/TROUBLESHOOTING.md   the sharp edges, documented honestly
```

## Production notes

This demo optimizes for *reproducibility on a laptop*. Going real:
Nessie here uses RocksDB on a single node (use Postgres-backed Nessie, or
[Lakekeeper](https://lakekeeper.io)/[Apache Polaris](https://polaris.apache.org)
for multi-node); demo credentials are hardcoded (`minioadmin`) — rotate
everything; the LLM is an 8B-class model — strong enough to demo governed
reasoning, small enough to run anywhere.

## License

MIT — see [LICENSE](LICENSE). NYC TLC trip data is public data from
[nyc.gov/tlc](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page);
the Agents Schema spec is MIT ([fivetran/agents_schema](https://github.com/fivetran/agents_schema)).
