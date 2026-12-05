"""Elementary data types: defaults and value coercion."""
import math

INT_TYPES = {
    "SINT": (8, True), "INT": (16, True), "DINT": (32, True), "LINT": (64, True),
    "USINT": (8, False), "UINT": (16, False), "UDINT": (32, False), "ULINT": (64, False),
    "BYTE": (8, False), "WORD": (16, False), "DWORD": (32, False), "LWORD": (64, False),
}
REAL_TYPES = {"REAL", "LREAL"}
TIME_TYPES = {"TIME", "LTIME"}
STRING_TYPES = {"STRING", "WSTRING"}
ELEMENTARY = set(INT_TYPES) | REAL_TYPES | TIME_TYPES | STRING_TYPES | {"BOOL"}


def default(tname):
    if tname == "BOOL":
        return False
    if tname in INT_TYPES or tname in TIME_TYPES:
        return 0
    if tname in REAL_TYPES:
        return 0.0
    if tname in STRING_TYPES:
        return ""
    raise KeyError(tname)


def wrap_int(v, bits, signed):
    v = int(v) & ((1 << bits) - 1)
    if signed and v >= 1 << (bits - 1):
        v -= 1 << bits
    return v


def coerce(tname, v):
    """Convert a Python value to the representation of elementary type tname."""
    if tname == "BOOL":
        return bool(v)
    if tname in INT_TYPES:
        if isinstance(v, float):
            v = int(math.copysign(math.floor(abs(v) + 0.5), v))  # round half away
        bits, signed = INT_TYPES[tname]
        return wrap_int(v, bits, signed)
    if tname in REAL_TYPES:
        return float(v)
    if tname in TIME_TYPES:
        return v if isinstance(v, float) and v != int(v) else int(v)
    if tname in STRING_TYPES:
        return str(v)
    return v


def fmt(v, tname=None):
    """Format a value the way an ST programmer expects to see it."""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if tname in TIME_TYPES:
        return format_time(v)
    if isinstance(v, float):
        return f"{v:.6g}"
    if isinstance(v, str):
        return f"'{v}'"
    return str(v)


def format_time(ms):
    if ms == 0:
        return "T#0ms"
    sign = "-" if ms < 0 else ""
    ms = abs(ms)
    parts = []
    for unit, size in (("d", 86400000), ("h", 3600000), ("m", 60000), ("s", 1000)):
        if ms >= size:
            q = int(ms // size)
            parts.append(f"{q}{unit}")
            ms -= q * size
    if ms:
        parts.append(f"{ms:g}ms")
    return f"T#{sign}{''.join(parts)}"
