"""Recursive-descent parser for IEC 61131-3 Structured Text."""
from . import ast as A
from .lexer import STError, tokenize


class Parser:
    def __init__(self, src):
        self.toks = tokenize(src)
        self.i = 0

    # -- helpers -------------------------------------------------------------
    @property
    def tok(self):
        return self.toks[self.i]

    def peek(self, k=1):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def at(self, kind, value=None):
        t = self.tok
        return t.kind == kind and (value is None or t.value == value)

    def at_kw(self, *words):
        return self.tok.kind == "KW" and self.tok.value in words

    def at_op(self, *ops):
        return self.tok.kind == "OP" and self.tok.value in ops

    def advance(self):
        t = self.tok
        self.i += 1
        return t

    def expect(self, kind, value=None):
        if not self.at(kind, value):
            want = value or kind
            raise STError(f"expected {want}, got {self.tok.value or self.tok.kind}",
                          self.tok.line, self.tok.col)
        return self.advance()

    def kw(self, word):
        return self.expect("KW", word)

    def op(self, o):
        return self.expect("OP", o)

    def accept_op(self, o):
        if self.at_op(o):
            self.advance()
            return True
        return False

    def ident(self):
        return self.expect("ID").value

    # -- top level -------------------------------------------------------------
    def parse_unit(self):
        pous, types, globals_ = {}, {}, []
        while not self.at("EOF"):
            if self.at_kw("PROGRAM", "FUNCTION_BLOCK", "FUNCTION"):
                p = self.parse_pou()
                if p.name in pous:
                    raise STError(f"duplicate POU {p.name}", p.line)
                pous[p.name] = p
            elif self.at_kw("TYPE"):
                self.advance()
                while not self.at_kw("END_TYPE"):
                    line = self.tok.line
                    name = self.ident()
                    self.op(":")
                    if name in types:
                        raise STError(f"duplicate TYPE {name}", line)
                    t = self.parse_type()
                    if self.accept_op(":="):
                        self.parse_expr()   # default init for alias: ignored
                    if isinstance(t, A.StructType):
                        self.accept_op(";")     # END_STRUCT; or END_STRUCT
                    else:
                        self.op(";")
                    types[name] = A.TypeDecl(name, t, line=line)
                self.kw("END_TYPE")
            elif self.at_kw("VAR_GLOBAL"):
                globals_.extend(self.parse_var_block())
            else:
                raise STError(f"unexpected {self.tok.value}", self.tok.line, self.tok.col)
        return A.Unit(pous, types, globals_)

    def parse_pou(self):
        line = self.tok.line
        kind = self.advance().value
        name = self.ident()
        ret = None
        if kind == "FUNCTION":
            self.op(":")
            ret = self.parse_type()
        vars_ = []
        while self.at_kw("VAR", "VAR_INPUT", "VAR_OUTPUT", "VAR_IN_OUT",
                         "VAR_TEMP", "VAR_EXTERNAL", "VAR_GLOBAL"):
            vars_.extend(self.parse_var_block())
        end = "END_" + kind
        body = self.parse_stmts(end)
        self.kw(end)
        return A.POU(kind, name, vars_, body, ret, line=line)

    def parse_var_block(self):
        section = self.advance().value
        constant = retain = False
        while self.at_kw("CONSTANT", "RETAIN", "NON_RETAIN"):
            w = self.advance().value
            constant |= w == "CONSTANT"
            retain |= w == "RETAIN"
        decls = []
        while not self.at_kw("END_VAR"):
            line = self.tok.line
            names = [self.ident()]
            while self.accept_op(","):
                names.append(self.ident())
            addr = None
            if self.at_kw("AT"):
                self.advance()
                addr = self.expect("DIRECT").value
            self.op(":")
            t = self.parse_type()
            init = None
            if self.accept_op(":="):
                init = self.parse_initializer()
            self.op(";")
            for nm in names:
                decls.append(A.VarDecl(nm, t, init, section, constant, retain, addr, line=line))
        self.kw("END_VAR")
        return decls

    def parse_type(self):
        line = self.tok.line
        if self.at_kw("ARRAY"):
            self.advance()
            self.op("[")
            ranges = []
            while True:
                if self.accept_op("*"):     # ARRAY[*]: variable length (VAR_IN_OUT)
                    ranges.append(None)
                else:
                    lo = self.parse_expr()
                    self.op("..")
                    hi = self.parse_expr()
                    ranges.append((lo, hi))
                if not self.accept_op(","):
                    break
            self.op("]")
            self.kw("OF")
            return A.ArrayType(ranges, self.parse_type(), line=line)
        if self.at_kw("STRUCT"):
            self.advance()
            members = []
            while not self.at_kw("END_STRUCT"):
                mline = self.tok.line
                nm = self.ident()
                self.op(":")
                t = self.parse_type()
                init = self.parse_initializer() if self.accept_op(":=") else None
                self.op(";")
                members.append(A.VarDecl(nm, t, init, line=mline))
            self.kw("END_STRUCT")
            return A.StructType(members, line=line)
        name = self.ident()
        if name == "STRING" and self.accept_op("["):  # STRING[80]
            self.parse_expr()
            self.op("]")
        return A.TypeRef(name, line=line)

    def parse_initializer(self):
        line = self.tok.line
        if self.at_op("["):
            self.advance()
            items = []
            while not self.at_op("]"):
                e = self.parse_expr()
                if self.at_op("("):       # repeat count: 3(0)
                    self.advance()
                    v = self.parse_expr()
                    self.op(")")
                    items.extend([v] * int(e.value))
                else:
                    items.append(e)
                if not self.accept_op(","):
                    break
            self.op("]")
            return A.ArrayInit(items, line=line)
        # structure / FB init  (PT := T#1s, IN := FALSE)
        if self.at_op("(") and self.peek().kind == "ID" and self.peek(2).kind == "OP" \
                and self.peek(2).value == ":=":
            self.advance()
            items = []
            while not self.at_op(")"):
                nm = self.ident()
                self.op(":=")
                items.append((nm, self.parse_initializer()))
                if not self.accept_op(","):
                    break
            self.op(")")
            return A.StructInit(items, line=line)
        return self.parse_expr()

    # -- statements ------------------------------------------------------------
    def parse_stmts(self, *terminators):
        stmts = []
        while not (self.at_kw(*terminators) or self.at("EOF")):
            if self.accept_op(";"):
                continue
            stmts.append(self.parse_stmt())
        return stmts

    def parse_stmt(self):
        line = self.tok.line
        t = self.tok
        if t.kind == "KW":
            w = t.value
            if w == "IF":
                return self.parse_if()
            if w == "CASE":
                return self.parse_case()
            if w == "FOR":
                self.advance()
                var = self.ident()
                self.op(":=")
                start = self.parse_expr()
                self.kw("TO")
                stop = self.parse_expr()
                step = None
                if self.at_kw("BY"):
                    self.advance()
                    step = self.parse_expr()
                self.kw("DO")
                body = self.parse_stmts("END_FOR")
                self.kw("END_FOR")
                self.accept_op(";")
                return A.For(var, start, stop, step, body, line=line)
            if w == "WHILE":
                self.advance()
                cond = self.parse_expr()
                self.kw("DO")
                body = self.parse_stmts("END_WHILE")
                self.kw("END_WHILE")
                self.accept_op(";")
                return A.While(cond, body, line=line)
            if w == "REPEAT":
                self.advance()
                body = self.parse_stmts("UNTIL")
                self.kw("UNTIL")
                cond = self.parse_expr()
                self.kw("END_REPEAT")
                self.accept_op(";")
                return A.Repeat(body, cond, line=line)
            if w in ("EXIT", "CONTINUE", "RETURN"):
                self.advance()
                self.op(";")
                return {"EXIT": A.Exit, "CONTINUE": A.Continue, "RETURN": A.Return}[w](line=line)
        target = self.parse_postfix(self.parse_primary())
        if self.accept_op(":="):
            value = self.parse_expr()
            self.op(";")
            return A.Assign(target, value, line=line)
        if isinstance(target, A.Call):
            self.op(";")
            return A.CallStmt(target, line=line)
        raise STError("expected ':=' or call", self.tok.line, self.tok.col)

    def parse_if(self):
        line = self.tok.line
        self.kw("IF")
        branches = []
        cond = self.parse_expr()
        self.kw("THEN")
        branches.append((cond, self.parse_stmts("ELSIF", "ELSE", "END_IF")))
        orelse = []
        while self.at_kw("ELSIF"):
            self.advance()
            cond = self.parse_expr()
            self.kw("THEN")
            branches.append((cond, self.parse_stmts("ELSIF", "ELSE", "END_IF")))
        if self.at_kw("ELSE"):
            self.advance()
            orelse = self.parse_stmts("END_IF")
        self.kw("END_IF")
        self.accept_op(";")
        return A.If(branches, orelse, line=line)

    def _at_case_label(self):
        """True if the upcoming tokens are 'label[, label]* :' (not ':=')."""
        j, depth = self.i, 0
        while j < len(self.toks):
            t = self.toks[j]
            if t.kind == "OP":
                if t.value == ":" and depth == 0:
                    return True
                if t.value in (";", ":=", "=>"):
                    return False
                if t.value in ("(", "["):
                    depth += 1
                if t.value in (")", "]"):
                    depth -= 1
            elif t.kind == "KW" and t.value in ("ELSE", "END_CASE", "IF", "CASE",
                                                 "FOR", "WHILE", "REPEAT"):
                return False
            elif t.kind == "EOF":
                return False
            j += 1
        return False

    def parse_case(self):
        line = self.tok.line
        self.kw("CASE")
        sel = self.parse_expr()
        self.kw("OF")
        cases, orelse = [], []
        while not self.at_kw("ELSE", "END_CASE"):
            labels = []
            while True:
                lo = self.parse_expr()
                if self.accept_op(".."):
                    labels.append((lo, self.parse_expr()))
                else:
                    labels.append(lo)
                if not self.accept_op(","):
                    break
            self.op(":")
            body = []
            while not self.at_kw("ELSE", "END_CASE") and not self._at_case_label():
                if self.accept_op(";"):
                    continue
                body.append(self.parse_stmt())
            cases.append((labels, body))
        if self.at_kw("ELSE"):
            self.advance()
            orelse = self.parse_stmts("END_CASE")
        self.kw("END_CASE")
        self.accept_op(";")
        return A.Case(sel, cases, orelse, line=line)

    # -- expressions -----------------------------------------------------------
    BIN_LEVELS = [
        ("OR",), ("XOR",), ("AND", "&"), ("=", "<>"), ("<", ">", "<=", ">="),
        ("+", "-"), ("*", "/", "MOD"),
    ]

    def parse_expr(self, level=0):
        if level == len(self.BIN_LEVELS):
            return self.parse_power()
        ops = self.BIN_LEVELS[level]
        left = self.parse_expr(level + 1)
        while (self.tok.kind in ("OP", "KW")) and self.tok.value in ops:
            line = self.tok.line
            op = self.advance().value
            if op == "&":
                op = "AND"
            right = self.parse_expr(level + 1)
            left = A.BinOp(op, left, right, line=line)
        return left

    def parse_power(self):
        left = self.parse_unary()
        while self.at_op("**"):
            line = self.advance().line
            left = A.BinOp("**", left, self.parse_unary(), line=line)
        return left

    def parse_unary(self):
        line = self.tok.line
        if self.at_op("-"):
            self.advance()
            return A.UnOp("-", self.parse_unary(), line=line)
        if self.at_op("+"):
            self.advance()
            return self.parse_unary()
        if self.at_kw("NOT"):
            self.advance()
            return A.UnOp("NOT", self.parse_unary(), line=line)
        return self.parse_postfix(self.parse_primary())

    def parse_primary(self):
        t = self.tok
        line = t.line
        if t.kind in ("INT", "REAL"):
            self.advance()
            return A.Lit(t.value, t.kind, line=line)
        if t.kind == "TIME":
            self.advance()
            return A.Lit(t.value, "TIME", line=line)
        if t.kind == "STR":
            self.advance()
            return A.Lit(t.value, "STR", line=line)
        if t.kind == "KW" and t.value in ("TRUE", "FALSE"):
            self.advance()
            return A.Lit(t.value == "TRUE", "BOOL", line=line)
        if t.kind == "ID":
            self.advance()
            return A.Name(t.value, line=line)
        if self.at_op("("):
            self.advance()
            e = self.parse_expr()
            self.op(")")
            return e
        raise STError(f"unexpected {t.value or t.kind} in expression", t.line, t.col)

    def parse_postfix(self, e):
        while True:
            line = self.tok.line
            if self.at_op("."):
                self.advance()
                if self.at("INT"):             # bit access  x.3
                    e = A.Member(e, str(self.advance().value), line=line)
                else:
                    e = A.Member(e, self.ident(), line=line)
            elif self.at_op("["):
                self.advance()
                idx = [self.parse_expr()]
                while self.accept_op(","):
                    idx.append(self.parse_expr())
                self.op("]")
                e = A.Index(e, idx, line=line)
            elif self.at_op("(") and isinstance(e, (A.Name, A.Member, A.Index)):
                self.advance()
                args, named, outs = [], [], []
                while not self.at_op(")"):
                    if self.tok.kind == "ID" and self.peek().kind == "OP" \
                            and self.peek().value in (":=", "=>"):
                        nm = self.ident()
                        if self.advance().value == ":=":
                            named.append((nm, self.parse_expr()))
                        else:
                            outs.append((nm, self.parse_postfix(self.parse_primary())))
                    else:
                        args.append(self.parse_expr())
                    if not self.accept_op(","):
                        break
                self.op(")")
                e = A.Call(e, args, named, outs, line=line)
            else:
                return e


def parse(src):
    return Parser(src).parse_unit()
