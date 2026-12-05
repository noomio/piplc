"""IEC 61131-3 standard functions and function blocks."""
import math

from .types import ELEMENTARY, INT_TYPES, coerce


class Obj:
    """A structured value: FB instance, struct, or program instance."""
    type_name = "STRUCT"

    def __init__(self):
        self.vars = {}
        self.types = {}     # var name -> type descriptor

    def __repr__(self):
        return f"<{self.type_name}>"


# ---------------------------------------------------------------- std FBs --
class StdFB(Obj):
    INPUTS = {}
    OUTPUTS = {}
    LOCALS = {}

    def __init__(self):
        super().__init__()
        for group in (self.INPUTS, self.OUTPUTS, self.LOCALS):
            for name, t in group.items():
                self.types[name] = ("E", t)
                self.vars[name] = coerce(t, 0)
        self.type_name = type(self).__name__
        self.input_order = list(self.INPUTS)

    def execute(self, rt):
        raise NotImplementedError


class TON(StdFB):
    INPUTS = {"IN": "BOOL", "PT": "TIME"}
    OUTPUTS = {"Q": "BOOL", "ET": "TIME"}

    def __init__(self):
        super().__init__()
        self.start = None

    def execute(self, rt):
        v = self.vars
        if not v["IN"]:
            self.start = None
            v["Q"], v["ET"] = False, 0
            return
        if self.start is None:
            self.start = rt.now
        et = rt.now - self.start
        v["ET"] = min(et, v["PT"])
        v["Q"] = et >= v["PT"]


class TOF(StdFB):
    INPUTS = {"IN": "BOOL", "PT": "TIME"}
    OUTPUTS = {"Q": "BOOL", "ET": "TIME"}

    def __init__(self):
        super().__init__()
        self.start = None

    def execute(self, rt):
        v = self.vars
        if v["IN"]:
            self.start = None
            v["Q"], v["ET"] = True, 0
            return
        if not v["Q"]:
            return
        if self.start is None:
            self.start = rt.now
        et = rt.now - self.start
        v["ET"] = min(et, v["PT"])
        if et >= v["PT"]:
            v["Q"] = False


class TP(StdFB):
    INPUTS = {"IN": "BOOL", "PT": "TIME"}
    OUTPUTS = {"Q": "BOOL", "ET": "TIME"}

    def __init__(self):
        super().__init__()
        self.start = None
        self.prev_in = False

    def execute(self, rt):
        v = self.vars
        if v["IN"] and not self.prev_in and self.start is None:
            self.start = rt.now
        self.prev_in = v["IN"]
        if self.start is not None:
            et = rt.now - self.start
            if et < v["PT"]:
                v["Q"], v["ET"] = True, et
            else:
                v["Q"], v["ET"] = False, v["PT"]
                if not v["IN"]:
                    self.start = None
        elif not v["IN"]:
            v["ET"] = 0


class R_TRIG(StdFB):
    INPUTS = {"CLK": "BOOL"}
    OUTPUTS = {"Q": "BOOL"}
    LOCALS = {"M": "BOOL"}

    def execute(self, rt):
        v = self.vars
        v["Q"] = v["CLK"] and not v["M"]
        v["M"] = v["CLK"]


class F_TRIG(StdFB):
    INPUTS = {"CLK": "BOOL"}
    OUTPUTS = {"Q": "BOOL"}
    LOCALS = {"M": "BOOL"}

    def execute(self, rt):
        v = self.vars
        v["Q"] = not v["CLK"] and v["M"]
        v["M"] = v["CLK"]


class CTU(StdFB):
    INPUTS = {"CU": "BOOL", "R": "BOOL", "PV": "INT"}
    OUTPUTS = {"Q": "BOOL", "CV": "INT"}
    LOCALS = {"M": "BOOL"}

    def execute(self, rt):
        v = self.vars
        edge = v["CU"] and not v["M"]
        v["M"] = v["CU"]
        if v["R"]:
            v["CV"] = 0
        elif edge and v["CV"] < 32767:
            v["CV"] += 1
        v["Q"] = v["CV"] >= v["PV"]


