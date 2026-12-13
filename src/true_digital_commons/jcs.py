"""Pure-stdlib RFC 8785 JSON Canonicalization Scheme (JCS) implementation.

Implements RFC 8785 Sections 3.2.1–3.2.4:
- Compact JSON with no insignificant whitespace.
- UTF-16 code-unit lexicographical sorting of object keys (NOT UTF-32 code-point order).
- Exact ECMAScript (ES6 / ECMA-262 Number::toString) IEEE 754 binary64 number formatting
  (-0.0 -> "0", 1.0 -> "1", 1e-5 -> "0.00001", 1e-6 -> "0.000001", 1e-7 -> "1e-7",
  1e20 -> "100000000000000000000", 1e21 -> "1e+21").
- Exact RFC 8785 Section 3.2.2.2 string escaping (lowercase \\u00xx for control chars,
  unescaped '/' and non-ASCII UTF-8 scalar values, no Unicode normalization, lone surrogates rejected).
"""
from __future__ import annotations

import hashlib
import math
from typing import Any

_CHAR_ESCAPES: dict[str, str] = {
    "\b": "\\b",
    "\t": "\\t",
    "\n": "\\n",
    "\f": "\\f",
    "\r": "\\r",
    '"': '\\"',
    "\\": "\\\\",
}


def _jcs_string(value: str) -> str:
    out: list[str] = ['"']
    for ch in value:
        code = ord(ch)
        if 0xD800 <= code <= 0xDFFF:
            raise ValueError(f"RFC 8785 JCS forbids lone UTF-16 surrogate U+{code:04X}")
        esc = _CHAR_ESCAPES.get(ch)
        if esc is not None:
            out.append(esc)
        elif code < 0x20:
            out.append(f"\\u{code:04x}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _utf16_sort_key(key: str) -> bytes:
    for ch in key:
        code = ord(ch)
        if 0xD800 <= code <= 0xDFFF:
            raise ValueError(f"RFC 8785 JCS forbids lone UTF-16 surrogate U+{code:04X} in object key")
    return key.encode("utf-16-be")


def _jcs_number(value: float) -> str:
    """Format an IEEE 754 binary64 JSON number per RFC 8785 §3.2.2.3 / ECMA-262 Number::toString."""
    try:
        num = float(value)
    except OverflowError as exc:
        raise ValueError(f"Number overflows IEEE 754 binary64: {value!r}") from exc

    if not math.isfinite(num):
        raise ValueError(f"RFC 8785 JCS forbids non-finite numbers: {value!r}")

    if isinstance(value, int) and not isinstance(value, bool) and int(num) != value:
        raise ValueError(f"Integer loses precision in IEEE 754 binary64 (RFC 8785): {value!r}")

    if num == 0.0:
        return "0"

    sign = "-" if num < 0.0 else ""
    num = abs(num)

    # Python 3 repr(float) uses David Gay's shortest round-trip dtoa with round-to-even ties,
    # yielding the exact shortest decimal significand (s, k, n) specified by ECMA-262.
    rep = repr(num)
    if "e" in rep:
        mantissa, exp_str = rep.split("e", 1)
        exp = int(exp_str)
    else:
        mantissa = rep
        exp = 0

    if "." in mantissa:
        int_part, frac_part = mantissa.split(".", 1)
        raw_digits = int_part + frac_part
        n = len(int_part) + exp
    else:
        raw_digits = mantissa
        n = len(mantissa) + exp

    stripped_leading = raw_digits.lstrip("0")
    n -= len(raw_digits) - len(stripped_leading)
    digits = stripped_leading.rstrip("0")
    k = len(digits)

    # ECMA-262 §6.1.6.1.20 Number::toString steps 6–10
    if k <= n <= 21:
        return f"{sign}{digits}{'0' * (n - k)}"
    if 0 < n <= 21:
        return f"{sign}{digits[:n]}.{digits[n:]}"
    if -6 < n <= 0:
        return f"{sign}0.{'0' * (-n)}{digits}"

    sci_exp = n - 1
    exp_sign = "+" if sci_exp >= 0 else "-"
    if k == 1:
        return f"{sign}{digits}e{exp_sign}{abs(sci_exp)}"
    return f"{sign}{digits[0]}.{digits[1:]}e{exp_sign}{abs(sci_exp)}"


def _jcs_value(obj: Any) -> str:
    if obj is None:
        return "null"
    if isinstance(obj, bool):
        return "true" if obj else "false"
    if isinstance(obj, (int, float)):
        return _jcs_number(obj)
    if isinstance(obj, str):
        return _jcs_string(obj)
    if isinstance(obj, (list, tuple)):
        return "[" + ",".join(_jcs_value(item) for item in obj) + "]"
    if isinstance(obj, dict):
        items: list[tuple[bytes, str, Any]] = []
        for k, v in obj.items():
            if not isinstance(k, str):
                raise TypeError(f"RFC 8785 JCS object keys must be strings, got {type(k).__name__}")
            items.append((_utf16_sort_key(k), k, v))
        items.sort(key=lambda item: item[0])
        body = ",".join(f"{_jcs_string(k)}:{_jcs_value(v)}" for _, k, v in items)
        return "{" + body + "}"
    raise TypeError(f"Unsupported type for RFC 8785 JCS serialization: {type(obj).__name__}")


def jcs_dumps(obj: Any) -> str:
    """Serialize a JSON-compatible Python value to its RFC 8785 JCS canonical string."""
    return _jcs_value(obj)


def jcs_bytes(obj: Any) -> bytes:
    """Serialize a JSON-compatible Python value to its RFC 8785 JCS canonical UTF-8 bytes."""
    return jcs_dumps(obj).encode("utf-8")


def jcs_sha256(obj: Any) -> str:
    """Return the lowercase hex SHA-256 digest of the RFC 8785 JCS canonical UTF-8 bytes."""
    return hashlib.sha256(jcs_bytes(obj)).hexdigest()
