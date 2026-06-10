#!/usr/bin/env python3
"""Cross-platform runner for the Structured RAG on Apache Iceberg demo.

Stdlib only - works with any Python 3.10-3.12 on Windows and macOS.

    python demo.py setup      create .venv and install pinned dependencies
    python demo.py check      preflight: docker, ollama, models, ports
    python demo.py up         start MinIO + Nessie (docker compose)
    python demo.py seed       load NYC taxi data + complaints into Iceberg
    python demo.py transform  dbt build + parse (marts + semantic layer)
    python demo.py metrics    sample MetricFlow queries (semantic layer demo)
    python demo.py publish    write dbt marts back to Iceberg
    python demo.py agents     build the AGENTS schema (context layer)
    python demo.py spice      start/restart the Spice.ai runtime
    python demo.py verify     run the end-to-end verification suite
    python demo.py search     hybrid search ("--compare" shows vector vs BM25 vs RRF)
    python demo.py ask        one-shot agent question with tool-call trace
    python demo.py timetravel catalog time travel via Nessie tags/commits
    python demo.py drift      append fresh complaints (new catalog commit)
    python demo.py preflight  warm up models before going on stage
    python demo.py all        up -> seed -> transform -> publish -> agents -> spice -> verify
    python demo.py down       stop containers (data volumes kept)
    python demo.py reset      stop containers and DELETE all data volumes
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
IS_WINDOWS = os.name == "nt"
VENV_BIN = VENV / ("Scripts" if IS_WINDOWS else "bin")
PYTHON = VENV_BIN / ("python.exe" if IS_WINDOWS else "python")
EXE = ".exe" if IS_WINDOWS else ""


def load_env_file() -> dict[str, str]:
    env: dict[str, str] = {}
    source = ROOT / ".env" if (ROOT / ".env").exists() else ROOT / ".env.example"
    for line in source.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            env[k.strip()] = v.strip()
    # variables set in the shell win over .env values
    for k in env:
        env[k] = os.environ.get(k, env[k])
    return env


ENV = load_env_file()
SPICE = f"http://localhost:{ENV.get('SPICE_HTTP_PORT', '8090')}"
NESSIE = f"http://localhost:{ENV.get('NESSIE_PORT', '19120')}"
CHAT_MODEL = "taxi-agent"


def need_venv() -> None:
    if not PYTHON.exists():
        sys.exit("no .venv found - run: python demo.py setup")


def run(cmd: list, cwd: Path | None = None, check: bool = True) -> int:
    env = {**ENV, **os.environ, "PYTHONUTF8": "1", "DBT_SEND_ANONYMOUS_USAGE_STATS": "false", "DBT_PROFILES_DIR": "."}
    printable = " ".join(str(c) for c in cmd)
    print(f"$ {printable}", flush=True)
    proc = subprocess.run([str(c) for c in cmd], cwd=str(cwd or ROOT), env=env)
    if check and proc.returncode != 0:
        sys.exit(proc.returncode)
    return proc.returncode


def http_json(url: str, payload: dict | None = None, content_type: str = "application/json", timeout: int = 300):
    data = None
    if payload is not None:
        data = payload.encode() if isinstance(payload, str) else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": content_type})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def spice_sql(query: str):
    return http_json(f"{SPICE}/v1/sql", payload=query, content_type="text/plain")


def wait_for(url: str, name: str, tries: int = 60, delay: float = 2.0) -> None:
    for _ in range(tries):
        try:
            urllib.request.urlopen(url, timeout=5)
            print(f"{name} is ready")
            return
        except Exception:
            time.sleep(delay)
    sys.exit(f"{name} did not become ready ({url})")


# --- subcommands -----------------------------------------------------------------


def cmd_setup(_args) -> None:
    if sys.version_info < (3, 10) or sys.version_info >= (3, 13):
        print(f"WARNING: Python {sys.version_info.major}.{sys.version_info.minor} detected; "
              "this demo is tested on 3.10-3.12")
    if not PYTHON.exists():
        run([sys.executable, "-m", "venv", str(VENV)])
    run([PYTHON, "-m", "pip", "install", "--quiet", "--upgrade", "pip"])
    run([PYTHON, "-m", "pip", "install", "--quiet", "-r", "requirements.txt"])
    print("\nvenv ready. Next: python demo.py check")


def cmd_check(_args) -> None:
    ok = True

    def status(label: str, good: bool, hint: str = "") -> None:
        nonlocal ok
        mark = "ok " if good else "FAIL"
        print(f"  [{mark}] {label}" + (f"  -> {hint}" if (hint and not good) else ""))
        ok = ok and good

    print("preflight checks:")
    status("python 3.10-3.12", (3, 10) <= sys.version_info[:2] <= (3, 12), "install Python 3.12")
    status(".venv created", PYTHON.exists(), "run: python demo.py setup")
    docker = shutil.which("docker") is not None
    status("docker CLI installed", docker, "install Docker Desktop")
    if docker:
        engine = subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"], capture_output=True)
        status("docker engine running", engine.returncode == 0, "start Docker Desktop")
    try:
        tags = http_json("http://localhost:11434/api/tags", timeout=5)
        names = [m["name"] for m in tags.get("models", [])]
        status("ollama serving on :11434", True)
        for needed in (ENV.get("OLLAMA_CHAT_MODEL", "qwen2.5:7b"), ENV.get("OLLAMA_EMBED_MODEL", "nomic-embed-text")):
            present = any(n == needed or n.split(":")[0] == needed for n in names)
            status(f"ollama model {needed}", present, f"run: ollama pull {needed}")
    except Exception:
        status("ollama serving on :11434", False, "install + start Ollama, then ollama pull the models")
    onedrive_markers = ("OneDrive", "Dropbox", "Google Drive")
    status("repo outside cloud-synced folders", not any(m in str(ROOT) for m in onedrive_markers),
           "clone to a non-synced path (sync locks break DuckDB files)")
    for port_key in ("MINIO_API_PORT", "NESSIE_PORT", "SPICE_HTTP_PORT"):
        port = int(ENV.get(port_key, {"MINIO_API_PORT": 9000, "NESSIE_PORT": 19120, "SPICE_HTTP_PORT": 8090}[port_key]))
        with socket.socket() as s:
            free = s.connect_ex(("localhost", port)) != 0
        # busy is fine if it's our own stack; just inform
        print(f"  [info] port {port} ({port_key}) {'free' if free else 'in use (ok if the demo stack is already up)'}")
    print("\nall checks passed" if ok else "\nfix the FAIL items above, then re-run python demo.py check")
    if not ok:
        sys.exit(1)


def cmd_up(_args) -> None:
    run(["docker", "compose", "up", "-d", "--wait", "minio", "mc-init", "nessie"])
    wait_for(f"{NESSIE}/iceberg/v1/config", "nessie iceberg rest")


def cmd_seed(_args) -> None:
    need_venv()
    run([PYTHON, ROOT / "scripts" / "seed_lakehouse.py"])


def cmd_transform(_args) -> None:
    need_venv()
    dbt = VENV_BIN / f"dbt{EXE}"
    run([dbt, "build", "--no-use-colors"], cwd=ROOT / "dbt")
    run([dbt, "parse"], cwd=ROOT / "dbt")


def cmd_metrics(_args) -> None:
    need_venv()
    mf = VENV_BIN / f"mf{EXE}"
    print("\n== weekly revenue / trips / tip rate (MetricFlow) ==")
    run([mf, "query", "--metrics", "revenue,trip_count,tip_rate", "--group-by", "metric_time__week",
         "--order", "metric_time__week"], cwd=ROOT / "dbt")
    print("\n== the SQL MetricFlow compiles (semantic query translation) ==")
    run([mf, "query", "--metrics", "revenue", "--group-by", "metric_time__week", "--explain"], cwd=ROOT / "dbt")


def cmd_publish(_args) -> None:
    need_venv()
    run([PYTHON, ROOT / "scripts" / "publish_marts.py"])


def cmd_agents(_args) -> None:
    need_venv()
    run([PYTHON, ROOT / "scripts" / "build_agents_schema.py"])


def cmd_spice(_args) -> None:
    run(["docker", "compose", "--profile", "spice", "up", "-d", "spiced"])
    run(["docker", "compose", "--profile", "spice", "restart", "spiced"])
    wait_for(f"{SPICE}/health", "spice runtime")
    # wait for the federated catalog + accelerated dataset
    for _ in range(30):
        try:
            spice_sql("SELECT 1 FROM lake.raw.taxi_zones LIMIT 1")
            spice_sql("SELECT 1 FROM complaints LIMIT 1")
            print("spice catalog + datasets ready")
            return
        except Exception:
            time.sleep(2)
    print("WARNING: spice started but datasets not confirmed; check: docker logs srag-spiced")


def cmd_verify(_args) -> None:
    need_venv()
    run([PYTHON, ROOT / "scripts" / "verify.py"])


def cmd_search(args) -> None:
    query = args.query or "driver took a longer route than necessary"
    if args.compare:
        print(f'\n== retrieval comparison for: "{query}" ==')
        safe = query.replace("'", "''")
        vector = spice_sql(
            f"SELECT complaint_id, left(complaint_text, 70) AS complaint, round(_score, 3) AS score "
            f"FROM vector_search(complaints, '{safe}') ORDER BY _score DESC LIMIT 5"
        )
        bm25 = spice_sql(
            f"SELECT complaint_id, left(complaint_text, 70) AS complaint, round(_score, 3) AS score "
            f"FROM text_search(complaints, '{safe}') ORDER BY _score DESC LIMIT 5"
        )
        for title, rows in (("VECTOR (semantic)", vector), ("BM25 (keyword)", bm25)):
            print(f"\n-- {title}")
            for r in rows:
                print(f"   [{r.get('score')}] #{r.get('complaint_id')} {r.get('complaint')}")
        print("\n-- HYBRID (/v1/search, RRF-fused)")
    result = http_json(f"{SPICE}/v1/search", {"text": query, "datasets": ["complaints"], "limit": 5})
    for r in result.get("results", []):
        text = next(iter(r.get("matches", {}).values()), "")
        text = text[0] if isinstance(text, list) and text else text
        print(f"   [{round(r.get('_score', 0), 4)}] #{r.get('primary_key', {}).get('complaint_id')} {str(text)[:70]}")
    print(f"\n({result.get('duration_ms')} ms)")


def cmd_ask(args) -> None:
    question = args.question or "Which borough had the most complaints, and what was its governed revenue?"
    print(f"\nQ: {question}\n")
    started = time.time()
    resp = http_json(f"{SPICE}/v1/chat/completions",
                     {"model": CHAT_MODEL, "messages": [{"role": "user", "content": question}]})
    answer = resp["choices"][0]["message"]["content"]
    # show the governed-reasoning trace: which tools the agent called
    try:
        trace = spice_sql(
            "SELECT task, substr(input, 1, 220) AS input FROM runtime.task_history "
            "WHERE task LIKE 'tool_use%' AND start_time >= now() - interval '10 minutes' "
            "ORDER BY start_time DESC LIMIT 6"
        )
        if trace:
            print("-- agent trace (latest tool calls, newest first)")
            for t in trace:
                print(f"   {t['task']}: {t.get('input') or ''}")
            print()
    except Exception:
        pass
    print(f"A: {answer}")
    print(f"\n({round(time.time() - started, 1)}s)")


def cmd_timetravel(_args) -> None:
    need_venv()
    run([PYTHON, ROOT / "scripts" / "time_travel.py"])


def cmd_drift(_args) -> None:
    need_venv()
    run([PYTHON, ROOT / "scripts" / "simulate_drift.py"])


def cmd_preflight(_args) -> None:
    wait_for(f"{SPICE}/health", "spice runtime", tries=5, delay=1)
    print("warming embedding model...")
    http_json(f"{SPICE}/v1/search", {"text": "warm up", "datasets": ["complaints"], "limit": 1})
    print("warming chat model (this loads it into memory)...")
    resp = http_json(f"{SPICE}/v1/chat/completions",
                     {"model": CHAT_MODEL, "messages": [{"role": "user", "content": "Reply with exactly: ready"}]})
    print("chat model:", resp["choices"][0]["message"]["content"].strip()[:40])
    print("\nstage-ready. Tip: set OLLAMA_KEEP_ALIVE=2h (host env) so models stay resident.")


def cmd_all(args) -> None:
    cmd_up(args)
    cmd_seed(args)
    cmd_transform(args)
    cmd_publish(args)
    cmd_agents(args)
    cmd_spice(args)
    cmd_verify(args)


def cmd_down(_args) -> None:
    run(["docker", "compose", "--profile", "spice", "down"])


def cmd_reset(_args) -> None:
    run(["docker", "compose", "--profile", "spice", "down", "-v"])
    for path in (ROOT / "dbt" / "warehouse.duckdb", ROOT / "dbt" / "warehouse.duckdb.wal", ROOT / "dbt" / "target"):
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        elif path.exists():
            path.unlink()
    print("reset complete (downloaded data in data/ kept for offline reuse)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, fn in [
        ("setup", cmd_setup), ("check", cmd_check), ("up", cmd_up), ("seed", cmd_seed),
        ("transform", cmd_transform), ("metrics", cmd_metrics), ("publish", cmd_publish),
        ("agents", cmd_agents), ("spice", cmd_spice), ("verify", cmd_verify),
        ("timetravel", cmd_timetravel), ("drift", cmd_drift), ("preflight", cmd_preflight),
        ("all", cmd_all), ("down", cmd_down), ("reset", cmd_reset),
    ]:
        sub.add_parser(name).set_defaults(fn=fn)
    p_search = sub.add_parser("search")
    p_search.add_argument("query", nargs="?", default=None)
    p_search.add_argument("--compare", action="store_true", help="show vector vs BM25 vs hybrid side by side")
    p_search.set_defaults(fn=cmd_search)
    p_ask = sub.add_parser("ask")
    p_ask.add_argument("question", nargs="?", default=None)
    p_ask.set_defaults(fn=cmd_ask)
    args = parser.parse_args()
    if not (ROOT / ".env").exists():
        shutil.copyfile(ROOT / ".env.example", ROOT / ".env")
        print("created .env from .env.example")
        ENV.update(load_env_file())
    args.fn(args)


if __name__ == "__main__":
    main()
