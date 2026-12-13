"""Core validation, canonical hashing, cross-ecosystem invocation, and border checking for TDC."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any

from true_digital_commons.jcs import jcs_bytes

CAPABILITY_SCHEMA = "tdc.capability.v1"
INVOKE_SCHEMA = "tdc.invoke.v1"
RECEIPT_SCHEMA = "tdc.receipt.v1"

ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
HEX64_RE = re.compile(r"^[a-f0-9]{64}$")
MAX_TENSOR_RANK = 16

VALID_ECOSYSTEMS = frozenset({"pytorch", "python", "onnx", "java", "dotnet", "rust", "node", "cpp", "arrow", "go", "multi"})
VALID_TRANSPORTS = frozenset({"stdio-ndjson", "arrow-ipc-file"})
VALID_PORT_KINDS = frozenset({"tensor", "arrow_table", "json"})
ALLOWED_CAPABILITY_KEYS = frozenset({
    "schema_version",
    "id",
    "version",
    "title",
    "description",
    "ecosystem",
    "license",
    "transport",
    "command",
    "inputs",
    "outputs",
    "borders",
    "interop_standards",
})
ALLOWED_BORDER_KEYS = frozenset({"finite_only", "deterministic", "tolerance_atol", "max_output_bytes"})
ALLOWED_PORT_KEYS = frozenset({"kind", "dtype", "shape", "arrow_fields"})

_SAFE_ENV_KEYS = frozenset({
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "OS",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PROGRAMW6432",
    "PROGRAMDATA",
    "ALLUSERSPROFILE",
    "COMMONPROGRAMFILES",
    "COMMONPROGRAMFILES(X86)",
    "TEMP",
    "TMP",
    "TMPDIR",
    "HOME",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "APPDATA",
    "LOCALAPPDATA",
    "LANG",
    "LC_ALL",
    "PYTHONUTF8",
    "PYTHONIOENCODING",
    "VIRTUAL_ENV",
    "CONDA_PREFIX",
    "DOTNET_ROOT",
    "DOTNET_NOLOGO",
    "DOTNET_CLI_TELEMETRY_OPTOUT",
    "DOTNET_SKIP_FIRST_TIME_EXPERIENCE",
    "NUGET_PACKAGES",
    "JAVA_HOME",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
})


class BorderViolationError(ValueError):
    """Raised when a cross-ecosystem provider violates declared shape, finite, schema, or SHA-256 borders."""


def _strict_json_object_pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, val in pairs:
        if key in obj:
            raise BorderViolationError(f"Duplicate JSON object key rejected: {key!r}")
        obj[key] = val
    return obj


def _reject_non_finite_json_constant(token: str) -> Any:
    raise BorderViolationError(f"Non-standard JSON numeric constant rejected: {token!r}")


def _is_strict_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _is_strict_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def canonical_json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False).encode("utf-8")


def canonical_sha256(obj: Any) -> str:
    return hashlib.sha256(canonical_json_bytes(obj)).hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def minimal_subprocess_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Return a scrubbed environment containing only safe OS/runtime variables (never ambient secrets)."""
    env = {k: v for k, v in os.environ.items() if k.upper() in _SAFE_ENV_KEYS}
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("DOTNET_NOLOGO", "1")
    env.setdefault("DOTNET_CLI_TELEMETRY_OPTOUT", "1")
    if extra:
        env.update(extra)
    return env


def _validate_command_token(tok: str) -> str | None:
    if "\x00" in tok:
        return "command token contains NUL byte"
    if "{capability_dir}" in tok:
        suffix = tok.replace("{capability_dir}", "")
        parts = [p for p in re.split(r"[\\/]+", suffix) if p]
        if ".." in parts:
            return f"command token escapes capability_dir: {tok!r}"
    return None


