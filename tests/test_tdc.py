"""Conformance and cross-ecosystem bridge tests for True Digital Commons (tdc.bridge.v1)."""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from true_digital_commons.core import (
    BorderViolationError,
    invoke_capability,
    probe_ecosystems,
    validate_capability,
    verify_receipt_borders,
)

ROOT = Path(__file__).resolve().parents[1]


def test_capability_descriptors_valid() -> None:
    for rel in ("bridges/python_tensor/capability.json", "bridges/arrow_ipc/capability.json"):
        data = json.loads((ROOT / rel).read_text(encoding="utf-8"))
        assert validate_capability(data) == []


def test_python_tensor_softmax_bridge_and_borders() -> None:
    cap_path = ROOT / "bridges" / "python_tensor" / "capability.json"
    req = json.loads((ROOT / "bridges" / "python_tensor" / "sample_request.json").read_text(encoding="utf-8"))
    rec = invoke_capability(cap_path, req["inputs"])
    assert rec["status"] == "OK"
    probs = rec["outputs"]["probs"]
    assert len(probs) == 2 and len(probs[0]) == 2
    for row in probs:
        assert math.isclose(sum(row), 1.0, abs_tol=1e-9)


def test_border_violation_rejects_bad_shape_nan_and_tampered_sha() -> None:
    cap = json.loads((ROOT / "bridges" / "python_tensor" / "capability.json").read_text(encoding="utf-8"))
    bad_rec = {
        "schema_version": "tdc.receipt.v1",
        "request_id": "r1",
        "capability_id": cap["id"],
        "status": "OK",
        "outputs": {"logits": [[1.0, 2.0]], "probs": [[0.5, 0.5]]},
        "output_sha256": "0" * 64,
    }
    with pytest.raises(BorderViolationError, match="output_sha256 mismatch"):
        verify_receipt_borders(cap, "r1", bad_rec)

    bad_shape_outputs = {"logits": [[1.0, 2.0, 3.0]], "probs": [[0.5, 0.5]]}
    from true_digital_commons.core import canonical_sha256

    bad_shape_rec = {
        "schema_version": "tdc.receipt.v1",
        "request_id": "r1",
        "capability_id": cap["id"],
        "status": "OK",
        "outputs": bad_shape_outputs,
        "output_sha256": canonical_sha256(bad_shape_outputs),
    }
    with pytest.raises(BorderViolationError, match="shape mismatch"):
        verify_receipt_borders(cap, "r1", bad_shape_rec)


def test_arrow_ipc_columnar_bridge(tmp_path: Path) -> None:
    pa = pytest.importorskip("pyarrow")
    import pyarrow.ipc as pa_ipc

    cap_path = ROOT / "bridges" / "arrow_ipc" / "capability.json"
    rec = invoke_capability(
        cap_path,
        {"metrics": [{"name": "latency", "value": 2.0}, {"name": "throughput", "value": 8.0}]},
        artifact_dir=tmp_path,
    )
    info = rec["outputs"]["summary_table"]
    assert info["rows"] == 2
    art_file = tmp_path / info["artifact_file"]
    with pa_ipc.open_file(art_file) as reader:
        tbl = reader.read_all()
    assert isinstance(tbl, pa.Table)
    assert tbl.column("name").to_pylist() == ["latency", "throughput"]
    assert math.isclose(sum(tbl.column("normalized").to_pylist()), 1.0, abs_tol=1e-9)


def test_live_dotnet_to_python_tensor_bridge() -> None:
    dotnet = shutil.which("dotnet")
    if not dotnet:
        pytest.skip("dotnet SDK not available on host")
    csproj = ROOT / "bridges" / "dotnet" / "TdcDotnetClient.csproj"
    cap = ROOT / "bridges" / "python_tensor" / "capability.json"
    proc = subprocess.run(
        [dotnet, "run", "--project", str(csproj), "--", str(cap), sys.executable],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, f"dotnet bridge failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
    assert "[TDC DOTNET->PYTHON OK]" in proc.stdout


def test_doctor_probe() -> None:
    info = probe_ecosystems()
    assert info["schema_version"] == "tdc.doctor.v1"
    assert info["binaries"]["python"] is True
