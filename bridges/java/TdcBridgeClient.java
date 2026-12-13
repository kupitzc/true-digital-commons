import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.List;
import java.util.UUID;

/**
 * Zero-dependency JDK 17+ bridge invoking a PyTorch / Python TDC provider over tdc.invoke.v1 (stdio-ndjson).
 *
 * Compile & run (JDK 17+):
 *   javac bridges/java/TdcBridgeClient.java
 *   java -cp bridges/java TdcBridgeClient bridges/python_tensor/tensor_provider.py python3
 */
public final class TdcBridgeClient {
    public static void main(String[] args) throws Exception {
        if (args.length < 1) {
            System.err.println("Usage: java TdcBridgeClient <provider_script.py> [python_exe]");
            System.exit(2);
        }
        Path provider = Path.of(args[0]).toAbsolutePath().normalize();
        String pythonExe = args.length >= 2 ? args[1] : "python3";
        String reqId = "java-" + UUID.randomUUID().toString().replace("-", "").substring(0, 12);

        String requestJson = """
            {"schema_version":"tdc.invoke.v1","request_id":"%s","capability_id":"py-tensor-softmax-v1",\
            "inputs":{"x":[[1.0,2.0,3.0],[-1.0,0.5,2.0]],"weights":[[0.5,-0.25],[1.0,0.5],[-0.5,1.0]],"bias":[0.1,-0.2]}}"""
            .formatted(reqId);

        ProcessBuilder pb = new ProcessBuilder(List.of(pythonExe, "-B", provider.toString()));
        pb.directory(provider.getParent().toFile());
        Process proc = pb.start();

        try (BufferedWriter writer = new BufferedWriter(
                new OutputStreamWriter(proc.getOutputStream(), StandardCharsets.UTF_8))) {
            writer.write(requestJson);
            writer.newLine();
            writer.flush();
        }

        StringBuilder stdout = new StringBuilder();
        try (BufferedReader reader = new BufferedReader(
                new InputStreamReader(proc.getInputStream(), StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) {
                if (!line.isBlank()) {
                    stdout.setLength(0);
                    stdout.append(line.trim());
                }
            }
        }
        int exit = proc.waitFor();
        if (exit != 0) {
            String err = new String(proc.getErrorStream().readAllBytes(), StandardCharsets.UTF_8);
            throw new IllegalStateException("Provider exited " + exit + ": " + err);
        }

        String receipt = stdout.toString();
        if (!receipt.contains("\"schema_version\":\"tdc.receipt.v1\"")
                || !receipt.contains("\"request_id\":\"" + reqId + "\"")
                || !receipt.contains("\"status\":\"OK\"")
                || !receipt.contains("\"output_sha256\":\"")) {
            throw new IllegalStateException("Invalid TDC receipt: " + receipt);
        }
        System.out.println("[TDC JAVA->PYTHON OK] request_id=" + reqId + " receipt_bytes=" + receipt.length());
    }
}
