#!/usr/bin/env python3
"""Apache Arrow IPC provider speaking tdc.invoke.v1 (readable from Python, Java, Rust, .NET)."""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path

import pyarrow as pa
import pyarrow.ipc as pa_ipc


def _canonical_sha256(obj: object) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def main() -> int:
    req = json.loads(sys.stdin.readline())
    art_dir = Path(req["artifact_dir"])
    art_dir.mkdir(parents=True, exist_ok=True)

    metrics = req["inputs"]["metrics"]
    names = [str(m["name"]) for m in metrics]
    values = [float(m["value"]) for m in metrics]
    denom = sum(abs(v) for v in values) or 1.0
    normalized = [v / denom for v in values]

    table = pa.table(
        {
            "name": pa.array(names, type=pa.string()),
            "value": pa.array(values, type=pa.float64()),
            "normalized": pa.array(normalized, type=pa.float64()),
        }
    )
    # Request identifiers belong to the wire protocol. Allocate file names locally.
    with tempfile.NamedTemporaryFile(dir=art_dir, suffix=".arrow", delete=False) as stream:
        out_path = Path(stream.name)
        with pa_ipc.new_file(stream, table.schema) as writer:
            writer.write_table(table)
    out_name = out_path.name

    art_sha = hashlib.sha256(out_path.read_bytes()).hexdigest()
    outputs = {
        "summary_table": {
            "artifact_file": out_name,
            "rows": table.num_rows,
            "columns": table.schema.names,
            "sha256": art_sha,
        }
    }
    receipt = {
        "schema_version": "tdc.receipt.v1",
        "request_id": req["request_id"],
        "capability_id": req["capability_id"],
        "status": "OK",
        "runtime": {
            "ecosystem": "arrow",
            "backend": f"pyarrow-{pa.__version__}",
            "version": sys.version.split()[0],
        },
        "outputs": outputs,
        "artifacts": [{"file": out_name, "format": "arrow-ipc-file", "sha256": art_sha}],
        "output_sha256": _canonical_sha256(outputs),
    }
    sys.stdout.write(json.dumps(receipt, separators=(",", ":"), allow_nan=False) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
