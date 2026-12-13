# True Digital Commons

True Digital Commons is a draft local protocol for exchanging requests and receipts between programs written in different languages. Its Python reference client can call a tensor provider and verify the returned digest and shape. A second example writes an Apache Arrow IPC table and verifies the file digest and required column names.

| Example | What it checks |
| --- | --- |
| Python client → Python tensor provider | Request and capability IDs, success status, canonical output digest, declared shape, numeric elements and finiteness |
| C# client → Python tensor provider | Request ID, status, finite probabilities in range, and row sums within 0.000001 of one. It displays the provider's digest. |
| Java client → Python tensor provider | A demonstration using a fixed request and selected textual receipt markers |
| Python client → Arrow IPC provider | File location, SHA-256 and required Arrow column names. Use the optional `arrow` dependency. |

## Try a tensor exchange

From the source root, use a Python 3.11+ virtual environment. The tensor example works with the standard library. If PyTorch or NumPy is installed, the example uses that backend and reports it.

```sh
python -m pip install -e .
tdc validate bridges/python_tensor/capability.json
tdc invoke bridges/python_tensor/capability.json --input bridges/python_tensor/sample_request.json --json
```

The receipt includes two rows of logits and probabilities, the provider backend, the request ID and a SHA-256 digest. For Arrow, pass `--artifact-dir` with a directory you own to retain the table after verification. Without it, the Python client removes its temporary directory when the call returns.

A capability descriptor names the executable to start. Inspect the descriptor and trust its provider before using `tdc invoke`. The process inherits your account permissions. A digest can detect altered output when independently recalculated. It does not authenticate a provider or authorize an executable.

## Run the other examples

```sh
# .NET SDK 8+
dotnet run --project bridges/dotnet/TdcDotnetClient.csproj -- bridges/python_tensor/capability.json

# JDK 17+
javac bridges/java/TdcBridgeClient.java
java -cp bridges/java TdcBridgeClient bridges/python_tensor/tensor_provider.py python

# Tests, including Arrow and the .NET example when their runtimes are available
python -m pip install -e ".[dev,arrow]"
python -m pytest -q
```

The [draft specification](SPEC.md) describes the wire format and the exact checks performed today. The [roadmap](CAMPAIGN.md) tracks proposed bridges including ONNX, Rust and Arrow Flight. [Harmonizer](https://github.com/kupitzc/harmonizer-protocol) is a companion project for coordinating tools and agents.

## License

Source, synthetic examples and documentation are available under the [Apache License 2.0](LICENSE). Third-party runtimes and libraries are installed separately under their own licenses. [Optional project support](https://ko-fi.com/kupitzc).
