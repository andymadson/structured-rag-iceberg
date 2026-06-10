"""End-to-end verification suite - every demo capability must pass.

Run after `python demo.py all` (or any time) to prove the stack works:
storage, catalog, raw data, time travel, dbt, semantic layer, published
marts, agents schema, federation, hybrid search, and governed agent chat.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _lake import REPO_ROOT, get_catalog, load_env

ENV = load_env()
SPICE = f"http://localhost:{ENV.get('SPICE_HTTP_PORT', '8090')}"
NESSIE = f"http://localhost:{ENV.get('NESSIE_PORT', '19120')}"
MINIO = f"http://localhost:{ENV.get('MINIO_API_PORT', '9000')}"

PASS, FAIL = 0, 0


def check(label: str, fn) -> None:
    global PASS, FAIL
    try:
        detail = fn() or ""
        PASS += 1
        print(f"  [pass] {label}" + (f"  ({detail})" if detail else ""))
    except Exception as exc:  # noqa: BLE001
        FAIL += 1
        print(f"  [FAIL] {label}: {type(exc).__name__}: {exc}")


def http(url: str, payload=None, content_type="application/json", timeout=300):
    data = None
    if payload is not None:
        data = payload.encode() if isinstance(payload, str) else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": content_type})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def sql(query: str):
    return http(f"{SPICE}/v1/sql", payload=query, content_type="text/plain")


def main() -> None:
    # --no-spice: run only the lakehouse checks (1-9). Used by CI, where there
    # is no Ollama and therefore no Spice runtime.
    with_spice = "--no-spice" not in sys.argv

    catalog = get_catalog()

    # 1 - storage
    check("minio live", lambda: urllib.request.urlopen(f"{MINIO}/minio/health/live", timeout=10) and "")

    # 2 - catalog
    def c2():
        cfg = http(f"{NESSIE}/iceberg/v1/config")
        ns = {t[0] for t in catalog.list_namespaces()}
        assert {"raw", "marts", "agents"} <= ns, f"namespaces: {ns}"
        return f"warehouse={cfg['defaults']['warehouse']}, namespaces={sorted(ns)}"
    check("nessie iceberg rest + namespaces", c2)

    # 3 - raw rows
    observed = {"trips": 0}

    def c3():
        zones = len(catalog.load_table("raw.taxi_zones").scan().to_arrow())
        complaints = len(catalog.load_table("raw.complaints").scan().to_arrow())
        trips = len(catalog.load_table("raw.yellow_trips").scan(selected_fields=("vendor_id",)).to_arrow())
        observed["trips"] = trips
        assert zones == 265 and complaints >= 400 and trips >= 2_900_000
        return f"zones={zones}, complaints={complaints}, trips={trips:,}"
    check("raw tables seeded", c3)

    # 4 - time travel via Nessie tag
    def c4():
        now = len(catalog.load_table("raw.yellow_trips").scan(selected_fields=("vendor_id",)).to_arrow())
        then = len(catalog.load_table("raw.yellow_trips@jan-first-half").scan(selected_fields=("vendor_id",)).to_arrow())
        assert then < now, f"then={then}, now={now}"
        return f"@jan-first-half={then:,} < main={now:,}"
    check("catalog time travel (tag)", c4)

    # 5/6/7 - dbt + duckdb attach + metricflow
    dbt_env = {"DBT_SEND_ANONYMOUS_USAGE_STATS": "false", "DBT_PROFILES_DIR": ".", "PYTHONUTF8": "1"}
    import os
    full_env = {**os.environ, **{k: ENV.get(k, v) for k, v in {"MINIO_ROOT_USER": "minioadmin", "MINIO_ROOT_PASSWORD": "minioadmin", "MINIO_API_PORT": "9000", "NESSIE_PORT": "19120"}.items()}, **dbt_env}
    bin_dir = REPO_ROOT / ".venv" / ("Scripts" if os.name == "nt" else "bin")
    exe = ".exe" if os.name == "nt" else ""

    def tool(name: str) -> str:
        # prefer the repo venv (demo.py setup); fall back to PATH (CI installs
        # requirements into the runner's system Python and has no .venv)
        candidate = bin_dir / f"{name}{exe}"
        if candidate.exists():
            return str(candidate)
        found = shutil.which(name)
        assert found, f"{name} not found in .venv or PATH - run: python demo.py setup"
        return found

    def run_tool(cmd):
        proc = subprocess.run(
            cmd, cwd=str(REPO_ROOT / "dbt"), env=full_env,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        assert proc.returncode == 0, (proc.stdout + proc.stderr)[-400:]
        return proc.stdout

    def c5():
        out = run_tool([tool("dbt"), "build", "--no-use-colors"])
        m = re.search(r"PASS=(\d+).*?ERROR=(\d+)", out, re.S)
        assert m and m.group(2) == "0", out[-300:]
        return f"{m.group(1)} passing"
    check("dbt build (reads Iceberg via DuckDB ATTACH)", c5)
    check("mf validate-configs (semantic layer)", lambda: run_tool([tool("mf"), "validate-configs"]) and "")

    def c7():
        out = run_tool([tool("mf"), "query", "--metrics", "revenue,trip_count", "--group-by", "metric_time__week"])
        assert "2024-01" in out
        return "weekly revenue rows returned"
    check("mf query returns governed metrics", c7)

    # 8 - marts published
    def c8():
        rows = len(catalog.load_table("marts.daily_zone_metrics").scan().to_arrow())
        assert rows > 5_000
        return f"daily_zone_metrics={rows:,}"
    check("marts published to Iceberg", c8)

    # 9 - agents schema
    def c9():
        counts = {}
        for t in ("root", "dbt_model", "dbt_column", "dbt_dependency", "osi_dataset", "osi_field", "osi_metric", "osi_relationship"):
            counts[t] = len(catalog.load_table(f"agents.{t}").scan().to_arrow())
            assert counts[t] > 0, f"agents.{t} empty"
        return ", ".join(f"{k}={v}" for k, v in counts.items())
    check("agents schema populated (8 tables)", c9)

    if not with_spice:
        print(f"\n{PASS} passed, {FAIL} failed (spice checks skipped)")
        sys.exit(1 if FAIL else 0)

    # 10 - spice federation
    def c10():
        rows = sql(
            "SELECT m.borough, SUM(m.revenue) AS revenue, SUM(m.complaint_count) AS complaints "
            "FROM lake.marts.daily_zone_metrics m GROUP BY 1 ORDER BY complaints DESC LIMIT 1"
        )
        assert rows and rows[0]["borough"] == "Manhattan"
        agents_rows = sql("SELECT count(*) AS n FROM lake.agents.dbt_column")[0]["n"]
        assert agents_rows >= 40
        return f"top borough={rows[0]['borough']}, agents.dbt_column={agents_rows}"
    check("spice federated SQL (marts + agents)", c10)

    # 11 - hybrid search
    def c11():
        hybrid = http(f"{SPICE}/v1/search", {"text": "driver took a longer route than necessary", "datasets": ["complaints"], "limit": 5})
        ids = [r["primary_key"]["complaint_id"] for r in hybrid["results"]]
        assert any(i in ids for i in range(1, 7)), f"paraphrase cluster not retrieved: {ids}"
        fused = sql(
            "SELECT complaint_id, _fused_score FROM rrf("
            "vector_search(complaints, 'overcharged on a trip to JFK'), "
            "text_search(complaints, 'overcharged on a trip to JFK')) LIMIT 3"
        )
        assert fused and "_fused_score" in fused[0]
        return f"hybrid ids={ids[:3]}, rrf top={fused[0]['complaint_id']}"
    check("hybrid search (vector+BM25, RRF)", c11)

    # 12 - governed agent chat
    def c12():
        resp = http(f"{SPICE}/v1/chat/completions", {
            "model": "taxi-agent",
            "messages": [{"role": "user", "content": "How many yellow taxi trips are in the lakehouse in total? Answer with the number."}],
        })
        answer = resp["choices"][0]["message"]["content"].replace(",", "")
        # accept the exact count or a rounded million form (e.g. "2.96 million"),
        # derived from the actual table so a TLC file revision can't break this
        exact = str(observed["trips"])
        approx = f"{observed['trips'] / 1_000_000:.2f}"
        assert exact in answer or approx in answer or exact[:4] in answer, answer[:200]
        return "agent answered with grounded trip count"
    check("agent chat with SQL tool use", c12)

    print(f"\n{PASS} passed, {FAIL} failed")
    if FAIL:
        sys.exit(1)
    print("ALL CHECKS PASSED - the stack is demo-ready")


if __name__ == "__main__":
    main()
