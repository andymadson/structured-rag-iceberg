"""Shared helpers: .env loading and the PyIceberg catalog for the demo lakehouse.

Every script in this repo talks to the same Project Nessie Iceberg REST catalog
backed by MinIO. Host-side clients always pass explicit S3 settings so they never
depend on server-vended config (which would point at in-network hostnames).
"""

from __future__ import annotations

import os
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"

NAMESPACE_RAW = "raw"
NAMESPACE_MARTS = "marts"
NAMESPACE_AGENTS = "agents"


def load_env() -> dict[str, str]:
    """Read .env (falling back to .env.example) into a dict, without overriding
    variables already set in the process environment."""
    env: dict[str, str] = {}
    for candidate in (REPO_ROOT / ".env", REPO_ROOT / ".env.example"):
        if candidate.exists():
            for line in candidate.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                env.setdefault(key.strip(), value.strip())
            break
    for key, value in env.items():
        env[key] = os.environ.get(key, value)
    return env


def catalog_properties(env: dict[str, str] | None = None) -> dict[str, str]:
    env = env or load_env()
    nessie_port = env.get("NESSIE_PORT", "19120")
    minio_port = env.get("MINIO_API_PORT", "9000")
    return {
        "type": "rest",
        "uri": f"http://localhost:{nessie_port}/iceberg",
        "s3.endpoint": f"http://localhost:{minio_port}",
        "s3.access-key-id": env.get("MINIO_ROOT_USER", "minioadmin"),
        "s3.secret-access-key": env.get("MINIO_ROOT_PASSWORD", "minioadmin"),
        "s3.region": "us-east-1",
        # clients bring their own creds; never use Nessie's request signing
        "s3.remote-signing-enabled": "false",
        "py-io-impl": "pyiceberg.io.pyarrow.PyArrowFileIO",
    }


def get_catalog(retries: int = 30, delay: float = 2.0):
    """Connect to the Nessie Iceberg REST catalog, waiting for it to be ready."""
    from pyiceberg.catalog import load_catalog

    last_error: Exception | None = None
    for _ in range(retries):
        try:
            return load_catalog("lake", **catalog_properties())
        except Exception as exc:  # noqa: BLE001 - want to retry on any startup error
            last_error = exc
            time.sleep(delay)
    raise RuntimeError(f"Nessie catalog not reachable after {retries} tries: {last_error}")


def drop_table_if_exists(catalog, identifier: str) -> None:
    from pyiceberg.exceptions import NoSuchTableError, RESTError

    try:
        catalog.drop_table(identifier)
    except NoSuchTableError:
        pass
    except RESTError as exc:
        # Nessie can report a missing table as a generic REST error
        # ("Key '<ns>.<table>' does not exist") instead of a 404
        if "does not exist" not in str(exc):
            raise
