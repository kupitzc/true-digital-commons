using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using TdcDotnetProvider;

// Zero-dependency C# (.NET 8) TDC provider speaking tdc.invoke.v1 over stdio-ndjson
// with RFC 8785 JCS canonicalization and SHA-256 receipt digests.
Console.InputEncoding = new UTF8Encoding(false);
Console.OutputEncoding = new UTF8Encoding(false);

const string ExpectedCapId = "dotnet-tensor-l2norm-v1";
var reqIdRegex = new Regex(@"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$", RegexOptions.CultureInvariant);

// Conformance test mode: compute RFC 8785 JCS canonical strings + SHA-256 across vector file.
if (args.Length == 2 && args[0] == "--jcs-vectors")
{
    string vecRaw = File.ReadAllText(args[1], Encoding.UTF8);
    using JsonDocument vecDoc = JsonDocument.Parse(vecRaw);
    var results = new Dictionary<string, object>();
    foreach (JsonElement vec in vecDoc.RootElement.GetProperty("vectors").EnumerateArray())
    {
        string id = vec.GetProperty("id").GetString()!;
        string canonical = TdcJcs.Canonicalize(vec.GetProperty("input"));
        string sha256 = TdcJcs.Sha256Hex(canonical);
        results[id] = new { canonical, sha256 };
    }
    Console.WriteLine(JsonSerializer.Serialize(new
    {
        runtime = RuntimeInformation.FrameworkDescription,
        results,
    }));
    return 0;
}

static void EmitErrorReceipt(string reqId, string capId, string message)
{
    string emptySha = TdcJcs.Sha256Hex("{}");
    string raw = JsonSerializer.Serialize(new
    {
        schema_version = "tdc.receipt.v1",
        request_id = reqId,
        capability_id = capId,
        status = "ERROR",
        error = message,
        runtime = new
        {
            ecosystem = "dotnet",
            backend = "dotnet-8-bcl",
            version = Environment.Version.ToString(),
            canonicalization = "rfc8785-jcs",
        },
        outputs = new { },
        artifacts = Array.Empty<object>(),
        output_sha256 = emptySha,
    });
    Console.WriteLine(TdcJcs.CanonicalizeJson(raw));
}

string? line = Console.In.ReadLine();
if (string.IsNullOrWhiteSpace(line))
    return 1;

string reqId = "invalid";
string capId = ExpectedCapId;

