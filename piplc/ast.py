"""AST node definitions."""
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class Node:
    line: int = field(default=0, kw_only=True)


# ---- types ---------------------------------------------------------------
@dataclass
class TypeRef(Node):
    name: str                       # elementary, FB, or user type name


@dataclass
class ArrayType(Node):
    ranges: list                    # [(lo_expr, hi_expr), ...]
    elem: Any


@dataclass
class StructType(Node):
    members: list                   # [VarDecl]


# ---- declarations --------------------------------------------------------
@dataclass
class VarDecl(Node):
    name: str
    type: Any
    init: Any = None
    section: str = "VAR"            # VAR, VAR_INPUT, VAR_OUTPUT, ...
    constant: bool = False
    retain: bool = False
    address: Optional[str] = None   # %IX0.0 etc.


@dataclass
class POU(Node):
    kind: str                       # PROGRAM, FUNCTION_BLOCK, FUNCTION
    name: str
    vars: list
    body: list
    ret_type: Any = None


@dataclass
class TypeDecl(Node):
    name: str
    type: Any


@dataclass
class Unit(Node):
    pous: dict
    types: dict
    globals: list


# ---- expressions ---------------------------------------------------------
@dataclass
class Lit(Node):
    value: Any
    kind: str = ""                  # 'TIME', 'STR', ...


@dataclass
class Name(Node):
    id: str


@dataclass
class Member(Node):
    obj: Any
    field: str


@dataclass
class Index(Node):
    obj: Any
    idx: list


@dataclass
class BinOp(Node):
    op: str
    left: Any
    right: Any


@dataclass
class UnOp(Node):
    op: str
    operand: Any


@dataclass
class Call(Node):
    func: Any                       # Name / Member
    args: list                      # positional exprs
    named: list                     # [(name, expr)]
    outs: list                      # [(name, lvalue)]  for '=>'


@dataclass
class StructInit(Node):
    items: list                     # [(name, expr)] or positional list


@dataclass
class ArrayInit(Node):
    items: list


# ---- statements ----------------------------------------------------------
@dataclass
class Assign(Node):
    target: Any
    value: Any


@dataclass
class CallStmt(Node):
    call: Call


@dataclass
class If(Node):
    branches: list                  # [(cond, body)]
    orelse: list


@dataclass
class Case(Node):
    selector: Any
    cases: list                     # [([labels], body)] label: expr | (lo, hi)
    orelse: list


@dataclass
class For(Node):
    var: str
    start: Any
    stop: Any
    step: Any
    body: list


@dataclass
class While(Node):
    cond: Any
    body: list


@dataclass
class Repeat(Node):
    body: list
    cond: Any


@dataclass
class Exit(Node):
    pass


@dataclass
class Continue(Node):
    pass


@dataclass
class Return(Node):
    pass
