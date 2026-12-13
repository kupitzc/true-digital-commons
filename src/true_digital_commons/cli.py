"""True Digital Commons reference CLI (`tdc`)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from true_digital_commons.core import (
    BorderViolationError,
    invoke_capability,
    probe_ecosystems,
    validate_capability,
)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="True Digital Commons (tdc.bridge.v1) conformance & bridge CLI.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pv = sub.add_parser("validate", help="Validate a tdc.capability.v1 descriptor")
    pv.add_argument("capability", type=Path)
    pv.add_argument("--json", action="store_true")

    pi = sub.add_parser("invoke", help="Invoke a capability over tdc.invoke.v1 and verify borders")
    pi.add_argument("capability", type=Path)
    pi.add_argument("--input", dest="input_file", type=Path, required=True)
    pi.add_argument("--artifact-dir", type=Path)
    pi.add_argument("--timeout", type=float, default=30.0)
    pi.add_argument("--json", action="store_true")

    pd = sub.add_parser("doctor", help="Probe available local ecosystems and interop libraries")
    pd.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "doctor":
            info = probe_ecosystems()
            if args.json:
                print(json.dumps(info, indent=2))
            else:
                bins = ", ".join(k for k, ok in info["binaries"].items() if ok) or "none"
                libs = ", ".join(k for k, ok in info["python_libraries"].items() if ok) or "none"
                print(f"TDC Doctor (Python {info['python_version']})")
                print(f"  Runtimes:  {bins}")
                print(f"  Py libs:   {libs}")
            return 0
        if args.cmd == "validate":
            data = json.loads(args.capability.read_text(encoding="utf-8"))
            errs = validate_capability(data)
            if args.json:
                cid = data.get("id") if isinstance(data, dict) else None
                print(json.dumps({"valid": not errs, "errors": errs, "id": cid}, indent=2))
            elif errs:
                print("INVALID:", "; ".join(errs), file=sys.stderr)
            else:
                print(f"VALID: {data['id']} ({data['ecosystem']} / {data['transport']} / {data['license']})")
            return 0 if not errs else 1
        if args.cmd == "invoke":
            req = json.loads(args.input_file.read_text(encoding="utf-8"))
            inputs = req["inputs"] if isinstance(req, dict) and "inputs" in req else req
            receipt = invoke_capability(
                args.capability, inputs, timeout_sec=args.timeout, artifact_dir=args.artifact_dir
            )
            if args.json:
                print(json.dumps(receipt, indent=2))
            else:
                print(
                    f"[OK] {receipt['capability_id']} ({receipt['runtime']['backend']}) "
                    f"sha256={receipt['output_sha256'][:16]}"
                )
            return 0
    except BorderViolationError as exc:
        print(f"[BORDER_VIOLATION] {exc}", file=sys.stderr)
        return 4
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
