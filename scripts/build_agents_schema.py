"""Build the AGENTS schema (opendatainfrastructure.com) as Iceberg tables.

Implements the Agents Schema specification - https://www.opendatainfrastructure.com/agents-schema
(spec: github.com/fivetran/agents_schema, MIT) - against an Iceberg REST
catalog instead of Snowflake:

  agents.root             provider registry: where agents start reading
  agents.dbt_model        one row per dbt model (from target/manifest.json)
  agents.dbt_column       one row per documented model column
  agents.dbt_dependency   one row per DAG edge
  agents.osi_dataset      one row per OSI dataset      (from *.osi.yaml)
  agents.osi_field        one row per OSI dataset field
  agents.osi_metric       one row per governed metric
  agents.osi_relationship one row per dataset relationship

Divergence from the Snowflake DDL (documented): VARIANT columns are stored as
Iceberg strings containing JSON; identifiers are lowercase. The LookML family
is omitted because this project has no LookML source (per spec, each source
ingestion owns its table family).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pyarrow as pa
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _lake import NAMESPACE_AGENTS, REPO_ROOT, drop_table_if_exists, get_catalog

MANIFEST = REPO_ROOT / "dbt" / "target" / "manifest.json"
OSI_FILE = REPO_ROOT / "semantic" / "nyc_taxi.osi.yaml"


def s(field: str, nullable: bool = True) -> pa.Field:
    return pa.field(field, pa.string(), nullable=nullable)


def write(catalog, name: str, schema: pa.Schema, rows: list[dict]) -> None:
    identifier = f"{NAMESPACE_AGENTS}.{name}"
    drop_table_if_exists(catalog, identifier)
    table = catalog.create_table(identifier, schema=schema)
    if rows:
        table.append(pa.Table.from_pylist(rows, schema=schema))
    print(f"  {identifier}: {len(rows)} rows")


# --- dbt provider ---------------------------------------------------------------


def dbt_tables(manifest: dict) -> tuple[list[dict], list[dict], list[dict]]:
    models, columns, deps = [], [], []
    nodes = manifest.get("nodes", {})
    for unique_id, node in nodes.items():
        if node.get("resource_type") != "model":
            continue
        models.append(
            {
                "unique_id": unique_id,
                "name": node.get("name", ""),
                "schema_name": node.get("schema", ""),
                "materialization": (node.get("config") or {}).get("materialized", ""),
                "description": node.get("description", "") or "",
                "file_path": node.get("original_file_path", "") or "",
                "tags": json.dumps(node.get("tags", [])),
            }
        )
        for column_name, column in (node.get("columns") or {}).items():
            columns.append(
                {
                    "model_id": unique_id,
                    "column_name": column_name,
                    "data_type": column.get("data_type") or "",
                    "description": column.get("description", "") or "",
                }
            )
        for upstream in (node.get("depends_on") or {}).get("nodes", []) or []:
            deps.append(
                {
                    "upstream_id": upstream,
                    "downstream_id": unique_id,
                    "upstream_type": upstream.split(".", 1)[0],
                    "downstream_type": "model",
                }
            )
    return models, columns, deps


# --- OSI provider ---------------------------------------------------------------


def osi_tables(osi: dict) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    sm = osi.get("semantic_model") or {}
    datasets, fields, metrics, relationships = [], [], [], []
    for ds in sm.get("datasets", []) or []:
        datasets.append(
            {
                "name": ds.get("name", ""),
                "source_table": ds.get("source", "") or "",
                "primary_key": json.dumps(ds.get("primary_key", []) or []),
                "description": ds.get("description", "") or "",
                "ai_context": (ds.get("ai_context", "") or "").strip(),
            }
        )
        for f in ds.get("fields", []) or []:
            expression = ""
            for dialect in ((f.get("expression") or {}).get("dialects") or []):
                expression = dialect.get("expression", "")
                break
            fields.append(
                {
                    "dataset_name": ds.get("name", ""),
                    "field_name": f.get("name", ""),
                    "label": f.get("label", "") or "",
                    "description": f.get("description", "") or "",
                    "ai_context": (f.get("ai_context", "") or "").strip(),
                    "is_time_dimension": bool((f.get("dimension") or {}).get("is_time")),
                    "expression": expression,
                }
            )
    for m in sm.get("metrics", []) or []:
        expression = ""
        for dialect in ((m.get("expression") or {}).get("dialects") or []):
            expression = dialect.get("expression", "")
            break
        metrics.append(
            {
                "name": m.get("name", ""),
                "description": m.get("description", "") or "",
                "ai_context": (m.get("ai_context", "") or "").strip(),
                "expression": expression,
            }
        )
    for r in sm.get("relationships", []) or []:
        relationships.append(
            {
                "name": r.get("name", ""),
                "from_dataset": r.get("from", ""),
                "to_dataset": r.get("to", ""),
                "from_columns": json.dumps(r.get("from_columns", []) or []),
                "to_columns": json.dumps(r.get("to_columns", []) or []),
            }
        )
    return datasets, fields, metrics, relationships


# --- ROOT registry ---------------------------------------------------------------


def root_rows() -> list[dict]:
    def row(provider: str, key: str, content: str) -> dict:
        return {"provider": provider, "key": key, "content": content.strip()}

    return [
        row(
            "dbt",
            "overview",
            "# dbt\n"
            "Transformation metadata extracted from the dbt manifest. Tables:\n"
            "agents.dbt_model (one row per model, with description), agents.dbt_column\n"
            "(documented columns incl. unit and code meanings - READ THIS before\n"
            "querying a mart), agents.dbt_dependency (lineage edges).",
        ),
        row("dbt", "model", "One row per dbt model. See agents.dbt_model; join key is unique_id."),
        row("dbt", "column", "Column-level docs. agents.dbt_column.model_id -> agents.dbt_model.unique_id."),
        row("dbt", "dependency", "Direct DAG edges between manifest nodes. See agents.dbt_dependency."),
        row(
            "osi",
            "overview",
            "# OSI (Open Semantic Interchange)\n"
            "Governed semantic definitions. agents.osi_metric holds the official\n"
            "metric expressions (e.g. revenue = SUM(total_amount)); agents.osi_dataset\n"
            "and agents.osi_field describe the governed datasets; agents.osi_relationship\n"
            "lists join paths between datasets.",
        ),
        row("osi", "dataset", "One row per governed dataset. See agents.osi_dataset."),
        row("osi", "field", "Dataset fields with labels and ai_context. See agents.osi_field."),
        row("osi", "metric", "GOVERNED metric definitions - use these expressions verbatim. See agents.osi_metric."),
        row("osi", "relationship", "Join paths between datasets. See agents.osi_relationship."),
        row(
            "tlc_demo",
            "overview",
            "# NYC TLC lakehouse demo\n"
            "Business data lives in the `lake` catalog: lake.raw.* (source tables),\n"
            "lake.marts.* (governed, dbt-built). January 2024 only. Complaints are\n"
            "synthetic demo data; trips and zones are real NYC TLC public data.",
        ),
        row(
            "tlc_demo",
            "skills/metric_questions",
            "# Answering metric questions\n"
            "1. Look up the metric in agents.osi_metric and use its expression.\n"
            "2. Prefer lake.marts.daily_zone_metrics (pickup_date, zone, trip_count,\n"
            "   revenue, complaint_count) - it already encodes the governed rollup.\n"
            "3. Only fall back to lake.marts.fct_trips for grains the rollup lacks.\n"
            "Example: weekly revenue = SELECT date_trunc('week', pickup_date), SUM(revenue)\n"
            "FROM lake.marts.daily_zone_metrics GROUP BY 1 ORDER BY 1;",
        ),
        row(
            "tlc_demo",
            "skills/complaint_questions",
            "# Answering complaint-content questions\n"
            "Use the hybrid search tool over the `complaints` dataset for anything\n"
            "about WHAT passengers said (it fuses vector + keyword retrieval).\n"
            "Use SQL on lake.marts.fct_complaints for counts, categories, refunds.",
        ),
        row(
            "tlc_demo",
            "costs",
            "# Query guidance\n"
            "lake.raw.yellow_trips has ~3M rows - aggregate, never SELECT *.\n"
            "lake.marts.daily_zone_metrics has ~7.5k rows - prefer it.",
        ),
    ]


def main() -> None:
    if not MANIFEST.exists():
        raise SystemExit(f"{MANIFEST} not found - run dbt first (demo.py transform)")

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    osi = yaml.safe_load(OSI_FILE.read_text(encoding="utf-8"))

    catalog = get_catalog()
    catalog.create_namespace_if_not_exists(NAMESPACE_AGENTS)

    models, columns, deps = dbt_tables(manifest)
    datasets, fields, metrics, relationships = osi_tables(osi)

    print("building agents schema (opendatainfrastructure.com spec) on Iceberg")
    write(catalog, "root", pa.schema([s("provider", False), s("key", False), s("content", False)]), root_rows())
    write(
        catalog,
        "dbt_model",
        pa.schema([s("unique_id", False), s("name", False), s("schema_name"), s("materialization"), s("description"), s("file_path"), s("tags")]),
        models,
    )
    write(catalog, "dbt_column", pa.schema([s("model_id", False), s("column_name", False), s("data_type"), s("description")]), columns)
    write(
        catalog,
        "dbt_dependency",
        pa.schema([s("upstream_id", False), s("downstream_id", False), s("upstream_type"), s("downstream_type")]),
        deps,
    )
    write(
        catalog,
        "osi_dataset",
        pa.schema([s("name", False), s("source_table", False), s("primary_key"), s("description"), s("ai_context")]),
        datasets,
    )
    write(
        catalog,
        "osi_field",
        pa.schema(
            [s("dataset_name", False), s("field_name", False), s("label"), s("description"), s("ai_context"), pa.field("is_time_dimension", pa.bool_()), s("expression")]
        ),
        fields,
    )
    write(catalog, "osi_metric", pa.schema([s("name", False), s("description"), s("ai_context"), s("expression")]), metrics)
    write(
        catalog,
        "osi_relationship",
        pa.schema([s("name", False), s("from_dataset", False), s("to_dataset", False), s("from_columns"), s("to_columns")]),
        relationships,
    )
    print("agents schema ready - agents start at lake.agents.root")


if __name__ == "__main__":
    main()
