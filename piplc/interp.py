"""Tree-walking interpreter and scan-cycle runtime for Structured Text."""
import copy
import math

from . import ast as A
from .lexer import STError, spell
from .stdlib import STD_FBS, Obj, StdFB, lookup_func
from .types import ELEMENTARY, INT_TYPES, coerce, default

MAX_LOOP = 1_000_000   # watchdog for a single loop inside one scan


class _Exit(Exception):
    pass


class _Continue(Exception):
    pass


class _Return(Exception):
    pass


class STArray:
    def __init__(self, dims, elem, data):
        self.dims = dims          # [(lo, hi)]
        self.elem = elem          # type descriptor
        self.data = data

    def offset(self, idx, line):
        if self.dims is None:
            raise STError("ARRAY[*] used before it is passed in", line)
        if len(idx) != len(self.dims):
            raise STError("wrong number of array indices", line)
        off = 0
        for i, (lo, hi) in zip(idx, self.dims):
            i = int(i)
            if not lo <= i <= hi:
                raise STError(f"array index {i} out of bounds [{lo}..{hi}]", line)
            off = off * (hi - lo + 1) + (i - lo)
        return off

    def __repr__(self):
        return "[" + ", ".join(map(repr, self.data)) + "]"


class Instance(Obj):
    """Instance of a user PROGRAM or FUNCTION_BLOCK."""

    def __init__(self, pou):
        super().__init__()
        self.pou = pou
        self.type_name = pou.name
        self.input_order = [d.name for d in pou.vars if d.section == "VAR_INPUT"]
        self.in_out = {d.name for d in pou.vars if d.section == "VAR_IN_OUT"}
        self.temps = [d for d in pou.vars if d.section == "VAR_TEMP"]


