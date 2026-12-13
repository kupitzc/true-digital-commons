using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

// Zero-dependency C# .NET client invoking a Python/PyTorch TDC provider over tdc.invoke.v1 (stdio-ndjson).
if (args.Length < 1)
{
    Console.Error.WriteLine("Usage: dotnet run --project TdcDotnetClient.csproj -- <capability.json> [python_exe]");
    return 2;
}

string capPath = Path.GetFullPath(args[0]);
string capDir = Path.GetDirectoryName(capPath)!;
string pythonExe = args.Length >= 2 ? args[1] : "python";

using JsonDocument capDoc = JsonDocument.Parse(File.ReadAllText(capPath, Encoding.UTF8));
JsonElement capRoot = capDoc.RootElement;
string capId = capRoot.GetProperty("id").GetString()!;

var argv = new List<string>();
foreach (JsonElement tok in capRoot.GetProperty("command").EnumerateArray())
{
    string s = tok.GetString()!;
    if (s == "{python}") argv.Add(pythonExe);
    else argv.Add(s.Replace("{capability_dir}", capDir));
}

string reqId = $"dotnet-{Guid.NewGuid():N}"[..16];
string requestJson = JsonSerializer.Serialize(new
{
    schema_version = "tdc.invoke.v1",
    request_id = reqId,
    capability_id = capId,
    inputs = new
    {
        x = new[] { new[] { 1.0, 2.0, 3.0 }, new[] { -1.0, 0.5, 2.0 } },
        weights = new[] { new[] { 0.5, -0.25 }, new[] { 1.0, 0.5 }, new[] { -0.5, 1.0 } },
        bias = new[] { 0.1, -0.2 },
    },
});

var psi = new ProcessStartInfo
{
    FileName = argv[0],
    WorkingDirectory = capDir,
    RedirectStandardInput = true,
    RedirectStandardOutput = true,
    RedirectStandardError = true,
    UseShellExecute = false,
    StandardOutputEncoding = Encoding.UTF8,
    StandardErrorEncoding = Encoding.UTF8,
};
for (int i = 1; i < argv.Count; i++) psi.ArgumentList.Add(argv[i]);

using Process proc = Process.Start(psi) ?? throw new InvalidOperationException("Failed to start provider");
proc.StandardInput.WriteLine(requestJson);
proc.StandardInput.Close();
string stdout = proc.StandardOutput.ReadToEnd();
string stderr = proc.StandardError.ReadToEnd();
proc.WaitForExit();

if (proc.ExitCode != 0)
{
    Console.Error.WriteLine($"Provider failed ({proc.ExitCode}): {stderr}");
    return 1;
}

string lastLine = stdout.Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries).Last();
using JsonDocument recDoc = JsonDocument.Parse(lastLine);
JsonElement rec = recDoc.RootElement;

if (rec.GetProperty("schema_version").GetString() != "tdc.receipt.v1")
    throw new InvalidDataException("Bad receipt schema_version");
if (rec.GetProperty("request_id").GetString() != reqId)
    throw new InvalidDataException("Mismatched request_id");
if (rec.GetProperty("status").GetString() != "OK")
    throw new InvalidDataException("Non-OK status");

// Verify probability row-sum border == 1.0 within 1e-6 and finite values
JsonElement probs = rec.GetProperty("outputs").GetProperty("probs");
int rows = 0;
foreach (JsonElement row in probs.EnumerateArray())
{
    double sum = 0.0;
    foreach (JsonElement v in row.EnumerateArray())
    {
        double d = v.GetDouble();
        if (!double.IsFinite(d) || d < 0.0 || d > 1.0)
            throw new InvalidDataException($"Probability border violated: {d}");
        sum += d;
    }
    if (Math.Abs(sum - 1.0) > 1e-6)
        throw new InvalidDataException($"Softmax row sum border violated: {sum}");
    rows++;
}

string sha = rec.GetProperty("output_sha256").GetString()!;
string backend = rec.GetProperty("runtime").GetProperty("backend").GetString()!;
Console.WriteLine($"[TDC DOTNET->PYTHON OK] cap={capId} backend={backend} rows={rows} sha256={sha[..16]}");
return 0;
