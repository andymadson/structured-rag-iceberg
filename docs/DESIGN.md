# Design decisions

Why this demo is built the way it is. Companion to the [README](../README.md);
where docs and code ever disagree, the code wins.

## Catalog: Project Nessie over Polaris / the REST test fixture

Nessie is a single container with a plain env-var config block, no OAuth
bootstrap, and a built-in **Iceberg REST endpoint** (`:19120/iceberg`) that
PyIceberg, DuckDB, and Spice all speak natively. Apache Polaris is great in
production but needs a principal/role/grant bootstrap dance that adds nothing
to a laptop demo; `apache/iceberg-rest-fixture` is explicitly a test fixture.
Bonus: Nessie's git-like commit log gives the talk its time-travel moment.

One consequence worth knowing: Nessie manages Iceberg metadata itself and
serves only the **current** snapshot per table — history lives in the Nessie
commit log, not in the metadata's snapshot list. So time travel here uses
Nessie **tags** (`raw.yellow_trips@jan-first-half`) and commit hashes, not
PyIceberg `snapshot_id` scans. The seed script tags the catalog between its
two trip appends precisely so a fresh clone can demo this.

Related: Nessie vends `py-io-impl=FsspecFileIO` to PyIceberg clients, which is
why `requirements.txt` pins `pyiceberg[pyarrow,s3fs]` — without the s3fs extra,
writes fail with `ModuleNotFoundError: s3fs`.

## Data: real trips, synthetic complaints

Real NYC TLC yellow-taxi data (January 2024, ~2.96M rows) keeps the lakehouse
honest — it's the same table every Iceberg quickstart uses, at a scale where
acceleration visibly matters. But trip data has **no text**, and hybrid search
needs documents. The ~400 passenger complaints are generated with a fixed seed
(`scripts/_complaints.py`) and engineered for the retrieval comparison:
a paraphrase cluster vector search should win, exact-token documents
(`overcharge code 7A`, medallion ids) BM25 should win, and JFK goldens where
RRF fusion beats either leg. Synthetic, deterministic, clearly labeled.

## Transformation: dbt-duckdb ATTACHes Iceberg read-only, PyIceberg publishes back

DuckDB's iceberg extension attaches the Nessie catalog read-only
(`authorization_type: none`, own S3 secret — note the endpoint asymmetry: the
ATTACH endpoint **requires** the `http://` scheme, the S3 secret endpoint must
be **scheme-less**). dbt builds marts into a local `warehouse.duckdb`, and
`scripts/publish_marts.py` writes them back to Iceberg via PyIceberg. Writing
Iceberg straight from dbt-duckdb was rejected as still-experimental; the
publish step also makes the "marts land in the lakehouse" beat explicit.

## Semantic layer: MetricFlow locally, definitions delivered via the agents schema

MetricFlow (Apache-2.0 since 0.209) compiles governed metrics to SQL locally —
`mf query --explain` is the on-stage "semantic query translation" artifact.
OSS MetricFlow has no server API, so the agent does **not** call it at runtime;
instead the same definitions are expressed in `semantic/nyc_taxi.osi.yaml`
(Open Semantic Interchange) and ingested into `agents.osi_metric`, where any
SQL-capable agent can read them. That is the honest version of "agents use the
semantic layer" with today's open-source tooling.

## Context layer: the Agents Schema

`scripts/build_agents_schema.py` follows the
[fivetran/agents_schema](https://github.com/fivetran/agents_schema) spec
(MIT): `agents.root` as the provider registry, `agents.dbt_*` from dbt's
`manifest.json`, `agents.osi_*` from the OSI yaml — all as Iceberg tables in
the same catalog the agent queries. Two divergences from the Snowflake-dialect
spec, both documented in code: `VARIANT` columns become JSON strings, and
identifiers are lowercase.

## LLM: qwen2.5:7b on Ollama, through Spice's OpenAI provider

Ollama runs on the host (containers get no GPU on macOS) and Spice reaches it
at `host.docker.internal:11434/v1`. The toolset is deliberately small
(`tools: sql, search`): Spice injects a synthetic `list_datasets` call with
empty-string arguments that Ollama's OpenAI endpoint rejects, and
`table_schema`'s array-typed arguments trip up small models — schema context
comes from `lake.agents.*` instead, which is the demo's whole argument.
qwen2.5:7b produced markedly more reliable tool calls and SQL than llama3.1:8b
in testing; swap models in `.env` **and** `spice/spicepod.yaml` together.

## Offline by enforcement, not by promise

dbt/MetricFlow usage stats are disabled in `dbt_project.yml` and re-disabled
via env in every subprocess; MinIO update checks are off; source downloads are
cached in `data/`; models are local. After first setup, pulling the network
cable changes nothing — that claim is part of the verification routine.

## Pinned versions

| Component | Pin |
|---|---|
| MinIO | `minio/minio:RELEASE.2025-09-07T16-13-09Z` (+ `mc:RELEASE.2025-08-13T08-35-41Z`) |
| Nessie | `ghcr.io/projectnessie/nessie:0.107.9` (GHCR — Nessie left Docker Hub) |
| Spice.ai OSS | `spiceai/spiceai:2.0.0` (spicepod schema v2) |
| PyIceberg | `pyiceberg[pyarrow,s3fs]==0.11.1` |
| dbt | `dbt-core==1.11.11`, `dbt-duckdb==1.10.1`, `dbt-metricflow[dbt-duckdb]==0.13.0` |
| DuckDB | `duckdb==1.5.3` |
| Models | `qwen2.5:7b`, `nomic-embed-text` (Ollama) |

All four images are multi-arch (amd64 + arm64) — Apple Silicon runs natively.