class CTD(StdFB):
    INPUTS = {"CD": "BOOL", "LD": "BOOL", "PV": "INT"}
    OUTPUTS = {"Q": "BOOL", "CV": "INT"}
    LOCALS = {"M": "BOOL"}

    def execute(self, rt):
        v = self.vars
        edge = v["CD"] and not v["M"]
        v["M"] = v["CD"]
        if v["LD"]:
            v["CV"] = v["PV"]
        elif edge and v["CV"] > -32768:
            v["CV"] -= 1
        v["Q"] = v["CV"] <= 0


class CTUD(StdFB):
    INPUTS = {"CU": "BOOL", "CD": "BOOL", "R": "BOOL", "LD": "BOOL", "PV": "INT"}
    OUTPUTS = {"QU": "BOOL", "QD": "BOOL", "CV": "INT"}
    LOCALS = {"MU": "BOOL", "MD": "BOOL"}

    def execute(self, rt):
        v = self.vars
        up, down = v["CU"] and not v["MU"], v["CD"] and not v["MD"]
        v["MU"], v["MD"] = v["CU"], v["CD"]
        if v["R"]:
            v["CV"] = 0
        elif v["LD"]:
            v["CV"] = v["PV"]
        elif up and not down and v["CV"] < 32767:
            v["CV"] += 1
        elif down and not up and v["CV"] > -32768:
            v["CV"] -= 1
        v["QU"] = v["CV"] >= v["PV"]
        v["QD"] = v["CV"] <= 0


class SR(StdFB):
    INPUTS = {"S1": "BOOL", "R": "BOOL"}
    OUTPUTS = {"Q1": "BOOL"}

    def execute(self, rt):
        v = self.vars
        v["Q1"] = v["S1"] or (not v["R"] and v["Q1"])


class RS(StdFB):
    INPUTS = {"S": "BOOL", "R1": "BOOL"}
    OUTPUTS = {"Q1": "BOOL"}

    def execute(self, rt):
        v = self.vars
        v["Q1"] = not v["R1"] and (v["S"] or v["Q1"])


STD_FBS = {c.__name__: c for c in (TON, TOF, TP, R_TRIG, F_TRIG, CTU, CTD, CTUD, SR, RS)}


# ---------------------------------------------------------- std functions --
def _limit(mn, x, mx):
    return max(mn, min(x, mx))


def _mux(k, *xs):
    return xs[int(k)]


def _mid(s, length, pos):
    return s[int(pos) - 1:int(pos) - 1 + int(length)]


STD_FUNCS = {
    "ABS": abs, "SQRT": math.sqrt, "LN": math.log, "LOG": math.log10,
    "EXP": math.exp, "SIN": math.sin, "COS": math.cos, "TAN": math.tan,
    "ASIN": math.asin, "ACOS": math.acos, "ATAN": math.atan,
    "EXPT": lambda a, b: a ** b,
    "MIN": min, "MAX": max, "LIMIT": _limit,
    "SEL": lambda g, a, b: b if g else a,
    "MUX": _mux, "MOVE": lambda x: x,
    "TRUNC": lambda x: math.trunc(x),
    "SHL": lambda x, n: x << int(n), "SHR": lambda x, n: x >> int(n),
    "LEN": len, "CONCAT": lambda *s: "".join(s),
    "LEFT": lambda s, n: s[:int(n)], "RIGHT": lambda s, n: s[len(s) - int(n):],
    "MID": _mid,
    "FIND": lambda s1, s2: s1.find(s2) + 1,
}


def lookup_func(name):
    """Return (callable, result_type or None) for a standard function name."""
    if name in STD_FUNCS:
        return STD_FUNCS[name], None
    # conversions: X_TO_Y and TO_Y
    target = None
    if "_TO_" in name:
        target = name.split("_TO_", 1)[1]
    elif name.startswith("TO_"):
        target = name[3:]
    if target in ELEMENTARY:
        def conv(x, _t=target):
            if _t == "STRING":
                return ("TRUE" if x else "FALSE") if isinstance(x, bool) else str(x)
            if isinstance(x, str) and _t in INT_TYPES:
                return coerce(_t, int(x))
            if isinstance(x, str) and _t in ("REAL", "LREAL"):
                return float(x)
            return coerce(_t, x)
        return conv, target
    return None, None