try
{
    using JsonDocument reqDoc = JsonDocument.Parse(line);
    JsonElement root = reqDoc.RootElement;

    if (!root.TryGetProperty("schema_version", out JsonElement svEl) || svEl.GetString() != "tdc.invoke.v1")
    {
        EmitErrorReceipt(reqId, capId, "schema_version must be 'tdc.invoke.v1'");
        return 0;
    }

    if (!root.TryGetProperty("request_id", out JsonElement ridEl)
        || ridEl.ValueKind != JsonValueKind.String
        || !reqIdRegex.IsMatch(ridEl.GetString()!))
    {
        EmitErrorReceipt("invalid", capId, "Unsafe or invalid request_id");
        return 0;
    }
    reqId = ridEl.GetString()!;

    if (!root.TryGetProperty("capability_id", out JsonElement cidEl)
        || cidEl.ValueKind != JsonValueKind.String
        || cidEl.GetString() != ExpectedCapId)
    {
        EmitErrorReceipt(reqId, ExpectedCapId, $"Unexpected capability_id; expected '{ExpectedCapId}'");
        return 0;
    }
    capId = cidEl.GetString()!;

    if (!root.TryGetProperty("inputs", out JsonElement inputsEl)
        || inputsEl.ValueKind != JsonValueKind.Object
        || !inputsEl.TryGetProperty("x", out JsonElement xEl)
        || xEl.ValueKind != JsonValueKind.Array)
    {
        EmitErrorReceipt(reqId, capId, "Missing or invalid 2D tensor input 'x'");
        return 0;
    }

    var normalized = new List<double[]>();
    var rowNorms = new List<double>();
    foreach (JsonElement rowEl in xEl.EnumerateArray())
    {
        if (rowEl.ValueKind != JsonValueKind.Array || rowEl.GetArrayLength() != 3)
        {
            EmitErrorReceipt(reqId, capId, "Each row in input 'x' must be a 3-element numeric array");
            return 0;
        }
        double[] row = new double[3];
        int idx = 0;
        foreach (JsonElement valEl in rowEl.EnumerateArray())
        {
            if (valEl.ValueKind != JsonValueKind.Number)
            {
                EmitErrorReceipt(reqId, capId, "Tensor elements must be finite JSON numbers");
                return 0;
            }
            double d = valEl.GetDouble();
            if (!double.IsFinite(d))
            {
                EmitErrorReceipt(reqId, capId, "Non-finite tensor element in input 'x'");
                return 0;
            }
            row[idx++] = d;
        }

        // Overflow/underflow-safe Euclidean L2 norm.
        double maxAbs = Math.Max(Math.Abs(row[0]), Math.Max(Math.Abs(row[1]), Math.Abs(row[2])));
        if (maxAbs == 0.0)
        {
            rowNorms.Add(0.0);
            normalized.Add(new[] { 0.0, 0.0, 0.0 });
        }
        else
        {
            double s0 = row[0] / maxAbs;
            double s1 = row[1] / maxAbs;
            double s2 = row[2] / maxAbs;
            double scaledNorm = Math.Sqrt(s0 * s0 + s1 * s1 + s2 * s2);
            double norm = maxAbs * scaledNorm;
            if (!double.IsFinite(norm))
            {
                EmitErrorReceipt(reqId, capId, "Computed norm overflowed IEEE 754 binary64");
                return 0;
            }
            rowNorms.Add(norm);
            normalized.Add(new[] { s0 / scaledNorm, s1 / scaledNorm, s2 / scaledNorm });
        }
    }

    if (rowNorms.Count == 0)
    {
        EmitErrorReceipt(reqId, capId, "Input tensor 'x' must contain at least one row");
        return 0;
    }

    // Build canonical RFC 8785 JCS outputs and SHA-256 digest.
    var outputsSb = new StringBuilder();
    outputsSb.Append("{\"normalized\":[");
    for (int r = 0; r < normalized.Count; r++)
    {
        if (r > 0) outputsSb.Append(',');
        outputsSb.Append('[');
        outputsSb.Append(TdcJcs.FormatNumber(normalized[r][0]));
        outputsSb.Append(',');
        outputsSb.Append(TdcJcs.FormatNumber(normalized[r][1]));
        outputsSb.Append(',');
        outputsSb.Append(TdcJcs.FormatNumber(normalized[r][2]));
        outputsSb.Append(']');
    }
    outputsSb.Append("],\"row_norms\":[");
    for (int r = 0; r < rowNorms.Count; r++)
    {
        if (r > 0) outputsSb.Append(',');
        outputsSb.Append(TdcJcs.FormatNumber(rowNorms[r]));
    }
    outputsSb.Append("]}");

    string canonicalOutputs = outputsSb.ToString();
    string outputSha256 = TdcJcs.Sha256Hex(canonicalOutputs);

    // Emit canonical single-line tdc.receipt.v1 NDJSON with exact JCS outputs embedded verbatim.
    var receiptSb = new StringBuilder();
    receiptSb.Append("{\"artifacts\":[],\"capability_id\":");
    TdcJcs.WriteEscapedString(capId, receiptSb);
    receiptSb.Append(",\"output_sha256\":");
    TdcJcs.WriteEscapedString(outputSha256, receiptSb);
    receiptSb.Append(",\"outputs\":");
    receiptSb.Append(canonicalOutputs);
    receiptSb.Append(",\"request_id\":");
    TdcJcs.WriteEscapedString(reqId, receiptSb);
    receiptSb.Append(",\"runtime\":{\"backend\":\"dotnet-8-bcl\",\"canonicalization\":\"rfc8785-jcs\",\"ecosystem\":\"dotnet\",\"framework\":");
    TdcJcs.WriteEscapedString(RuntimeInformation.FrameworkDescription, receiptSb);
    receiptSb.Append(",\"version\":");
    TdcJcs.WriteEscapedString(Environment.Version.ToString(), receiptSb);
    receiptSb.Append("},\"schema_version\":\"tdc.receipt.v1\",\"status\":\"OK\"}");

    Console.WriteLine(receiptSb.ToString());
    Console.Out.Flush();
    return 0;
}
catch (Exception ex)
{
    EmitErrorReceipt(reqId, capId, ex.Message);
    return 0;
}
