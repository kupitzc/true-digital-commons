# True Digital Commons — Sprawling Open Campaign Roadmap

This campaign maps how `tdc.bridge.v1` scales from Pass 1's minimal working bridges into a vendor-neutral cross-ecosystem digital commons. Every wave is composed of small, independently verifiable slices that human contributors or AI seats can claim without colliding.

## First independent contribution

Can another runtime reproduce the .NET norm receipt? A Go or Rust reader can start from the [three-row example](README.md#run-the-other-examples). In a pull request, include a command someone else can run, the runtime version, the three norms, and the SHA-256 your reader calculated from the output. The eight [shared fixtures](examples/vectors/jcs-rfc8785-vectors.json) give language implementers a second check on their canonical bytes. A differing result is welcome with the first fixture that disagrees.

## Wave 0 — Core Specification & Pass-1 Proof Bridges (Complete in v0.1-rfc)
- [x] `tdc-spec-v01`: Draft wire specification and capability descriptor JSON Schema.
- [x] Ship all three machine-readable contracts in the wheel. Check eight canonicalization fixtures in Python and .NET. A Node reader independently checks the live three-row norm sample.
- [x] `tdc-cli-core`: Zero-dependency reference CLI (`tdc validate`, `tdc invoke`, `tdc doctor`) with SHA-256 + tensor/Arrow border verification.
- [x] `tdc-bridge-py-dotnet`: Live verified **Python Tensor ↔ C# .NET** cross-runtime bridge (`dotnet run` + `pytest`).
- [x] `tdc-bridge-py-java`: Zero-dependency **JDK 17+ `TdcBridgeClient.java`** bridging PyTorch/Python tensors into Java (CI-ready for JDK 21).
- [x] `tdc-bridge-arrow-ipc`: Live verified **Apache Arrow IPC** typed columnar handoff (`pyarrow`) with schema + SHA-256 border verification.

## Wave 1 — ML, Scientific & Tensor Commons (High-Leverage Quick Wins)
- [ ] `tdc-pytorch-onnx-java`: End-to-end **PyTorch → ONNX export → Java ONNX Runtime & `TdcBridgeClient.java`** differential parity check (`atol <= 1e-5` between PyTorch eager and JVM inference).
- [ ] `tdc-safetensors-mmap`: Zero-copy `safetensors` / `.npy` binary tensor artifact transport for large (>10 MB) tensors across Python, Rust (`candle` / `burn`), Java, and C#.
- [ ] `tdc-rust-crate`: Minimal `tdc-bridge` Rust crate (zero unsafe FFI) speaking `tdc.invoke.v1` + Arrow IPC to Python/PyTorch and JVM providers.
- [ ] `tdc-node-ts-sdk`: Minimal zero-dependency TypeScript/Node 22 `tdc-bridge` client & provider so JS/TS web backends call PyTorch, Arrow, and Rust operators cleanly.
- [ ] `tdc-bayesian-posterior`: Portable posterior-draw interchange (`arviz`/NetCDF/Arrow) bridging Stan, PyMC, NumPyro, and R/Julia diagnostics under identical border checks.

## Wave 2 — Data, Storage & Systems Commons
- [ ] `tdc-arrow-flight-bridge`: Streaming multi-batch handoff over **Apache Arrow Flight** and **ADBC** (Python/Polars/DuckDB ↔ Java/Spark ↔ Rust/DataFusion ↔ .NET).
- [ ] `tdc-duckdb-portable`: Portable DuckDB/Parquet analytical query capabilities callable from Java, Go, Node, and AI agents with deterministic row-hash receipts.
- [ ] `tdc-go-client`: Minimal Go `tdc` client/provider library (`os/exec` + Arrow Go).
- [ ] `tdc-wasm-sandbox`: Optional **WASI / WebAssembly Component Model (WIT)** execution profile for untrusted cross-language plugins.

## Wave 3 — Agent, IDE & Multi-Model Commons (Harmonizer + MCP + A2A)
- [x] Export static MCP tool definitions and Harmonizer validate/invoke recipes from the same descriptor.
- [ ] `tdc-to-mcp-adapter`: Auto-expose any `tdc.capability.v1` descriptor as a live **Model Context Protocol (MCP)** tool with automatic border enforcement on tool results.
- [ ] `tdc-to-hzm-recipe`: Auto-compile multi-step cross-language `TDC` pipelines into **Harmonizer `guarded_run.v1`** recipes (deterministic fast-path with automatic escalation on border drift).
- [ ] `tdc-a2a-card-bridge`: Map `tdc.capability.v1` to **A2A Agent Cards** and **Agent Skills** so agents across Anthropic, OpenAI, Google, and local Ollama invoke the same verified open-source capabilities.

## Wave 4 — Conformance Matrix, Provenance & Commons Sustainability
- [x] Configure the reference bridge checks on Linux, Windows and macOS using the installed wheel, Python 3.12, Java 21, .NET 8 and Node 22. The full runtime and language grid below remains open.
- [ ] `tdc-ci-matrix`: Multi-OS GitHub Actions matrix (Linux/Windows/macOS × Python 3.11–3.13 × JDK 21 × .NET 8 × Rust × Node 22 × Go) verifying every bridge pair against shared conformance fixtures.
- [ ] `tdc-provenance-slsa`: Optional Ed25519 receipt signing (JCS RFC 8785, reusing Harmonizer's signing primitive) + SPDX/in-toto attestations.
- [ ] `tdc-commons-registry`: Lightweight static Git-backed index of verified Apache-2.0 / MIT community bridges (zero central gatekeeper, 100% opt-in Ko-fi / sponsor metadata).
