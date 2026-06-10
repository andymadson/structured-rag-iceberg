# Troubleshooting

The sharp edges we hit while building this, documented honestly.

## Chat / agent

**`invalid tool call arguments` (HTTP 400) from /v1/chat/completions**
Ollama's OpenAI-compatible endpoint rejects tool calls whose `arguments` is an
empty string (it must be valid JSON). Spice injects a synthetic
`initial_list_datasets` tool call with empty arguments when the model's tool
list includes `list_datasets`. That's why `spice/spicepod.yaml` uses
`tools: sql, search` — do not add `list_datasets` back while using Ollama.

**Agent gives a wrong/garbled answer**
8B models occasionally write bad SQL (e.g. inventing `SUM(a*b)` aggregations).
Mitigations already in place: `temperature: 0`, a tight tool set, schema notes
in the system prompt, and governed rollups in `lake.marts.daily_zone_metrics`.
If you swap models, prefer ones with strong tool calling (qwen2.5:7b tested;
llama3.1:8b works but writes sloppier SQL). Change the model in BOTH
`.env` (`OLLAMA_CHAT_MODEL`) and `spice/spicepod.yaml` (`from: openai:<model>`).

**First answer takes 20–30 s**
The model is cold-loading into Ollama. Run `python demo.py preflight` and set
`OLLAMA_KEEP_ALIVE=2h` on the host before presenting.

**Ollama unreachable from the spiced container (Linux hosts)**
Docker Desktop (Windows/macOS) routes `host.docker.internal` automatically.
On Linux, the compose file adds `host-gateway`, but Ollama itself binds to
127.0.0.1 by default — start it with `OLLAMA_HOST=0.0.0.0 ollama serve`.

## Catalog / Iceberg

**PyIceberg: `ModuleNotFoundError: No module named 's3fs'`**
Nessie's Iceberg REST vends `py-io-impl=FsspecFileIO` at the *table* level,
overriding the client's `py-io-impl` property. `requirements.txt` therefore
pins `pyiceberg[pyarrow,s3fs]`. If you trimmed extras, restore `s3fs`.

**Tables show only ONE Iceberg snapshot after several appends**
Expected with Nessie: it manages table metadata itself and serves only the
current snapshot — history lives in the Nessie commit log. Time travel uses
refs: `catalog.load_table("raw.yellow_trips@jan-first-half")` or
`...@main#<commit-hash>`, not Iceberg snapshot ids.

**`Unknown parameter 'authorization_type' for secret type 'iceberg'` (dbt)**
In DuckDB 1.5.x, `authorization_type`/`access_delegation_mode` are ATTACH
options, not ICEBERG-secret parameters. `dbt/profiles.yml` already places
them under `attach: ... options:`. Keep them there.

**Host scripts fail resolving `minio`**
Containers talk to `minio:9000`; the host talks to `localhost:9000`. All host
scripts pass `s3.endpoint` explicitly, and Nessie is configured with
`external-endpoint` for vended config. If you change ports in `.env`, restart
compose so Nessie re-reads them.

**Catalog state survives restarts, bucket too — but they can diverge**
Nessie persists to a RocksDB volume, MinIO to its own volume. If you ever
`docker volume rm` only one of them, run `python demo.py reset` and re-seed
rather than debugging orphaned metadata.

## Spice

**spicepod parse error: `missing field 'version'`**
The YAML almost certainly grew a UTF-8 BOM (PowerShell's
`Set-Content -Encoding utf8` does this). Re-save without BOM (VS Code:
"UTF-8", not "UTF-8 with BOM").

**Catalog registered but a namespace is missing**
Spice snapshots the catalog at startup. After `publish`/`agents`/`drift`,
restart it: `python demo.py spice`.

**Acceleration loaded 0 rows / search returns nothing**
Check `docker logs srag-spiced` for the refresh line ("Loaded 400 rows ...").
Embeddings require Ollama up *before* spiced starts — `python demo.py spice`
restarts spiced, which re-runs the refresh.

## dbt / MetricFlow

**`mf` command not found or behaves strangely**
Use the venv binary (`demo.py metrics` does). Obscure but real: the LaTeX
Metafont binary is also called `mf` — PATH order matters if you have TeX
installed.

**`The metric 'X' does not exist but was referenced by metric 'Y'`**
Ratio/derived metrics reference *metrics*, not measures. Either define the
input as a metric or set `create_metric: true` on the measure.

**dbt can't see new raw tables**
DuckDB ATTACH reads the catalog at connection time; just re-run
`python demo.py transform` (each dbt invocation reattaches).

## Windows specifics

- Clone OUTSIDE OneDrive/Dropbox/Google Drive (`demo.py check` warns):
  sync services lock `warehouse.duckdb` mid-build.
- If console output shows mangled characters, `demo.py` already sets
  `PYTHONUTF8=1` for its children; for manual script runs do
  `$env:PYTHONUTF8='1'` first.
- Line endings are forced to LF by `.gitattributes` — do not override with
  `core.autocrlf=true` on this repo.
