"""AST node classes for the Octave subset."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


class Node:
    line: int = 0


# ---------------------------------------------------------------- expressions
@dataclass
class Num(Node):
    text: str
    line: int = 0

    @property
    def is_imag(self) -> bool:
        return self.text[-1] in "ijIJ"

    @property
    def is_int(self) -> bool:
        if self.is_imag or any(ch in self.text for ch in ".eEdD"):
            return False
        return int(self.text) < 2**31


@dataclass
class Str(Node):
    value: str
    line: int = 0


@dataclass
class Id(Node):
    name: str
    line: int = 0


@dataclass
class Colon(Node):
    """A bare ':' used as an index (magic colon)."""
    line: int = 0


@dataclass
class End(Node):
    """'end' inside an index expression."""
    line: int = 0


@dataclass
class Tilde(Node):
    """'~' placeholder in a multiple-assignment target list."""
    line: int = 0


@dataclass
class BinOp(Node):
    op: str
    left: Node
    right: Node
    line: int = 0


@dataclass
class UnOp(Node):
    op: str          # '-', '+', '!'
    operand: Node
    line: int = 0


@dataclass
class Postfix(Node):
    op: str          # "'" or ".'"
    operand: Node
    line: int = 0


@dataclass
class Range(Node):
    start: Node
    step: Optional[Node]
    stop: Node
    line: int = 0


@dataclass
class Index(Node):
    """base(args) -- either a function call or an array index."""
    base: Node
    args: list
    line: int = 0


@dataclass
class CellIndex(Node):
    base: Node
    args: list
    line: int = 0


@dataclass
class Field(Node):
    base: Node
    name: str
    line: int = 0


@dataclass
class Matrix(Node):
    rows: list        # list of list of Node
    line: int = 0


@dataclass
class Cell(Node):
    rows: list
    line: int = 0


@dataclass
class Pre(Node):
    """An expression already translated (an Ex), passed back into a builtin."""
    ex: object
    line: int = 0


@dataclass
class AnonFunc(Node):
    params: list
    body: Node
    line: int = 0
    uid: int = 0


@dataclass
class FuncHandle(Node):
    name: str
    line: int = 0


# ----------------------------------------------------------------- statements
@dataclass
class ExprStmt(Node):
    expr: Node
    printed: bool
    line: int = 0


@dataclass
class Assign(Node):
    targets: list        # list of lvalue nodes (Id / Index / Tilde)
    expr: Node
    printed: bool
    op: str = "="        # '=', '+=', '-=', '*=', '/=', '^='
    line: int = 0


@dataclass
class If(Node):
    clauses: list        # list of (cond, body)
    else_body: Optional[list]
    line: int = 0


@dataclass
class For(Node):
    var: str
    expr: Node
    body: list
    line: int = 0


@dataclass
class While(Node):
    cond: Node
    body: list
    line: int = 0


@dataclass
class DoUntil(Node):
    body: list
    cond: Node
    line: int = 0


@dataclass
class Switch(Node):
    expr: Node
    cases: list          # list of (value_expr, body)
    otherwise: Optional[list]
    line: int = 0


@dataclass
class Break(Node):
    line: int = 0


@dataclass
class Continue(Node):
    line: int = 0


@dataclass
class Return(Node):
    line: int = 0


@dataclass
class Command(Node):
    words: list
    line: int = 0
    printed: bool = False      # no ';': a function's result is shown as ans


@dataclass
class Global(Node):
    kind: str            # 'global' or 'persistent'
    names: list
    line: int = 0
    inits: dict = None   # name -> initial value expression


@dataclass
class TryCatch(Node):
    body: list
    ident: Optional[str]
    catch_body: list
    line: int = 0


@dataclass
class Comment(Node):
    text: str
    line: int = 0


@dataclass
class Function(Node):
    name: str
    params: list
    outputs: list
    body: list
    line: int = 0
    subfunctions: list = field(default_factory=list)


@dataclass
class Program(Node):
    body: list           # script statements
    functions: dict      # name -> Function
    line: int = 0
