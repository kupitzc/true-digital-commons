"""1:1 exporters from tdc.capability.v1 to MCP Tool definitions and Harmonizer guarded_run.v1 recipes."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from true_digital_commons.core import RECEIPT_SCHEMA, validate_capability

GUARDED_RUN_SCHEMA = "harmonizer.guarded_run.v1"
_HEX64_PATTERN = "^[a-f0-9]{64}$"


def _clean_path_ref(path_ref: str | Path, label: str) -> str:
    raw = path_ref.as_posix() if isinstance(path_ref, Path) else str(path_ref)
    if not raw.strip() or "\x00" in raw:
        raise ValueError(f"{label} must be a non-empty path without NUL bytes")
    return Path(raw).as_posix()


def _tensor_scalar_schema(dtype: str | None) -> dict[str, Any]:
    dt = (dtype or "").lower()
    if dt.startswith(("int", "uint")):
        return {"type": "integer"}
    return {"type": "number"}


def port_to_json_schema(
    port_name: str,
    port_spec: dict[str, Any],
    *,
    finite_only: bool = True,
) -> dict[str, Any]:
    """Convert one declared tdc.capability.v1 input/output port into a Draft 2020-12 JSON Schema."""
    kind = port_spec["kind"]
    if kind == "tensor":
        dtype = port_spec.get("dtype")
        shape = port_spec.get("shape")
        scalar = _tensor_scalar_schema(dtype)
        if shape is None:
            schema: dict[str, Any] = {
                "anyOf": [scalar, {"type": "array"}],
            }
        elif len(shape) == 0:
            schema = dict(scalar)
        else:
            node: dict[str, Any] = dict(scalar)
            for dim in reversed(shape):
                arr: dict[str, Any] = {"type": "array", "items": node}
                if dim is not None:
                    arr["minItems"] = dim
                    arr["maxItems"] = dim
                node = arr
            schema = node
        parts = [f"TDC tensor port '{port_name}'"]
        if dtype:
            parts.append(f"dtype={dtype}")
        if shape is not None:
            parts.append(f"shape={shape}")
        if finite_only:
            parts.append("finite_only=true")
        schema["description"] = "; ".join(parts)
        return schema

    if kind == "arrow_table":
        fields = list(port_spec.get("arrow_fields") or [])
        desc = f"TDC Apache Arrow IPC table port '{port_name}'"
        if fields:
            desc += f" (required fields: {', '.join(fields)})"
        return {
            "type": "object",
            "description": desc,
            "required": ["artifact_file", "sha256"],
            "additionalProperties": True,
            "properties": {
                "artifact_file": {"type": "string", "minLength": 1},
                "sha256": {"type": "string", "pattern": _HEX64_PATTERN},
                "rows": {"type": "integer", "minimum": 0},
                "columns": {"type": "array", "items": {"type": "string"}},
            },
        }

    # kind == "json" — arbitrary JSON value (object, array, primitive)
    return {
        "description": f"TDC JSON port '{port_name}' (arbitrary JSON value)",
    }


def capability_to_mcp_tool(cap: dict[str, Any]) -> dict[str, Any]:
    """Map a validated tdc.capability.v1 descriptor 1:1 into an MCP Tool definition."""
    errs = validate_capability(cap)
    if errs:
        raise ValueError(f"Invalid capability descriptor: {'; '.join(errs)}")

    borders = cap["borders"]
    finite_only = bool(borders.get("finite_only", True))
    deterministic = bool(borders.get("deterministic", False))

    in_props = {
        name: port_to_json_schema(name, spec, finite_only=finite_only)
        for name, spec in sorted(cap["inputs"].items())
    }
    out_props = {
        name: port_to_json_schema(name, spec, finite_only=finite_only)
        for name, spec in sorted(cap["outputs"].items())
    }

    title = cap.get("title") or cap["id"]
    base_desc = (cap.get("description") or title).strip()
    border_note = (
        f"[TDC {cap['version']} | ecosystem={cap['ecosystem']} | transport={cap['transport']} | "
        f"license={cap['license']} | finite_only={str(finite_only).lower()} | "
        f"deterministic={str(deterministic).lower()}]"
    )
    description = f"{base_desc} {border_note}" if base_desc else border_note

    return {
        "name": cap["id"],
        "title": title,
        "description": description,
        "inputSchema": {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "properties": in_props,
            "required": sorted(cap["inputs"].keys()),
            "additionalProperties": False,
        },
        "outputSchema": {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "properties": out_props,
            "required": sorted(cap["outputs"].keys()),
            "additionalProperties": True,
        },
        # v1 describes transport and repeatable results. It has no effect declarations.
        "annotations": {"title": title},
        "_meta": {
            "tdc": {
                "schema_version": cap["schema_version"],
                "id": cap["id"],
                "version": cap["version"],
                "ecosystem": cap["ecosystem"],
                "license": cap["license"],
                "transport": cap["transport"],
                "borders": dict(borders),
                "interop_standards": list(cap.get("interop_standards") or []),
            }
        },
    }


def capability_to_guarded_recipe(
    cap: dict[str, Any],
    capability_path: str | Path,
    *,
    input_path: str | Path | None = None,
    artifact_dir: str | Path | None = None,
    timeout_sec: float = 30.0,
    recipe_name: str | None = None,
) -> dict[str, Any]:
    """Export a validated tdc.capability.v1 descriptor as a Harmonizer guarded_run.v1 recipe.

    Produces a deterministic 2-node guarded pipeline when `input_path` is provided
    (`validate_capability` -> `invoke_capability` with strict JSON/receipt/SHA-256 guards),
    or a 1-node `validate_capability` recipe when `input_path` is omitted.
    """
    errs = validate_capability(cap)
    if errs:
        raise ValueError(f"Invalid capability descriptor: {'; '.join(errs)}")

    if isinstance(timeout_sec, bool) or not isinstance(timeout_sec, (int, float)):
        raise TypeError(f"timeout_sec must be a positive finite number, got {timeout_sec!r}")
    if not math.isfinite(float(timeout_sec)) or float(timeout_sec) <= 0.0:
        raise ValueError(f"timeout_sec must be a positive finite number, got {timeout_sec!r}")

    cap_ref = _clean_path_ref(capability_path, "capability_path")
    name = (recipe_name or f"tdc-{cap['id']}").strip()
    if not name:
        raise ValueError("recipe_name must be a non-empty string")

    validate_node: dict[str, Any] = {
        "id": "validate_capability",
        "cmd": [
            "{python}",
            "-B",
            "-m",
            "true_digital_commons.cli",
            "validate",
            cap_ref,
            "--json",
        ],
        "timeout_sec": 30,
        "guards": [
            {"type": "exit_code", "expected": 0},
            {
                "type": "json_schema",
                "required_keys": ["valid", "errors", "id"],
                "types": {"valid": "bool", "errors": "list", "id": "str"},
                "equals": {"valid": True, "id": cap["id"]},
            },
        ],
        "on_pass": "invoke_capability" if input_path is not None else "DONE",
        "on_fail": "ESCALATE",
    }

    nodes: list[dict[str, Any]] = [validate_node]

    if input_path is not None:
        in_ref = _clean_path_ref(input_path, "input_path")
        invoke_cmd = [
            "{python}",
            "-B",
            "-m",
            "true_digital_commons.cli",
            "invoke",
            cap_ref,
            "--input",
            in_ref,
            "--timeout",
            str(float(timeout_sec)),
            "--json",
        ]
        if artifact_dir is not None:
            invoke_cmd.extend(["--artifact-dir", _clean_path_ref(artifact_dir, "artifact_dir")])

        invoke_guards: list[dict[str, Any]] = [
            {"type": "exit_code", "expected": 0},
            {
                "type": "json_schema",
                "required_keys": [
                    "schema_version",
                    "request_id",
                    "capability_id",
                    "status",
                    "runtime",
                    "outputs",
                    "artifacts",
                    "output_sha256",
                ],
                "types": {
                    "schema_version": "str",
                    "request_id": "str",
                    "capability_id": "str",
                    "status": "str",
                    "runtime": "dict",
                    "outputs": "dict",
                    "artifacts": "list",
                    "output_sha256": "str",
                },
                "equals": {
                    "schema_version": RECEIPT_SCHEMA,
                    "capability_id": cap["id"],
                    "status": "OK",
                },
            },
            {
                "type": "stdout_regex",
                "pattern": r'"output_sha256"\s*:\s*"[a-f0-9]{64}"',
            },
        ]
        for port_name in sorted(cap["outputs"].keys()):
            invoke_guards.append({"type": "stdout_contains", "text": f'"{port_name}"'})

        nodes.append({
            "id": "invoke_capability",
            "cmd": invoke_cmd,
            "timeout_sec": max(float(timeout_sec) + 15.0, 30.0),
            "guards": invoke_guards,
            "on_pass": "DONE",
            "on_fail": "ESCALATE",
        })

    return {
        "schema_version": GUARDED_RUN_SCHEMA,
        "name": name,
        "description": (
            f"Harmonizer guarded deterministic pipeline for TDC capability {cap['id']} "
            f"({cap['ecosystem']} / {cap['transport']})."
        ),
        "start": "validate_capability",
        "nodes": nodes,
    }
