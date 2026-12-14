import base64
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from true_digital_commons.adapters import capability_to_guarded_recipe, capability_to_mcp_tool
from true_digital_commons.core import invoke_capability
from true_digital_commons.jcs import jcs_dumps, jcs_sha256

ROOT = Path(__file__).resolve().parents[1]
VECTOR_FILE = ROOT / "examples/vectors/jcs-rfc8785-vectors.json"


def load_json(path):
    return json.loads(path.read_bytes())


def contract(name):
    schema = load_json(ROOT / f"schemas/tdc-{name}.v1.schema.json")
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


@pytest.mark.parametrize("provider", ["python_tensor", "arrow_ipc", "dotnet_provider", "project_guide"])
def test_descriptor_exports(provider):
    path = ROOT / "bridges" / provider / "capability.json"
    cap = load_json(path)
    contract("capability").validate(cap)
    tool = capability_to_mcp_tool(cap)
    assert tool["name"] == cap["id"]
    assert tool["annotations"] == {"title": tool["title"]}
    assert tool["_meta"]["tdc"]["borders"] == cap["borders"]
    assert tool["_meta"]["tdc"]["transport"] == cap["transport"]
    for section in ("input", "output"):
        schema = tool[section + "Schema"]
        Draft202012Validator.check_schema(schema)
        assert set(schema["required"]) == set(cap[section + "s"])
    recipe = capability_to_guarded_recipe(cap, path.relative_to(ROOT), input_path="sample.json")
    assert recipe["start"] == "validate_capability"
    assert [node["on_pass"] for node in recipe["nodes"]] == ["invoke_capability", "DONE"]


def test_receipt_preserves_unicode_line_separators(tmp_path):
    cap = load_json(ROOT / "bridges/python_tensor/capability.json")
    cap.update(command=["{python}", "{capability_dir}/echo.py"],
               inputs={"text": {"kind": "json"}}, outputs={"text": {"kind": "json"}})
    descriptor = tmp_path / "capability.json"
    descriptor.write_text(json.dumps(cap), encoding="utf-8")
    (tmp_path / "echo.py").write_text(
        'import json, sys, hashlib\n'
        'req = json.load(sys.stdin)\n'
        'out = req["inputs"]\n'
        'raw = json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode("utf-8")\n'
        'print(json.dumps(dict(schema_version="tdc.receipt.v1", request_id=req["request_id"], '
        'capability_id=req["capability_id"], status="OK", outputs=out, artifacts=[], '
        'runtime={"ecosystem":"python","backend":"echo","version":"1"}, '
        'output_sha256=hashlib.sha256(raw).hexdigest()), ensure_ascii=False))\n',
        encoding="utf-8",
    )
    inputs = {"text": "first\u2028second\u2029third"}
    receipt = invoke_capability(descriptor, inputs, artifact_dir=tmp_path)
    contract("receipt").validate(receipt)
    assert receipt["outputs"] == inputs


def test_python_canonical_vectors():
    for vector in load_json(VECTOR_FILE)["vectors"]:
        assert jcs_dumps(vector["input"]) == vector["expected_canonical"], vector["id"]
        assert jcs_sha256(vector["input"]) == vector["expected_sha256"], vector["id"]


def test_guides_bind_both_roles_and_keep_text_out_of_receipt():
    directory = ROOT / "bridges/project_guide"
    inputs = load_json(directory / "sample_request.json")["inputs"]
    receipt = invoke_capability(directory / "capability.json", inputs, request_id="guide-demo")
    contract("receipt").validate(receipt)
    verified = receipt["outputs"]["verified"]
    assert verified == {**inputs["anchor"], "sha256": {
        k: hashlib.sha256(base64.b64decode(v)).hexdigest()
        for k, v in inputs["documents_b64"].items()}}
    assert jcs_sha256(receipt["outputs"]) == receipt["output_sha256"]
    assert "Verify the" not in json.dumps(receipt)


@pytest.mark.parametrize("change", ["bytes", "role", "project", "pin", "extra", "duplicate"])
def test_guide_failures_are_private(change):
    import sys

    directory = ROOT / "bridges/project_guide"
    inputs = load_json(directory / "sample_request.json")["inputs"]
    docs = inputs["documents_b64"]
    if change == "bytes":
        docs["usage"] = base64.b64encode(b"new private sentence").decode()
    elif change == "role":
        docs["usage"], docs["description"] = docs["description"], docs["usage"]
    elif change == "project":
        inputs["anchor"]["project_id"] = "other-demo"
    elif change == "pin":
        inputs["anchor"]["manifest_sha256"] = "0" * 64
    elif change == "extra":
        docs["preferences"] = docs["usage"]
    else:
        raw = base64.b64decode(inputs["manifest_b64"]).replace(b"{", b'{"project_id":"other",', 1)
        inputs["manifest_b64"] = base64.b64encode(raw).decode()
        inputs["anchor"]["manifest_sha256"] = hashlib.sha256(raw).hexdigest()
    req = {"schema_version":"tdc.invoke.v1", "capability_id":"project-guide-verify-v1",
           "request_id":"fixture", "inputs":inputs}
    result = subprocess.run([sys.executable, str(directory / "verify.py")],
                            input=json.dumps(req).encode(), capture_output=True, check=False)
    assert result.returncode != 0 and not result.stdout
    assert result.stderr.strip() == b"Guide verification failed."


@pytest.mark.skipif(not shutil.which("dotnet"), reason=".NET SDK required")
def test_dotnet_canonical_vectors():
    project = ROOT / "bridges/dotnet_provider/TdcDotnetProvider.csproj"
    raw = subprocess.check_output(
        ["dotnet", "run", "--project", str(project), "--", "--jcs-vectors", str(VECTOR_FILE)],
        encoding="utf-8", timeout=120,
    )
    actual = json.loads(raw)["results"]
    vectors = load_json(VECTOR_FILE)["vectors"]
    assert set(actual) == {vector["id"] for vector in vectors}
    for vector in vectors:
        assert actual[vector["id"]] == {
            "canonical": vector["expected_canonical"], "sha256": vector["expected_sha256"]
        }


@pytest.mark.skipif(not shutil.which("dotnet"), reason=".NET SDK required")
def test_sample_receipt_and_numeric_reference():
    directory = ROOT / "bridges/dotnet_provider"
    cap = load_json(directory / "capability.json")
    inputs = load_json(directory / "sample_request.json")["inputs"]
    request_id = "norm-sample"
    contract("invoke").validate({
        "schema_version": "tdc.invoke.v1",
        "request_id": request_id,
        "capability_id": cap["id"],
        "inputs": inputs,
    })
    receipt = invoke_capability(directory / "capability.json", inputs, request_id=request_id,
                                timeout_sec=120)
    contract("receipt").validate(receipt)
    assert receipt["runtime"]["canonicalization"] == "rfc8785-jcs"
    assert receipt["outputs"]["row_norms"] == [5, 3, 0]
    assert receipt["output_sha256"] == "53c4404ccd14dc88ed280b9f6662ac5083999fdbbd9c40d2694b323a12d6dca1"
