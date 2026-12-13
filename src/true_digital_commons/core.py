"""Core validation, canonical hashing, cross-ecosystem invocation, and border checking for TDC."""
from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any

CAPABILITY_SCHEMA = "tdc.capability.v1"
INVOKE_SCHEMA = "tdc.invoke.v1"
RECEIPT_SCHEMA = "tdc.receipt.v1"

ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
VALID_ECOSYSTEMS = frozenset({"pytorch", "python", "onnx", "java", "dotnet", "rust", "node", "cpp", "arrow", "go", "multi"})
VALID_TRANSPORTS = frozenset({"stdio-ndjson", "arrow-ipc-file"})
VALID_PORT_KINDS = frozenset({"tensor", "arrow_table", "json"})


class BorderViolationError(ValueError):
    """Raised when a cross-ecosystem provider violates declared shape, finite, schema, or SHA-256 borders."""


def canonical_json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False).encode("utf-8")


def canonical_sha256(obj: Any) -> str:
    return hashlib.sha256(canonical_json_bytes(obj)).hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_capability(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["Capability descriptor must be a JSON object."]
    if data.get("schema_version") != CAPABILITY_SCHEMA:
        errors.append(f"schema_version must be {CAPABILITY_SCHEMA!r}")
    cid = data.get("id")
    if not isinstance(cid, str) or not ID_RE.fullmatch(cid):
        errors.append(f"Invalid capability id: {cid!r}")
    if not isinstance(data.get("version"), str) or not data["version"].strip():
        errors.append("version must be a non-empty string")
    if data.get("ecosystem") not in VALID_ECOSYSTEMS:
        errors.append(f"ecosystem must be one of {sorted(VALID_ECOSYSTEMS)}")
    if not isinstance(data.get("license"), str) or len(data["license"].strip()) < 2:
        errors.append("license must be a valid SPDX expression string")
    if data.get("transport") not in VALID_TRANSPORTS:
        errors.append(f"transport must be one of {sorted(VALID_TRANSPORTS)}")
    cmd = data.get("command")
    if not isinstance(cmd, list) or not cmd or not all(isinstance(x, str) and x for x in cmd):
        errors.append("command must be a non-empty list of non-empty strings")

    for section in ("inputs", "outputs"):
        ports = data.get(section)
        if not isinstance(ports, dict) or not ports:
            errors.append(f"{section} must be a non-empty object")
            continue
        for pname, pspec in ports.items():
            if not isinstance(pspec, dict) or pspec.get("kind") not in VALID_PORT_KINDS:
                errors.append(f"{section}.{pname}: kind must be one of {sorted(VALID_PORT_KINDS)}")
                continue
            if pspec.get("kind") == "tensor" and "shape" in pspec:
                sh = pspec["shape"]
                if not isinstance(sh, list) or not all(v is None or (isinstance(v, int) and v > 0) for v in sh):
                    errors.append(f"{section}.{pname}: invalid tensor shape {sh!r}")

    borders = data.get("borders")
    if not isinstance(borders, dict):
        errors.append("borders must be an object")
    else:
        for req_b in ("finite_only", "deterministic"):
            if not isinstance(borders.get(req_b), bool):
                errors.append(f"borders.{req_b} must be a boolean")
    return errors


def _infer_tensor_shape_and_check_finite(val: Any, *, finite_only: bool) -> list[int]:
    if isinstance(val, bool):
        raise BorderViolationError("Tensor elements must be numeric, not bool")
    if isinstance(val, (int, float)):
        if finite_only and not math.isfinite(float(val)):
            raise BorderViolationError(f"Non-finite tensor element: {val!r}")
        return []
    if isinstance(val, list):
        if not val:
            return [0]
        first_shape = _infer_tensor_shape_and_check_finite(val[0], finite_only=finite_only)
        for item in val[1:]:
            sub_shape = _infer_tensor_shape_and_check_finite(item, finite_only=finite_only)
            if sub_shape != first_shape:
                raise BorderViolationError(f"Ragged tensor: {sub_shape} != {first_shape}")
        return [len(val), *first_shape]
    raise BorderViolationError(f"Unexpected tensor value type: {type(val).__name__}")


def verify_receipt_borders(
    cap: dict[str, Any],
    request_id: str,
    receipt: dict[str, Any],
    *,
    artifact_root: Path | None = None,
) -> None:
    """Independently verify wire schema, output SHA-256, tensor shape/finiteness, and Arrow IPC artifacts."""
    if not isinstance(receipt, dict) or receipt.get("schema_version") != RECEIPT_SCHEMA:
        raise BorderViolationError(f"Receipt schema_version must be {RECEIPT_SCHEMA!r}")
    if receipt.get("request_id") != request_id:
        raise BorderViolationError(f"Receipt request_id {receipt.get('request_id')!r} != {request_id!r}")
    if receipt.get("capability_id") != cap["id"]:
        raise BorderViolationError(f"Receipt capability_id {receipt.get('capability_id')!r} != {cap['id']!r}")
    if receipt.get("status") != "OK":
        raise BorderViolationError(f"Provider returned non-OK status: {receipt.get('status')!r} ({receipt.get('error', '')})")

    outputs = receipt.get("outputs")
    if not isinstance(outputs, dict):
        raise BorderViolationError("Receipt outputs must be an object")
    expected_sha = canonical_sha256(outputs)
    if receipt.get("output_sha256") != expected_sha:
        raise BorderViolationError(f"output_sha256 mismatch: {receipt.get('output_sha256')} != {expected_sha}")

    borders = cap["borders"]
    finite_only = bool(borders.get("finite_only", True))
    max_bytes = borders.get("max_output_bytes")
    if isinstance(max_bytes, int) and len(canonical_json_bytes(outputs)) > max_bytes:
        raise BorderViolationError(f"Output exceeds max_output_bytes={max_bytes}")

    for port_name, port_spec in cap["outputs"].items():
        if port_name not in outputs:
            raise BorderViolationError(f"Missing declared output port: {port_name!r}")
        kind = port_spec["kind"]
        val = outputs[port_name]
        if kind == "tensor":
            actual_shape = _infer_tensor_shape_and_check_finite(val, finite_only=finite_only)
            declared_shape = port_spec.get("shape")
            if declared_shape is not None:
                if len(actual_shape) != len(declared_shape):
                    raise BorderViolationError(
                        f"Port {port_name!r}: rank mismatch actual={actual_shape} expected={declared_shape}"
                    )
                for got, want in zip(actual_shape, declared_shape, strict=True):
                    if want is not None and got != want:
                        raise BorderViolationError(
                            f"Port {port_name!r}: shape mismatch actual={actual_shape} expected={declared_shape}"
                        )
        elif kind == "arrow_table":
            if not isinstance(val, dict) or not isinstance(val.get("artifact_file"), str):
                raise BorderViolationError(f"Port {port_name!r}: arrow_table output must provide artifact_file")
            if artifact_root is None:
                raise BorderViolationError(f"Port {port_name!r}: missing artifact_root for Arrow verification")
            art_path = (artifact_root / val["artifact_file"]).resolve()
            if not art_path.is_relative_to(artifact_root.resolve()) or not art_path.is_file():
                raise BorderViolationError(f"Port {port_name!r}: artifact file missing or outside artifact_root")
            if val.get("sha256") != file_sha256(art_path):
                raise BorderViolationError(f"Port {port_name!r}: Arrow artifact SHA-256 mismatch")
            req_fields = list(port_spec.get("arrow_fields") or [])
            if req_fields:
                try:
                    import pyarrow.ipc as pa_ipc
                except ImportError as exc:
                    raise BorderViolationError("pyarrow required to verify arrow_fields border") from exc
                with pa_ipc.open_file(art_path) as reader:
                    schema_names = set(reader.schema.names)
                missing = [f for f in req_fields if f not in schema_names]
                if missing:
                    raise BorderViolationError(f"Port {port_name!r}: Arrow schema missing fields {missing}")


def invoke_capability(
    capability_path: Path,
    inputs: dict[str, Any],
    *,
    timeout_sec: float = 30.0,
    artifact_dir: Path | None = None,
) -> dict[str, Any]:
    cap_file = capability_path.resolve()
    cap = json.loads(cap_file.read_text(encoding="utf-8"))
    errs = validate_capability(cap)
    if errs:
        raise ValueError(f"Invalid capability {cap_file.name}: {'; '.join(errs)}")

    cap_dir = cap_file.parent
    cmd = [
        sys.executable if tok == "{python}" else str(cap_dir) if tok == "{capability_dir}" else tok.replace("{capability_dir}", str(cap_dir))
        for tok in cap["command"]
    ]
    req_id = f"req-{uuid.uuid4().hex[:12]}"

    def _run_with_dir(art_root: Path) -> dict[str, Any]:
        req_payload = {
            "schema_version": INVOKE_SCHEMA,
            "request_id": req_id,
            "capability_id": cap["id"],
            "inputs": inputs,
            "artifact_dir": str(art_root),
        }
        line = json.dumps(req_payload, separators=(",", ":"), allow_nan=False) + "\n"
        proc = subprocess.run(
            cmd,
            input=line,
            cwd=str(cap_dir),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[-800:]
            raise RuntimeError(f"Provider exited {proc.returncode}: {detail}")
        out_lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
        if not out_lines:
            raise BorderViolationError("Provider emitted empty stdout")
        receipt = json.loads(out_lines[-1])
        verify_receipt_borders(cap, req_id, receipt, artifact_root=art_root)
        return receipt

    if artifact_dir is not None:
        artifact_dir.mkdir(parents=True, exist_ok=True)
        return _run_with_dir(artifact_dir)
    with tempfile.TemporaryDirectory(prefix="tdc_art_") as tmp:
        return _run_with_dir(Path(tmp))


def probe_ecosystems() -> dict[str, Any]:
    """Inspect installed local runtimes and Python interop libraries cleanly."""
    import importlib.util

    binaries = {
        name: shutil.which(name)
        for name in ("python", "uv", "java", "javac", "dotnet", "node", "npm", "rustc", "cargo", "go", "gcc")
    }
    py_libs = {
        mod: bool(importlib.util.find_spec(mod))
        for mod in ("numpy", "pyarrow", "torch", "onnx", "onnxruntime", "safetensors", "duckdb")
    }
    return {
        "schema_version": "tdc.doctor.v1",
        "python_version": sys.version.split()[0],
        "binaries": {k: bool(v) for k, v in binaries.items()},
        "python_libraries": py_libs,
    }
