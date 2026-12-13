using System.Globalization;
using System.Numerics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace TdcDotnetProvider;

/// <summary>
/// Zero-dependency RFC 8785 (JSON Canonicalization Scheme / JCS) serializer for .NET 8.
/// Matches ECMAScript Number::toString formatting, UTF-16 code-unit key sorting, and
/// RFC 8785 Section 3.2.2.2 string escaping.
/// </summary>
public static class TdcJcs
{
    public static string Canonicalize(JsonElement el)
    {
        var sb = new StringBuilder();
        WriteValue(el, sb);
        return sb.ToString();
    }

    public static string CanonicalizeJson(string json)
    {
        using JsonDocument doc = JsonDocument.Parse(json);
        return Canonicalize(doc.RootElement);
    }

    public static string Sha256Hex(string canonicalJson)
    {
        byte[] utf8 = Encoding.UTF8.GetBytes(canonicalJson);
        return Convert.ToHexString(SHA256.HashData(utf8)).ToLowerInvariant();
    }

    public static string FormatJsonNumber(JsonElement el)
    {
        double value = el.GetDouble();
        if (!double.IsFinite(value))
            throw new ArgumentException($"RFC 8785 JCS forbids non-finite or overflowing numbers: {el.GetRawText()}");

        string raw = el.GetRawText();
        if (raw.IndexOfAny(new[] { '.', 'e', 'E' }) < 0)
        {
            BigInteger exactInt = BigInteger.Parse(raw, CultureInfo.InvariantCulture);
            BigInteger roundTrip = new BigInteger(value);
            if (roundTrip != exactInt)
                throw new ArgumentException($"Integer loses precision in IEEE 754 binary64 (RFC 8785): {raw}");
        }

        return FormatNumber(value);
    }

    public static string FormatNumber(double value)
    {
        if (!double.IsFinite(value))
            throw new ArgumentException($"RFC 8785 JCS forbids non-finite numbers: {value}");

        if (value == 0.0)
            return "0";

        string sign = value < 0.0 ? "-" : "";
        double abs = Math.Abs(value);

        // .NET Core 3.0+ / .NET 8 "G" produces the exact IEEE 754 shortest round-trip decimal string.
        string rep = abs.ToString("G", CultureInfo.InvariantCulture);
        int eIdx = rep.IndexOfAny(new[] { 'E', 'e' });
        string mantissa = eIdx >= 0 ? rep[..eIdx] : rep;
        int exp = eIdx >= 0 ? int.Parse(rep[(eIdx + 1)..], CultureInfo.InvariantCulture) : 0;

        int dotIdx = mantissa.IndexOf('.');
        string rawDigits = dotIdx >= 0
            ? string.Concat(mantissa.AsSpan(0, dotIdx), mantissa.AsSpan(dotIdx + 1))
            : mantissa;
        int n = (dotIdx >= 0 ? dotIdx : mantissa.Length) + exp;

        int leadZeros = 0;
        while (leadZeros < rawDigits.Length && rawDigits[leadZeros] == '0')
            leadZeros++;
        n -= leadZeros;

        string digits = rawDigits[leadZeros..].TrimEnd('0');
        int k = digits.Length;

        // ECMA-262 Section 6.1.6.1.20 Number::toString steps 6-10
        if (k <= n && n <= 21)
            return sign + digits + new string('0', n - k);

        if (0 < n && n <= 21)
            return sign + digits[..n] + "." + digits[n..];

        if (-6 < n && n <= 0)
            return sign + "0." + new string('0', -n) + digits;

        int sciExp = n - 1;
        string expSign = sciExp >= 0 ? "+" : "-";
        string expDigits = Math.Abs(sciExp).ToString(CultureInfo.InvariantCulture);
        if (k == 1)
            return $"{sign}{digits}e{expSign}{expDigits}";
        return $"{sign}{digits[0]}.{digits[1..]}e{expSign}{expDigits}";
    }

    public static void WriteEscapedString(string s, StringBuilder sb)
    {
        sb.Append('"');
        for (int i = 0; i < s.Length; i++)
        {
            char c = s[i];
            if (char.IsHighSurrogate(c))
            {
                if (i + 1 >= s.Length || !char.IsLowSurrogate(s[i + 1]))
                    throw new ArgumentException($"RFC 8785 JCS forbids lone high surrogate U+{(int)c:X4}");
                sb.Append(c);
                sb.Append(s[++i]);
                continue;
            }
            if (char.IsLowSurrogate(c))
                throw new ArgumentException($"RFC 8785 JCS forbids lone low surrogate U+{(int)c:X4}");

            switch (c)
            {
                case '\b': sb.Append("\\b"); break;
                case '\t': sb.Append("\\t"); break;
                case '\n': sb.Append("\\n"); break;
                case '\f': sb.Append("\\f"); break;
                case '\r': sb.Append("\\r"); break;
                case '"': sb.Append("\\\""); break;
                case '\\': sb.Append("\\\\"); break;
                default:
                    if (c < 0x20)
                        sb.Append($"\\u{(int)c:x4}");
                    else
                        sb.Append(c);
                    break;
            }
        }
        sb.Append('"');
    }

    private static void WriteValue(JsonElement el, StringBuilder sb)
    {
        switch (el.ValueKind)
        {
            case JsonValueKind.Null:
                sb.Append("null");
                break;
            case JsonValueKind.True:
                sb.Append("true");
                break;
            case JsonValueKind.False:
                sb.Append("false");
                break;
            case JsonValueKind.Number:
                sb.Append(FormatJsonNumber(el));
                break;
            case JsonValueKind.String:
                WriteEscapedString(el.GetString()!, sb);
                break;
            case JsonValueKind.Array:
                sb.Append('[');
                bool firstItem = true;
                foreach (JsonElement item in el.EnumerateArray())
                {
                    if (!firstItem) sb.Append(',');
                    firstItem = false;
                    WriteValue(item, sb);
                }
                sb.Append(']');
                break;
            case JsonValueKind.Object:
                var props = new List<JsonProperty>();
                foreach (JsonProperty p in el.EnumerateObject())
                    props.Add(p);
                // StringComparer.Ordinal compares UTF-16 code units (exact RFC 8785 Section 3.2.3 order).
                props.Sort((a, b) => StringComparer.Ordinal.Compare(a.Name, b.Name));
                for (int i = 1; i < props.Count; i++)
                {
                    if (StringComparer.Ordinal.Equals(props[i - 1].Name, props[i].Name))
                        throw new ArgumentException($"RFC 8785 JCS forbids duplicate object property name: '{props[i].Name}'");
                }
                sb.Append('{');
                for (int i = 0; i < props.Count; i++)
                {
                    if (i > 0) sb.Append(',');
                    WriteEscapedString(props[i].Name, sb);
                    sb.Append(':');
                    WriteValue(props[i].Value, sb);
                }
                sb.Append('}');
                break;
            default:
                throw new ArgumentException($"Unsupported JSON value kind: {el.ValueKind}");
        }
    }
}
