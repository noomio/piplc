"""Tokenizer for IEC 61131-3 Structured Text."""
import re
from dataclasses import dataclass


class STError(Exception):
    def __init__(self, msg, line=None, col=None):
        loc = (f"line {line}:{col}: " if col is not None else f"line {line}: ") if line is not None else ""
        super().__init__(loc + msg)
        self.line, self.col = line, col


@dataclass
class Tok:
    kind: str   # KW, ID, INT, REAL, TIME, STR, OP, DIRECT, EOF
    value: object
    line: int
    col: int

    def __repr__(self):
        return f"{self.kind}({self.value!r})@{self.line}:{self.col}"


KEYWORDS = {
    "PROGRAM", "END_PROGRAM", "FUNCTION_BLOCK", "END_FUNCTION_BLOCK",
    "FUNCTION", "END_FUNCTION", "VAR", "VAR_INPUT", "VAR_OUTPUT",
    "VAR_IN_OUT", "VAR_TEMP", "VAR_GLOBAL", "VAR_EXTERNAL", "END_VAR",
    "CONSTANT", "RETAIN", "NON_RETAIN", "AT",
    "IF", "THEN", "ELSIF", "ELSE", "END_IF", "CASE", "OF", "END_CASE",
    "FOR", "TO", "BY", "DO", "END_FOR", "WHILE", "END_WHILE",
    "REPEAT", "UNTIL", "END_REPEAT", "EXIT", "CONTINUE", "RETURN",
    "AND", "OR", "XOR", "NOT", "MOD", "TRUE", "FALSE", "ARRAY",
    "TYPE", "END_TYPE", "STRUCT", "END_STRUCT",
}

OPS = [":=", "=>", "<>", "<=", ">=", "**", "..", "(", ")", "[", "]", ",",
       ";", ":", ".", "+", "-", "*", "/", "=", "<", ">", "&", "#"]

_TIME_UNITS = {"d": 86400000, "h": 3600000, "m": 60000, "s": 1000,
               "ms": 1, "us": 0.001, "ns": 0.000001}
_TIME_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|us|ns|d|h|m|s)", re.I)


def parse_time_literal(body, line=None, col=None):
    """'1s500ms' / '-2.5s' -> milliseconds (int if whole, else float)."""
    s = body.replace("_", "").strip()
    neg = s.startswith("-")
    if neg:
        s = s[1:]
    pos, total = 0, 0.0
    while pos < len(s):
        m = _TIME_PART.match(s, pos)
        if not m:
            raise STError(f"bad TIME literal '{body}'", line, col)
        total += float(m.group(1)) * _TIME_UNITS[m.group(2).lower()]
        pos = m.end()
    if pos == 0:
        raise STError(f"bad TIME literal '{body}'", line, col)
    total = -total if neg else total
    return int(total) if total == int(total) else total


SPELLING = {}   # upper-case identifier -> spelling as first written


def spell(name):
    """Original spelling of a dotted/indexed name for display."""
    return re.sub(r"[A-Z_][A-Z0-9_]*", lambda m: SPELLING.get(m.group(0), m.group(0)), name)


def tokenize(src):
    toks = []
    i, line, col0 = 0, 1, 0
    n = len(src)

    def col():
        return i - col0 + 1

    while i < n:
        c = src[i]
        if c == "\n":
            line += 1
            i += 1
            col0 = i
            continue
        if c in " \t\r":
            i += 1
            continue
        if src.startswith("(*", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if src.startswith("(*", j):
                    depth, j = depth + 1, j + 2
                elif src.startswith("*)", j):
                    depth, j = depth - 1, j + 2
                else:
                    if src[j] == "\n":
                        line += 1
                        col0 = j + 1
                    j += 1
            if depth:
                raise STError("unterminated comment", line, col())
            i = j
            continue
        if src.startswith("//", i):
            while i < n and src[i] != "\n":
                i += 1
            continue
        start_col = col()
        # strings
        if c in "'\"":
            j, buf = i + 1, []
            while j < n and src[j] != c:
                if src[j] == "$" and j + 1 < n:
                    e = src[j + 1]
                    buf.append({"n": "\n", "N": "\n", "t": "\t", "T": "\t",
                                "r": "\r", "R": "\r", "$": "$",
                                "'": "'", '"': '"'}.get(e, e))
                    j += 2
                else:
                    buf.append(src[j])
                    j += 1
            if j >= n:
                raise STError("unterminated string", line, start_col)
            toks.append(Tok("STR", "".join(buf), line, start_col))
            i = j + 1
            continue
        # direct addresses  %IX0.0 / %QW3 / %MD10
        if c == "%":
            m = re.compile(r"%[IQM][XBWDL]?[\d.]+", re.I).match(src, i)
            if not m:
                raise STError("bad direct address", line, start_col)
            toks.append(Tok("DIRECT", m.group(0).upper(), line, start_col))
            i = m.end()
            continue
        # identifiers / keywords / typed literals
        if c.isalpha() or c == "_":
            m = re.compile(r"[A-Za-z_][A-Za-z0-9_]*").match(src, i)
            word = m.group(0)
            up = word.upper()
            j = m.end()
            if j < n and src[j] == "#":
                if up in ("T", "TIME", "LTIME"):
                    tm = re.compile(r"-?[0-9a-zA-Z_.]+").match(src, j + 1)
                    if not tm:
                        raise STError("bad TIME literal", line, start_col)
                    toks.append(Tok("TIME", parse_time_literal(tm.group(0), line, start_col),
                                    line, start_col))
                    i = tm.end()
                    continue
                # typed literal like INT#5, BOOL#TRUE, 16#FF handled below:
                # just drop the type prefix and lex the rest normally
                i = j + 1
                continue
            if up not in KEYWORDS:
                SPELLING.setdefault(up, word)
            toks.append(Tok("KW" if up in KEYWORDS else "ID", up, line, start_col))
            i = j
            continue
        # numbers (incl. based 16#FF, 2#1010, 8#17)
        if c.isdigit():
            m = re.compile(r"(\d+)#([0-9A-Fa-f_]+)").match(src, i)
            if m:
                toks.append(Tok("INT", int(m.group(2).replace("_", ""), int(m.group(1))),
                                line, start_col))
                i = m.end()
                continue
            m = re.compile(r"\d[\d_]*(\.\d[\d_]*)?([eE][+-]?\d+)?").match(src, i)
            txt = m.group(0).replace("_", "")
            # avoid eating range '..'
            if m.group(1) is None and m.group(2) is None:
                toks.append(Tok("INT", int(txt), line, start_col))
            else:
                toks.append(Tok("REAL", float(txt), line, start_col))
            i = m.end()
            continue
        for op in OPS:
            if src.startswith(op, i):
                toks.append(Tok("OP", op, line, start_col))
                i += len(op)
                break
        else:
            raise STError(f"unexpected character {c!r}", line, start_col)
    toks.append(Tok("EOF", None, line, col()))
    return toks