class Runtime:
    def __init__(self, unit):
        self.unit = unit
        self.now = 0              # milliseconds since start
        self.cycle = 0
        self.globals = Obj()
        self.programs = {}
        self.io_map = {}          # address -> (container, name)
        self._consts = set()
        for d in unit.globals:
            self._declare(self.globals, d, self.globals)

    # ---------------------------------------------------------- types/values
    def resolve(self, t):
        if isinstance(t, A.TypeRef):
            n = t.name
            if n in ELEMENTARY:
                return ("E", n)
            if n in STD_FBS or (n in self.unit.pous and
                                self.unit.pous[n].kind == "FUNCTION_BLOCK"):
                return ("FB", n)
            if n in self.unit.types:
                return self.resolve(self.unit.types[n].type)
            raise STError(f"unknown type {n}", t.line)
        if isinstance(t, A.ArrayType):
            if any(r is None for r in t.ranges):
                if not all(r is None for r in t.ranges):
                    raise STError("ARRAY[*] cannot mix * with fixed ranges", t.line)
                return ("A", None, self.resolve(t.elem), len(t.ranges))
            dims = [(int(self.const_eval(lo)), int(self.const_eval(hi))) for lo, hi in t.ranges]
            return ("A", dims, self.resolve(t.elem))
        if isinstance(t, A.StructType):
            return ("S", t.members)
        if isinstance(t, tuple):
            return t
        raise STError(f"bad type {t}")

    def const_eval(self, e):
        return self.eval(e, self.globals)

    def make(self, desc, init=None, scope=None):
        kind = desc[0]
        if kind == "E":
            if init is None:
                return default(desc[1])
            return coerce(desc[1], self.eval(init, scope or self.globals))
        if kind == "A":
            dims, elem = desc[1], desc[2]
            if dims is None:            # ARRAY[*]: bound to the caller's array on each call
                return STArray(None, elem, [])
            size = 1
            for lo, hi in dims:
                size *= hi - lo + 1
            items = init.items if isinstance(init, A.ArrayInit) else []
            data = [self.make(elem, items[i] if i < len(items) else None, scope)
                    for i in range(size)]
            return STArray(dims, elem, data)
        if kind == "S":
            o = Obj()
            o.desc = desc
            for m in desc[1]:
                self._declare(o, m, scope)
            self._apply_struct_init(o, init, scope)
            return o
        if kind == "FB":
            name = desc[1]
            o = STD_FBS[name]() if name in STD_FBS else self.instantiate(name)
            self._apply_struct_init(o, init, scope)
            return o
        raise STError(f"bad type descriptor {desc}")

    def _apply_struct_init(self, o, init, scope):
        if isinstance(init, A.StructInit):
            for nm, e in init.items:
                if nm not in o.vars:
                    raise STError(f"no member {nm}", e.line)
                o.vars[nm] = self.make(o.types[nm], e, scope)

    def _declare(self, obj, d, scope):
        desc = self.resolve(d.type)
        if desc[0] == "A" and desc[1] is None and d.section != "VAR_IN_OUT":
            raise STError(f"{spell(d.name)}: ARRAY[*] is allowed in VAR_IN_OUT only", d.line)
        obj.types[d.name] = desc
        obj.vars[d.name] = self.make(desc, d.init, scope)
        if d.address:
            self.io_map[d.address] = (obj, d.name)
        if d.constant:
            self._consts.add((id(obj), d.name))

    def instantiate(self, pou_name):
        pou = self.unit.pous.get(pou_name)
        if pou is None:
            raise STError(f"unknown POU {pou_name}")
        inst = Instance(pou)
        for d in pou.vars:
            if d.section == "VAR_EXTERNAL":
                if d.name not in self.globals.vars:
                    raise STError(f"VAR_EXTERNAL {d.name} has no VAR_GLOBAL", d.line)
                continue
            if d.section == "VAR_GLOBAL":
                self._declare(self.globals, d, self.globals)
                continue
            self._declare(inst, d, inst)
        return inst

    # ----------------------------------------------------------- program run
    def add_program(self, name):
        pou = self.unit.pous.get(name)
        if pou is None or pou.kind != "PROGRAM":
            raise STError(f"no PROGRAM named {name}")
        self.programs[name] = self.instantiate(name)
        return self.programs[name]

    def scan(self):
        for inst in self.programs.values():
            self.run_body(inst)
        self.cycle += 1

    def run_body(self, inst):
        for d in inst.temps:
            inst.vars[d.name] = self.make(inst.types[d.name], d.init, inst)
        try:
            self.exec_block(inst.pou.body, inst)
        except _Return:
            pass

    # ------------------------------------------------------------- statements
    def exec_block(self, stmts, scope):
        for s in stmts:
            self.exec(s, scope)

    def exec(self, s, scope):
        t = type(s)
        if t is A.Assign:
            self.store(s.target, self.eval(s.value, scope), scope)
        elif t is A.CallStmt:
            self.call(s.call, scope)
        elif t is A.If:
            for cond, body in s.branches:
                if self.eval(cond, scope):
                    self.exec_block(body, scope)
                    return
            self.exec_block(s.orelse, scope)
        elif t is A.Case:
            v = self.eval(s.selector, scope)
            for labels, body in s.cases:
                for lab in labels:
                    if isinstance(lab, tuple):
                        hit = self.eval(lab[0], scope) <= v <= self.eval(lab[1], scope)
                    else:
                        hit = self.eval(lab, scope) == v
                    if hit:
                        self.exec_block(body, scope)
                        return
            self.exec_block(s.orelse, scope)
        elif t is A.For:
            var = A.Name(s.var, line=s.line)
            i = self.eval(s.start, scope)
            stop = self.eval(s.stop, scope)
            step = self.eval(s.step, scope) if s.step else 1
            if step == 0:
                raise STError("FOR step is 0", s.line)
            n = 0
            while (i <= stop) if step > 0 else (i >= stop):
                self.store(var, i, scope)
                try:
                    self.exec_block(s.body, scope)
                except _Exit:
                    break
                except _Continue:
                    pass
                i = self.eval(var, scope) + step
                n += 1
                if n > MAX_LOOP:
                    raise STError("watchdog: FOR loop too long", s.line)
        elif t is A.While:
            n = 0
            while self.eval(s.cond, scope):
                try:
                    self.exec_block(s.body, scope)
                except _Exit:
                    break
                except _Continue:
                    pass
                n += 1
                if n > MAX_LOOP:
                    raise STError("watchdog: WHILE loop too long", s.line)
        elif t is A.Repeat:
            n = 0
            while True:
                try:
                    self.exec_block(s.body, scope)
                except _Exit:
                    break
                except _Continue:
                    pass
                if self.eval(s.cond, scope):
                    break
                n += 1
                if n > MAX_LOOP:
                    raise STError("watchdog: REPEAT loop too long", s.line)
        elif t is A.Exit:
            raise _Exit()
        elif t is A.Continue:
            raise _Continue()
        elif t is A.Return:
            raise _Return()
        else:
            raise STError(f"cannot execute {t.__name__}", s.line)

    # ---------------------------------------------------------------- lvalues
    def _ref(self, e, scope):
        """Resolve an lvalue to (container, key)."""
        if isinstance(e, A.Name):
            if e.id in scope.vars:
                return scope, e.id
            if e.id in self.globals.vars:
                return self.globals, e.id
            raise STError(f"unknown variable {e.id}", e.line)
        if isinstance(e, A.Member):
            if e.field.isdigit():
                return ("BIT", self._ref(e.obj, scope), int(e.field)), None
            obj = self.eval(e.obj, scope)
            if not isinstance(obj, Obj) or e.field not in obj.vars:
                raise STError(f"no member {e.field}", e.line)
            return obj, e.field
        if isinstance(e, A.Index):
            arr = self.eval(e.obj, scope)
            if not isinstance(arr, STArray):
                raise STError("indexing a non-array", e.line)
            idx = [self.eval(i, scope) for i in e.idx]
            return arr, arr.offset(idx, e.line)
        raise STError("invalid assignment target", e.line)

    def store(self, target, value, scope):
        cont, key = self._ref(target, scope)
        self._store_ref(cont, key, value, target.line)

    def _store_ref(self, cont, key, value, line=0):
        if isinstance(cont, tuple) and cont[0] == "BIT":
            (c, k), bit = cont[1], cont[2]
            cur = c.data[k] if isinstance(c, STArray) else c.vars[k]
            new = (cur | (1 << bit)) if value else (cur & ~(1 << bit))
            return self._store_ref(c, k, new, line)
        if isinstance(cont, STArray):
            desc = cont.elem
            cont.data[key] = self._conv(desc, value)
            return
        if (id(cont), key) in self._consts:
            raise STError(f"cannot assign to CONSTANT {key}", line)
        cont.vars[key] = self._conv(cont.types.get(key), value)

    def _conv(self, desc, value):
        if desc and desc[0] == "E":
            return coerce(desc[1], value)
        if isinstance(value, (STArray, Obj)):
            return copy.deepcopy(value)
        return value

    # ------------------------------------------------------------ expressions
    def eval(self, e, scope):
        t = type(e)
        if t is A.Lit:
            return e.value
        if t is A.Name:
            if e.id in scope.vars:
                return scope.vars[e.id]
            if e.id in self.globals.vars:
                return self.globals.vars[e.id]
            raise STError(f"unknown variable {e.id}", e.line)
        if t is A.BinOp:
            return self.binop(e, scope)
        if t is A.UnOp:
            v = self.eval(e.operand, scope)
            if e.op == "-":
                return -v
            return (not v) if isinstance(v, bool) else ~v
        if t is A.Member:
            if e.field.isdigit():
                return bool((self.eval(e.obj, scope) >> int(e.field)) & 1)
            obj = self.eval(e.obj, scope)
            if not isinstance(obj, Obj) or e.field not in obj.vars:
                raise STError(f"no member {e.field}", e.line)
            return obj.vars[e.field]
        if t is A.Index:
            arr = self.eval(e.obj, scope)
            if not isinstance(arr, STArray):
                raise STError("indexing a non-array", e.line)
            return arr.data[arr.offset([self.eval(i, scope) for i in e.idx], e.line)]
        if t is A.Call:
            return self.call(e, scope)
        raise STError(f"cannot evaluate {t.__name__}", getattr(e, "line", None))

    def binop(self, e, scope):
        op = e.op
        a = self.eval(e.left, scope)
        # short-circuit evaluation for BOOL operands
        if op == "AND" and a is False:
            return False
        if op == "OR" and a is True:
            return True
        b = self.eval(e.right, scope)
        if op == "+":
            return a + b
        if op == "-":
            return a - b
        if op == "*":
            return a * b
        if op == "/":
            if b == 0:
                raise STError("division by zero", e.line)
            if isinstance(a, int) and isinstance(b, int):
                q = abs(a) // abs(b)
                return q if (a >= 0) == (b >= 0) else -q
            return a / b
        if op == "MOD":
            if b == 0:
                raise STError("division by zero", e.line)
            if isinstance(a, int) and isinstance(b, int):
                return int(math.fmod(a, b))
            return math.fmod(a, b)
        if op == "**":
            return float(a) ** b
        if op == "=":
            return a == b
        if op == "<>":
            return a != b
        if op == "<":
            return a < b
        if op == ">":
            return a > b
        if op == "<=":
            return a <= b
        if op == ">=":
            return a >= b
        if op == "AND":
            return a & b
        if op == "OR":
            return a | b
        if op == "XOR":
            return a ^ b
        raise STError(f"unknown operator {op}", e.line)

    # ------------------------------------------------------------------ calls
    def call(self, c, scope):
        f = c.func
        # FB instance call
        target = None
        if isinstance(f, (A.Member, A.Index)):
            target = self.eval(f, scope)
        elif isinstance(f, A.Name):
            if f.id in scope.vars:
                target = scope.vars[f.id]
            elif f.id in self.globals.vars:
                target = self.globals.vars[f.id]
        if isinstance(target, Obj):
            return self.call_fb(target, c, scope)
        if not isinstance(f, A.Name):
            raise STError("not callable", c.line)
        name = f.id
        pou = self.unit.pous.get(name)
        if pou is not None and pou.kind == "FUNCTION":
            return self.call_user_func(pou, c, scope)
        if name in ("LOWER_BOUND", "UPPER_BOUND"):
            return self.bound(name, c, scope)
        fn, _ = lookup_func(name)
        if fn is None:
            raise STError(f"unknown function {name}", c.line)
        args = [self.eval(a, scope) for a in c.args] + \
               [self.eval(v, scope) for _, v in c.named]
        try:
            return fn(*args)
        except (TypeError, ValueError, IndexError) as ex:
            raise STError(f"{name}: {ex}", c.line)

    def bound(self, name, c, scope):
        args = list(c.args) + [v for _, v in c.named]
        if len(args) != 2:
            raise STError(f"{name} takes 2 arguments (array, dimension)", c.line)
        arr = self.eval(args[0], scope)
        dim = self.eval(args[1], scope)
        if not isinstance(arr, STArray) or arr.dims is None:
            raise STError(f"{name} needs an array", c.line)
        if not 1 <= int(dim) <= len(arr.dims):
            raise STError(f"{name}: the array has {len(arr.dims)} dimension(s), not {dim}", c.line)
        return arr.dims[int(dim) - 1][0 if name == "LOWER_BOUND" else 1]

    def _bind_inputs(self, inst, c, scope):
        """Assign call arguments into an instance. Returns in_out write-back list."""
        writeback = []
        order = inst.input_order + sorted(getattr(inst, "in_out", ()))
        for i, a in enumerate(c.args):
            if i >= len(order):
                raise STError("too many arguments", c.line)
            c_named = (order[i], a)
            writeback += self._bind_one(inst, c_named, scope)
        for nv in c.named:
            writeback += self._bind_one(inst, nv, scope)
        return writeback

    def _bind_one(self, inst, nv, scope):
        name, expr = nv
        if name not in inst.vars:
            raise STError(f"{inst.type_name} has no input {name}", expr.line)
        if name in getattr(inst, "in_out", ()):
            ref = self._ref(expr, scope)
            cont, key = ref
            cur = cont.data[key] if isinstance(cont, STArray) else cont.vars[key]
            inst.vars[name] = cur
            return [(ref, name)]
        self._store_ref(inst, name, self.eval(expr, scope), expr.line)
        return []

    def _finish_call(self, inst, c, scope, writeback):
        for (cont, key), name in writeback:
            cur = cont.data[key] if isinstance(cont, STArray) else cont.vars[key]
            if cur is inst.vars[name]:      # an array or structure: changed in place
                continue
            self._store_ref(cont, key, inst.vars[name])
        for name, target in c.outs:
            if name not in inst.vars:
                raise STError(f"{inst.type_name} has no output {name}", c.line)
            self.store(target, inst.vars[name], scope)

    def call_fb(self, inst, c, scope):
        wb = self._bind_inputs(inst, c, scope)
        if isinstance(inst, StdFB):
            inst.execute(self)
        elif isinstance(inst, Instance):
            self.run_body(inst)
        else:
            raise STError("not a function block", c.line)
        self._finish_call(inst, c, scope, wb)
        return None

    def call_user_func(self, pou, c, scope):
        inst = self.instantiate(pou.name)
        ret_desc = self.resolve(pou.ret_type)
        inst.types[pou.name] = ret_desc
        inst.vars[pou.name] = self.make(ret_desc)
        wb = self._bind_inputs(inst, c, scope)
        self.run_body(inst)
        self._finish_call(inst, c, scope, wb)
        return inst.vars[pou.name]


def _is_int(t):
    return t in INT_TYPES