def validate_capability(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["Capability descriptor must be a JSON object."]

    unknown_top = sorted(set(data.keys()) - ALLOWED_CAPABILITY_KEYS)
    if unknown_top:
        errors.append(f"Unknown top-level properties: {unknown_top}")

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
    else:
        for tok in cmd:
            tok_err = _validate_command_token(tok)
            if tok_err:
                errors.append(tok_err)

    for section in ("inputs", "outputs"):
        ports = data.get(section)
        if not isinstance(ports, dict) or not ports:
            errors.append(f"{section} must be a non-empty object")
            continue
        for pname, pspec in ports.items():
            if not isinstance(pspec, dict) or pspec.get("kind") not in VALID_PORT_KINDS:
                errors.append(f"{section}.{pname}: kind must be one of {sorted(VALID_PORT_KINDS)}")
                continue
            unknown_port = sorted(set(pspec.keys()) - ALLOWED_PORT_KEYS)
            if unknown_port:
                errors.append(f"{section}.{pname}: unknown port properties {unknown_port}")
            if pspec.get("kind") == "tensor" and "shape" in pspec:
                sh = pspec["shape"]
                if (
                    not isinstance(sh, list)
                    or len(sh) > MAX_TENSOR_RANK
                    or not all(v is None or (_is_strict_int(v) and v > 0) for v in sh)
                ):
                    errors.append(f"{section}.{pname}: invalid tensor shape {sh!r}")
            if "arrow_fields" in pspec:
                af = pspec["arrow_fields"]
                if not isinstance(af, list) or not all(isinstance(f, str) and f for f in af):
                    errors.append(f"{section}.{pname}: arrow_fields must be a list of non-empty strings")

    borders = data.get("borders")
    if not isinstance(borders, dict):
        errors.append("borders must be an object")
    else:
        unknown_b = sorted(set(borders.keys()) - ALLOWED_BORDER_KEYS)
        if unknown_b:
            errors.append(f"borders: unknown properties {unknown_b}")
        for req_b in ("finite_only", "deterministic"):
            if not isinstance(borders.get(req_b), bool):
                errors.append(f"borders.{req_b} must be a boolean")
        if "max_output_bytes" in borders:
            mob = borders["max_output_bytes"]
            if not _is_strict_int(mob) or mob < 64:
                errors.append(f"borders.max_output_bytes must be an integer >= 64, got {mob!r}")
        if "tolerance_atol" in borders:
            tol = borders["tolerance_atol"]
            if not _is_strict_number(tol) or not math.isfinite(float(tol)) or float(tol) < 0.0:
                errors.append(f"borders.tolerance_atol must be a finite number >= 0, got {tol!r}")

    if "interop_standards" in data:
        istd = data["interop_standards"]
        if not isinstance(istd, list) or not all(isinstance(s, str) and s.strip() for s in istd):
            errors.append("interop_standards must be a list of non-empty strings")

    return errors


def _infer_tensor_shape_and_check_finite(val: Any, *, finite_only: bool, depth: int = 0) -> list[int]:
    if depth > MAX_TENSOR_RANK:
        raise BorderViolationError(f"Tensor nesting exceeds maximum rank {MAX_TENSOR_RANK}")
    if isinstance(val, bool):
        raise BorderViolationError("Tensor elements must be numeric, not bool")
    if isinstance(val, (int, float)):
        if finite_only and not math.isfinite(float(val)):
            raise BorderViolationError(f"Non-finite tensor element: {val!r}")
        return []
    if isinstance(val, list):
        if not val:
            return [0]
        first_shape = _infer_tensor_shape_and_check_finite(val[0], finite_only=finite_only, depth=depth + 1)
        for item in val[1:]:
            sub_shape = _infer_tensor_shape_and_check_finite(item, finite_only=finite_only, depth=depth + 1)
            if sub_shape != first_shape:
                raise BorderViolationError(f"Ragged tensor: {sub_shape} != {first_shape}")
        return [len(val), *first_shape]
    raise BorderViolationError(f"Unexpected tensor value type: {type(val).__name__}")


def _check_tensor_port(port_name: str, val: Any, port_spec: dict[str, Any], *, finite_only: bool) -> None:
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


def validate_inputs_against_capability(cap: dict[str, Any], inputs: dict[str, Any]) -> None:
    """Validate caller inputs against declared capability ports before spawning a provider."""
    if not isinstance(inputs, dict):
        raise BorderViolationError("Invocation inputs must be a JSON object")
    finite_only = bool(cap["borders"].get("finite_only", True))
    for port_name, port_spec in cap["inputs"].items():
        if port_name not in inputs:
            raise BorderViolationError(f"Missing declared input port: {port_name!r}")
        if port_spec["kind"] == "tensor":
            _check_tensor_port(port_name, inputs[port_name], port_spec, finite_only=finite_only)


def _resolve_safe_artifact(artifact_root: Path, artifact_file: str, port_name: str) -> Path:
    if not artifact_file or "\x00" in artifact_file:
        raise BorderViolationError(f"Port {port_name!r}: invalid artifact_file {artifact_file!r}")
    rel = Path(artifact_file)
    if rel.is_absolute() or ".." in rel.parts or len(rel.parts) == 0:
        raise BorderViolationError(f"Port {port_name!r}: artifact_file must stay relative to artifact_root: {artifact_file!r}")
    root_resolved = artifact_root.resolve()
    raw_target = root_resolved / rel
    if raw_target.is_symlink():
        raise BorderViolationError(f"Port {port_name!r}: symlink artifact refused: {artifact_file!r}")
    art_path = raw_target.resolve()
    if not art_path.is_relative_to(root_resolved) or not art_path.is_file():
        raise BorderViolationError(f"Port {port_name!r}: artifact file missing or outside artifact_root")
    return art_path


def _verify_arrow_table_borders(
    port_name: str,
    val: dict[str, Any],
    port_spec: dict[str, Any],
    artifact_root: Path | None,
    *,
    finite_only: bool,
) -> None:
    if not isinstance(val, dict) or not isinstance(val.get("artifact_file"), str):
        raise BorderViolationError(f"Port {port_name!r}: arrow_table output must provide artifact_file")
    if artifact_root is None:
        raise BorderViolationError(f"Port {port_name!r}: missing artifact_root for Arrow verification")
    art_path = _resolve_safe_artifact(artifact_root, val["artifact_file"], port_name)
    if not isinstance(val.get("sha256"), str) or not HEX64_RE.fullmatch(val["sha256"]):
        raise BorderViolationError(f"Port {port_name!r}: invalid Arrow artifact sha256")
    if val["sha256"] != file_sha256(art_path):
        raise BorderViolationError(f"Port {port_name!r}: Arrow artifact SHA-256 mismatch")

    req_fields = list(port_spec.get("arrow_fields") or [])
    need_arrow_inspect = bool(req_fields) or finite_only or ("rows" in val) or ("columns" in val)
    if not need_arrow_inspect:
        return

    try:
        import pyarrow as pa
        import pyarrow.ipc as pa_ipc
    except ImportError as exc:
        raise BorderViolationError("pyarrow required to verify Arrow IPC borders") from exc

    with pa_ipc.open_file(art_path) as reader:
        table = reader.read_all()

    schema_names = list(table.schema.names)
    missing = [f for f in req_fields if f not in schema_names]
    if missing:
        raise BorderViolationError(f"Port {port_name!r}: Arrow schema missing fields {missing}")
    if "rows" in val and (not _is_strict_int(val["rows"]) or val["rows"] != table.num_rows):
        raise BorderViolationError(
            f"Port {port_name!r}: Arrow row count mismatch receipt={val['rows']!r} actual={table.num_rows}"
        )
    if "columns" in val and val["columns"] != schema_names:
        raise BorderViolationError(
            f"Port {port_name!r}: Arrow columns mismatch receipt={val['columns']!r} actual={schema_names!r}"
        )
    if finite_only:
        for field in table.schema:
            if pa.types.is_floating(field.type):
                for item in table.column(field.name).to_pylist():
                    if item is not None and not math.isfinite(float(item)):
                        raise BorderViolationError(
                            f"Port {port_name!r}: non-finite float in Arrow column {field.name!r}: {item!r}"
                        )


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
        raise BorderViolationError(
            f"Provider returned non-OK status: {receipt.get('status')!r} ({receipt.get('error', '')})"
        )

    outputs = receipt.get("outputs")
    if not isinstance(outputs, dict):
        raise BorderViolationError("Receipt outputs must be an object")
    runtime = receipt.get("runtime")
    canon_mode = (
        runtime.get("canonicalization", "tdc-v0.1-json")
        if isinstance(runtime, dict)
        else "tdc-v0.1-json"
    )
    try:
        if canon_mode == "tdc-v0.1-json":
            expected_bytes = canonical_json_bytes(outputs)
        elif canon_mode == "rfc8785-jcs":
            expected_bytes = jcs_bytes(outputs)
        else:
            raise BorderViolationError(f"Unsupported canonicalization mode: {canon_mode!r}")
    except (TypeError, ValueError) as exc:
        if isinstance(exc, BorderViolationError):
            raise
        raise BorderViolationError(f"Outputs cannot be canonicalized under {canon_mode!r}: {exc}") from exc
    expected_sha = hashlib.sha256(expected_bytes).hexdigest()
    if receipt.get("output_sha256") != expected_sha:
        raise BorderViolationError(f"output_sha256 mismatch: {receipt.get('output_sha256')} != {expected_sha}")

    borders = cap["borders"]
    finite_only = bool(borders.get("finite_only", True))
    max_bytes = borders.get("max_output_bytes")
    if _is_strict_int(max_bytes) and len(expected_bytes) > max_bytes:
        raise BorderViolationError(f"Output exceeds max_output_bytes={max_bytes}")

    for port_name, port_spec in cap["outputs"].items():
        if port_name not in outputs:
            raise BorderViolationError(f"Missing declared output port: {port_name!r}")
        kind = port_spec["kind"]
        val = outputs[port_name]
        if kind == "tensor":
            _check_tensor_port(port_name, val, port_spec, finite_only=finite_only)
        elif kind == "arrow_table":
            _verify_arrow_table_borders(port_name, val, port_spec, artifact_root, finite_only=finite_only)


def invoke_capability(
    capability_path: Path,
    inputs: dict[str, Any],
    *,
    timeout_sec: float = 30.0,
    artifact_dir: Path | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    cap_file = capability_path.resolve()
    cap = json.loads(cap_file.read_text(encoding="utf-8"))
    errs = validate_capability(cap)
    if errs:
        raise ValueError(f"Invalid capability {cap_file.name}: {'; '.join(errs)}")
    validate_inputs_against_capability(cap, inputs)

    req_id = request_id or f"req-{uuid.uuid4().hex[:12]}"
    if not REQUEST_ID_RE.fullmatch(req_id):
        raise BorderViolationError(f"Invalid request_id: {req_id!r}")

    cap_dir = cap_file.parent.resolve()
    cmd: list[str] = []
    for tok in cap["command"]:
        if tok == "{python}":
            cmd.append(sys.executable)
        elif "{capability_dir}" in tok:
            expanded = tok.replace("{capability_dir}", str(cap_dir))
            if not Path(expanded).resolve().is_relative_to(cap_dir):
                raise BorderViolationError(f"Command path escapes capability_dir: {tok!r}")
            cmd.append(expanded)
        else:
            cmd.append(tok)

    max_bytes = cap["borders"].get("max_output_bytes")
    raw_stdout_limit = (max_bytes * 2 + 8192) if _is_strict_int(max_bytes) else None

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
            env=minimal_subprocess_env(),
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
        raw_stdout = proc.stdout or ""
        if raw_stdout_limit is not None and len(raw_stdout.encode("utf-8")) > raw_stdout_limit:
            raise BorderViolationError(f"Provider stdout exceeds bounded limit ({raw_stdout_limit} bytes)")
        # subprocess text mode normalizes CRLF. Unicode line separators can occur in JSON strings.
        out_lines = [ln for ln in raw_stdout.split("\n") if ln.strip(" \t\r")]
        if len(out_lines) != 1:
            raise BorderViolationError(
                f"Provider must emit exactly 1 NDJSON receipt line on stdout, got {len(out_lines)}"
            )
        receipt = json.loads(
            out_lines[0],
            object_pairs_hook=_strict_json_object_pairs_hook,
            parse_constant=_reject_non_finite_json_constant,
        )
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
