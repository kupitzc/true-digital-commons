# True Digital Commons draft wire format

`tdc.bridge.v1` is an experimental local interoperability protocol. This revision provides one [JSON Schema](schemas/tdc-capability.v1.schema.json) for a capability descriptor. The request and receipt formats are described below.

## Capability

A `tdc.capability.v1` JSON object declares a lowercase ID, version, ecosystem, license string, transport, command argument list, named input and output ports, and constraint settings under `borders`. Port kinds are `tensor`, `arrow_table` and `json`. A tensor may declare a shape with positive fixed dimensions or `null` wildcards. An Arrow output can list required field names.

The Python launcher resolves `{python}` and `{capability_dir}` in a trusted descriptor and starts the program in the descriptor's directory. Both transports use a JSON request and receipt on standard input and output. The Arrow variant adds a local IPC file. The descriptor is executable configuration and validation grants no authority to run it.

## Request

Send one UTF-8 JSON object followed by a newline. The request identifies a capability and its call. When file exchange is needed the caller supplies an artifact directory it controls.

```json
{"schema_version":"tdc.invoke.v1","request_id":"demo-1","capability_id":"py-tensor-softmax-v1","inputs":{"x":[[1,2,3]],"weights":[[1,0],[0,1],[1,1]],"bias":[0,0]},"artifact_dir":"path/to/artifacts"}
```

## Receipt

The provider emits a `tdc.receipt.v1` object containing the original request and capability IDs, status, runtime metadata, an outputs object, an artifacts list and `output_sha256`. In the tensor example, outputs contain logits and probabilities with a shape declared by the selected capability. The Python client reads the last nonempty output line.

The Python reference client checks the IDs, successful status and output digest. It requires each declared output port and checks any declared output byte bound against the serialized outputs object. For tensors it checks rectangular numeric data, declared dimensions and requested finiteness. An Arrow output contains an `artifact_file` and SHA-256. The verifier resolves the path below its artifact directory, hashes the file and checks any declared column names. It uses the file referenced by the output port for these checks.

The output digest is SHA-256 of the UTF-8 encoding of Python's `json.dumps(outputs, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)`. Cross-language implementations need matching serialization, including float formatting. A successful receipt binds the output bytes to the supplied digest. An independent numerical reference is needed to establish accuracy. Dtype, tolerance and determinism declarations describe intended behavior. The generic client does not independently establish them.

## Interoperability scope

Python currently supplies the validating client. Java and .NET supply example callers with the checks described in the [README](README.md). Arrow IPC is the shipped file transport. ONNX, Safetensors, cross-language canonicalization vectors and agent-tool adapters are roadmap work.
