# True Digital Commons draft wire format

`tdc.bridge.v1` is an experimental local interoperability protocol. Its three Draft 2020-12 schemas also ship in the Python wheel. Load them offline with `importlib.resources.files("true_digital_commons").joinpath("schemas")`. [Capability](schemas/tdc-capability.v1.schema.json) · [Request](schemas/tdc-invoke.v1.schema.json) · [Receipt](schemas/tdc-receipt.v1.schema.json)

## Capability

A `tdc.capability.v1` JSON object declares a lowercase ID, version, ecosystem, license string, transport, command argument list, named input and output ports, and constraint settings under `borders`. Port kinds are `tensor`, `arrow_table` and `json`. A tensor may declare a shape with positive fixed dimensions or `null` wildcards. An Arrow output can list required field names.

The Python launcher resolves `{python}` and `{capability_dir}` in a trusted descriptor and starts the program in the descriptor's directory. Both transports use a JSON request and receipt on standard input and output. The Arrow variant adds a local IPC file. The descriptor is executable configuration and validation grants no authority to run it.

## Request

Send one UTF-8 JSON object followed by a newline. The request identifies a capability and its call. When file exchange is needed the caller supplies an artifact directory it controls.

```json
{"schema_version":"tdc.invoke.v1","request_id":"demo-1","capability_id":"py-tensor-softmax-v1","inputs":{"x":[[1,2,3]],"weights":[[1,0],[0,1],[1,1]],"bias":[0,0]},"artifact_dir":"path/to/artifacts"}
```

## Receipt

The provider emits a `tdc.receipt.v1` object containing the original request and capability IDs, status, runtime metadata, an outputs object, an artifacts list and `output_sha256`. In the tensor example, outputs contain logits and probabilities with a shape declared by the selected capability. The Python client requires exactly one nonempty NDJSON receipt line on standard output. Providers can send diagnostics to standard error.

The Python reference client checks the IDs, successful status and output digest. It requires each declared output port and checks any declared output byte bound against the serialized outputs object. For tensors it checks rectangular numeric data, declared dimensions and requested finiteness. An Arrow output contains an `artifact_file` and SHA-256. The verifier resolves the path below its artifact directory, hashes the file and checks any declared column names. It uses the file referenced by the output port for these checks.

The output digest covers only the `outputs` object. The `runtime.canonicalization` field selects the byte representation before SHA-256.

| Profile | Input to SHA-256 |
| --- | --- |
| Omitted or `tdc-v0.1-json` | UTF-8 encoding of Python's `json.dumps(outputs, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)` |
| `rfc8785-jcs` | UTF-8 canonical JSON with ECMAScript number formatting and UTF-16 property sorting. The reference implementations require integer inputs to be exactly representable in binary64. [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785) |

The Python client rejects unknown profiles. A digest establishes agreement on the encoded output. The .NET sample includes an independent numerical reference for its answer. Dtype, tolerance and determinism are provider declarations.

## Interoperability scope

The CLI exports an MCP tool definition and a Harmonizer validation or invocation recipe. MCP output preserves the declared transport and determinism under `_meta.tdc`. Its optional behavior hints are omitted because v1 has no fields declaring filesystem effects, repeat-call effects or external access. Live MCP serving remains a roadmap item. The language examples and their checks are listed in the [README](README.md).
