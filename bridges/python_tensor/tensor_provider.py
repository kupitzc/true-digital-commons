#!/usr/bin/env python3
"""PyTorch / NumPy / stdlib tensor provider speaking tdc.invoke.v1 over stdio-ndjson."""
from __future__ import annotations

import hashlib
import json
import math
import sys


def _canonical_sha256(obj: object) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _run_linear_softmax(x: list[list[float]], w: list[list[float]], b: list[float]) -> tuple[list[list[float]], list[list[float]], str]:
    try:
        import torch  # type: ignore[import-not-found]

        xt = torch.tensor(x, dtype=torch.float64)
        wt = torch.tensor(w, dtype=torch.float64)
        bt = torch.tensor(b, dtype=torch.float64)
        logits = xt @ wt + bt
        probs = torch.softmax(logits, dim=-1)
        return logits.tolist(), probs.tolist(), f"pytorch-{torch.__version__}"
    except ImportError:
        pass

    try:
        import numpy as np

        xa = np.asarray(x, dtype=np.float64)
        wa = np.asarray(w, dtype=np.float64)
        ba = np.asarray(b, dtype=np.float64)
        logits = xa @ wa + ba
        shifted = logits - np.max(logits, axis=-1, keepdims=True)
        exps = np.exp(shifted)
        probs = exps / np.sum(exps, axis=-1, keepdims=True)
        return logits.tolist(), probs.tolist(), f"numpy-{np.__version__}"
    except ImportError:
        pass

    # Pure Python stdlib fallback (zero dependencies)
    logits_out: list[list[float]] = []
    probs_out: list[list[float]] = []
    for row in x:
        l_row = [sum(row[k] * w[k][j] for k in range(len(w))) + b[j] for j in range(len(b))]
        m = max(l_row)
        exps = [math.exp(v - m) for v in l_row]
        s = sum(exps)
        logits_out.append(l_row)
        probs_out.append([v / s for v in exps])
    return logits_out, probs_out, "python-stdlib"


def main() -> int:
    raw = sys.stdin.readline()
    if not raw.strip():
        return 1
    req = json.loads(raw)
    inputs = req["inputs"]
    logits, probs, backend = _run_linear_softmax(inputs["x"], inputs["weights"], inputs["bias"])
    outputs = {"logits": logits, "probs": probs}
    receipt = {
        "schema_version": "tdc.receipt.v1",
        "request_id": req["request_id"],
        "capability_id": req["capability_id"],
        "status": "OK",
        "runtime": {
            "ecosystem": "pytorch" if backend.startswith("pytorch") else "python",
            "backend": backend,
            "version": sys.version.split()[0],
        },
        "outputs": outputs,
        "artifacts": [],
        "output_sha256": _canonical_sha256(outputs),
    }
    sys.stdout.write(json.dumps(receipt, separators=(",", ":"), allow_nan=False) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
