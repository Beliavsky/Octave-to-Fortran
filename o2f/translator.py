"""Translate an Octave AST to Fortran.

The same code path is used for type inference and for code generation.  The
translator runs over the whole program repeatedly in *infer* mode, joining the
types of every variable assignment, until nothing changes.  It then runs once
more in *emit* mode to produce Fortran source.

User functions are specialized on the types of their arguments (and on
``nargin``), so ``f(3)`` and ``f([1 2 3])`` can produce two Fortran procedures.
Anonymous functions become internal procedures of the scope that defines
them; captured variables are reached by host association.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Optional

from . import ast as A
from .types import (BOOL, CHAR, CHAR1, CHARMAT, FORMULA, COMPLEX, EMPTY, INT, REAL, SPARSE, UNKNOWN, T, TypeConflict,
                    join, mat, normalize_arg, normalize_result, vec)

MAX_PASSES = 40

# Fortran operator precedence levels used for parenthesization
P_ATOM, P_POW, P_MUL, P_ADD, P_CAT, P_REL, P_NOT, P_AND, P_OR = 10, 9, 8, 6, 5, 4, 3, 2, 1


class TranslateError(Exception):
    def __init__(self, msg: str, line: int = 0):
        super().__init__(f"line {line}: {msg}" if line else msg)
        self.line = line


class TooManyInputs(TranslateError):
    """A user function called with more arguments than it has parameters:
    Octave fails when the call is made, and so does the translation."""
    def __init__(self, name: str):
        super().__init__(f"too many arguments in call to '{name}'")
        self.name = name


@dataclass
class Ex:
    code: str
    t: T
    prec: int = P_ATOM
    neg: bool = False         # code starts with a unary minus
    lit: Optional[str] = None  # numeric literal text, if a literal
    as_real: Optional[str] = None  # real-valued code for an integer result (floor of a real)
    flex: bool = False        # A(v) of a matrix: a column if A has one column at run time
    rinc: Optional[str] = None  # increment (of t.base) of a value Octave keeps as a range

    def __str__(self) -> str:
        return self.code


def unknown() -> Ex:
    return Ex("?", UNKNOWN)


# Names that must not be used for Fortran variables because the generated code
# refers to the intrinsic or runtime procedure of that name.
FORTRAN_RESERVED = {
    "abs", "acos", "acosh", "aimag", "aint", "all", "allocate", "allocated", "anint", "any", "asin",
    "asinh", "atan", "atan2", "atanh", "bessel_j0", "ceiling", "char", "cmplx", "cos", "cosh",
    "count", "cpu_time", "cshift", "date_and_time", "deallocate", "dble", "digits", "dim",
    "dot_product", "dp", "epsilon", "erf", "erfc", "exp", "exponent", "findloc", "floor",
    "fraction", "gamma", "huge", "hypot", "iachar", "achar", "ichar", "index", "int", "kind",
    "lbound", "len", "len_trim", "log", "log10", "log_gamma", "logical", "matmul", "max",
    "maxloc", "maxval", "merge", "min", "minloc", "minval", "mod", "modulo", "nint", "norm2",
    "pack", "product", "random_number", "random_seed", "real", "repeat", "reshape", "scan",
    "shape", "sign", "sin", "sinh", "size", "spread", "sqrt", "sum", "system_clock", "tan",
    "tanh", "tiny", "transpose", "trim", "ubound", "unpack", "verify", "adjustl", "adjustr",
    "new_line", "precision", "range", "present", "selected_real_kind", "storage_size",
    "iand", "ior", "ieor", "btest", "ibits", "ishft", "not", "null", "lge", "lgt", "lle", "llt",
    "is_iostat_end", "execute_command_line", "get_command_argument", "flush", "exit", "cycle",
    "stop", "return", "go", "goto", "do", "if", "then", "else", "end", "program", "module",
    "contains", "function", "subroutine", "result", "call", "print", "write", "read", "use",
    "implicit", "none", "integer", "character", "type", "class", "select", "case", "where",
    "forall", "parameter", "intent", "in", "out", "inout", "dimension", "allocatable",
    "optional", "save", "data", "block", "associate", "interface", "procedure", "pure",
    "elemental", "recursive", "impure", "format", "open", "close", "inquire", "rewind",
    "backspace", "endfile", "nullify", "pointer", "target", "value", "volatile", "entry",
    "common", "equivalence", "external", "intrinsic", "include", "while", "error",
    "output_unit", "error_unit", "input_unit", "int64", "int32", "real64",
}


def _add_runtime_names():
    """User variables and functions must not take a public name of the runtime."""
    from .builtins import RUNTIME_NAMES
    FORTRAN_RESERVED.update(n.lower() for n in RUNTIME_NAMES)


@dataclass
class AnonSpec:
    uid: int
    node: A.AnonFunc
    argtypes: tuple
    host: "Scope"
    scope: "Scope" = None
    result: T = UNKNOWN
    fname: str = ""
    last_pass: int = -1
    in_progress: bool = False


@dataclass
class FuncSpec:
    func: A.Function
    argtypes: tuple
    nargout: Optional[int]
    scope: "Scope" = None
    out_types: list = field(default_factory=list)
    fname: str = ""
    last_pass: int = -1
    in_progress: bool = False
    callees: set = field(default_factory=set)
    live_callees: set = field(default_factory=set)   # called from reachable code
    root: bool = False           # called from the main program's reachable code
    is_function: bool = True     # Fortran function (vs subroutine)


class Scope:
    def __init__(self, kind: str, name: str, host: "Scope" = None):
        self.kind = kind              # 'main', 'func', 'anon'
        self.name = name
        self.host = host              # defining scope of an anonymous function
        self.vars: dict[str, T] = {}
        self.assigned: set[str] = set()
        self.params: list[str] = []
        self.outputs: list[str] = []
        self.param_types: dict[str, T] = {}
        self.empty_params: set[str] = set()
        self.modified_params: set[str] = set()
        self.fnames: dict[str, str] = {}
        self.taken: set[str] = set()
        self.temps: dict[str, T] = {}
        self.int_temps: set[str] = set()
        self.anons: list[AnonSpec] = []
        self.handle_bindings: dict[str, AnonSpec] = {}
        self.grow_vars: set[str] = set()
        self.grow_shape: dict = {}
        self.bool_lits: dict = {}     # variable -> literal booleans it is assigned
        self.scalar_promoted: set = set()  # matrices that are also assigned scalars
        self.range_vars: set[str] = set()
        self.range_operands: set[str] = set()   # variables used in + - * (may need the increment)
        self.range_incs: dict[str, set] = {}    # increments of the ranges assigned to a variable
        self.range_inc_temps: dict[str, str] = {}  # variable holding that increment
        self.globals: set[str] = set()
        self.persistents: dict[str, object] = {}   # name -> initial literal (or None)
        self.varargin_count = 0
        self.varargin_cell = None     # element type when varargin is packed into a cell
        self.line_vars: dict[str, str] = {}   # fgetl/fgets variable -> its "line was read" flag
        self.nargin: int = 0
        self.nargout: int = 0
        self.sparse_denied: set[str] = set()   # sparse values used as full matrices
        self.uses_ans = False
        self.loop_counters: set[str] = set()
        self.needs_end_label = False
        self.spec = None

    def reserve(self, name: str):
        self.taken.add(name.lower())

    def fname(self, name: str) -> str:
        """Fortran name for Octave variable ``name`` in this scope."""
        f = self.fnames.get(name)
        if f is not None:
            return f
        base = name
        if base.lower() in FORTRAN_RESERVED or base.lower() in self.taken:
            base = base + "_"
        cand = base
        k = 2
        while cand.lower() in self.taken:
            cand = f"{base}{k}"
            k += 1
        self.taken.add(cand.lower())
        self.fnames[name] = cand
        return cand

    def new_temp(self, prefix: str, t: T) -> str:
        k = 1
        while f"{prefix}{k}".lower() in self.taken:
            k += 1
        name = f"{prefix}{k}"
        self.taken.add(name.lower())
        self.temps[name] = t
        return name


def load_target(st):
    """Variable created by "load file.txt" or load('file.txt') without an output."""
    from pathlib import PurePath
    fname = None
    if isinstance(st, A.Command) and st.words[0] == "load":
        files = [w for w in st.words[1:] if not w.startswith("-")]
        fname = files[0].strip("'\"") if files else None
    elif isinstance(st, A.ExprStmt) and isinstance(st.expr, A.Index) \
            and isinstance(st.expr.base, A.Id) and st.expr.base.name == "load" \
            and st.expr.args and isinstance(st.expr.args[0], A.Str):
        fname = st.expr.args[0].value
    if fname is None:
        return None
    stem = re.sub(r"\W", "_", PurePath(fname).stem)
    return stem if stem and stem[0].isalpha() else "x" + stem


# command-syntax words with no effect on the computation
COMMAND_WORDS_IGNORED = {"clc", "clear", "close", "hold", "more", "pkg", "figure", "view",
                         "graphics_toolkit", "clearvars", "echo", "diary", "page_screen_output",
                         "page_output_immediately", "grid", "axis", "drawnow", "beep", "warning",
                         "addpath", "rmpath", "shading", "colormap", "clf", "format"}


def collect_assigned(stmts: list, out: set):
    for st in stmts:
        lt = load_target(st)
        if lt:
            out.add(lt)
        if isinstance(st, A.Assign):
            for tg in st.targets:
                b = tg
                while isinstance(b, (A.Index, A.CellIndex, A.Field)):
                    b = b.base
                if isinstance(b, A.Id):
                    out.add(b.name)
        elif isinstance(st, A.For):
            out.add(st.var)
            collect_assigned(st.body, out)
        elif isinstance(st, (A.While, A.DoUntil)):
            collect_assigned(st.body, out)
        elif isinstance(st, A.If):
            for _, b in st.clauses:
                collect_assigned(b, out)
            if st.else_body:
                collect_assigned(st.else_body, out)
        elif isinstance(st, A.Switch):
            for _, b in st.cases:
                collect_assigned(b, out)
            if st.otherwise:
                collect_assigned(st.otherwise, out)
        elif isinstance(st, A.TryCatch):
            collect_assigned(st.body, out)
            collect_assigned(st.catch_body, out)


def _lvalue_root(t):
    while isinstance(t, (A.Index, A.CellIndex, A.Field)):
        t = t.base
    return t.name if isinstance(t, A.Id) else None


def output_never_set(f) -> bool:
    """The function's first output is never assigned."""
    if not f.outputs:
        return False
    out = f.outputs[0]
    return not any(isinstance(n, A.Assign) and any(_root_name(tg) == out for tg in n.targets)
                   for n in walk_nodes(f.body))


def unset_at_returns(f) -> dict:
    """id(Return) -> (outputs of f that may be unset when that return is reached,
    those of them surely unset); only returns that may leave an output unset are listed."""
    outs = [o for o in f.outputs if o != "varargout"]
    res: dict = {}
    if not outs:
        return res
    everything = set(outs)
    for n in walk_nodes(f.body):
        # values set out of sight: eval('x = ...'), load, global
        if isinstance(n, A.Id) and n.name in ("eval", "evalin", "assignin", "load", "evalc") \
                or isinstance(n, A.Global) \
                or isinstance(n, A.Command) and n.words and n.words[0] in ("load", "eval", "global"):
            return res

    def walk(body, done, maybe):
        """(outputs surely set, outputs perhaps set) after body; surely set is
        everything when body cannot fall through"""
        done, maybe = set(done), set(maybe)
        for st in body:
            if isinstance(st, A.Assign):
                for tg in st.targets:
                    r = _root_name(tg)
                    if r in everything:
                        done.add(r)
                        maybe.add(r)
            elif isinstance(st, A.Return):
                left = everything - done
                if left:
                    res[id(st)] = (left, everything - maybe)
                return set(everything), maybe
            elif isinstance(st, (A.If, A.Switch)):
                if isinstance(st, A.If):
                    bodies, last = [b for _, b in st.clauses], st.else_body
                else:
                    bodies, last = [b for _, b in st.cases], st.otherwise
                ends = [walk(b, done, maybe) for b in bodies]
                ends.append(walk(last, done, maybe) if last is not None else (done, maybe))
                done = set.intersection(*(e[0] for e in ends))
                maybe = set.union(*(e[1] for e in ends))
            elif isinstance(st, A.For):
                v = {st.var} & everything      # the loop variable is set in the body
                maybe = maybe | v | walk(st.body, done | v, maybe | v)[1]
            elif isinstance(st, A.While):
                maybe = maybe | walk(st.body, done, maybe)[1]
            elif isinstance(st, A.DoUntil):
                done, maybe = walk(st.body, done, maybe)
            elif isinstance(st, A.TryCatch):
                m1 = walk(st.body, done, maybe)[1]
                m2 = walk(st.catch_body, done, maybe)[1]
                maybe = maybe | m1 | m2
        return done, maybe

    start = set(f.params) & everything
    walk(f.body, start, start)
    return res


def _root_name(t):
    while isinstance(t, (A.Index, A.CellIndex, A.Field)):
        t = t.base
    return t.name if isinstance(t, A.Id) else None


def wholly_assigned(body, name: str) -> bool:
    """``name`` is assigned in ``body``, and only as a whole (never x(i) = ...)."""
    whole = False
    for n in walk_nodes(body):
        if isinstance(n, A.Assign):
            for t in n.targets:
                if isinstance(t, A.Id) and t.name == name:
                    if n.op != "=":
                        return False
                    if any(isinstance(x, A.Id) and x.name == name for x in walk_nodes(n.expr)):
                        return False        # x = [a; x]: it grows from the value passed
                    whole = True
                elif not isinstance(t, A.Id) and _lvalue_root(t) == name:
                    return False
    return whole


def walk_nodes(node):
    """Yield every AST node below ``node`` (statements and expressions)."""
    if isinstance(node, list):
        for x in node:
            yield from walk_nodes(x)
        return
    if isinstance(node, tuple):
        for x in node:
            yield from walk_nodes(x)
        return
    if not isinstance(node, A.Node):
        return
    yield node
    for v in vars(node).values():
        if isinstance(v, (A.Node, list, tuple)):
            yield from walk_nodes(v)


def trailing_ones_dropped(args: list) -> list:
    """a(i, j, 1): subscripts beyond the second that are literal 1 select nothing."""
    args = list(args)
    while len(args) > 2 and isinstance(args[-1], A.Num) and args[-1].text == "1":
        args.pop()
    return args


def arith_chain(e) -> set:
    """ids of the element-wise +, -, .*, ./ operations at the top of ``e``."""
    out = set()
    stack = [e]
    while stack:
        n = stack.pop()
        if isinstance(n, A.BinOp) and n.op in ("+", "-", ".*", "./", ".^"):
            out.add(id(n))
            stack.extend([n.left, n.right])
        elif isinstance(n, A.BinOp) and n.op in ("*", "/"):
            stack.extend([n.left, n.right])
        elif isinstance(n, A.UnOp):
            stack.append(n.operand)
    return out


def _matrix_subscript(code: str):
    """X if ``code`` is reshape(X, [size(X)]), the form of a matrix subscript."""
    m = re.fullmatch(r"reshape\((.+), \[size\((.+)\)\]\)", code)
    if m and m.group(1) == m.group(2):
        return m.group(1)
    return None


def split_top(code: str, sep: str = ":") -> list[str]:
    """Split ``code`` at occurrences of ``sep`` outside parentheses and brackets."""
    parts, depth, cur = [], 0, ""
    for ch in code:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return parts


def range_to_vector(code: str, kind: str) -> str:
    """An integer vector for a subscript: lo:hi[:st] becomes colon(...)."""
    if kind != "range":
        return code
    p = split_top(code)
    if len(p) == 2:
        return f"colon({p[0]}, {p[1]})"
    return f"colon({p[0]}, {p[2]}, {p[1]})"


def reshapes_to_column(body: list, name: str) -> bool:
    """True if the function body begins (ignoring comments) by setting
    ``name = name(:)``: the local copy is then a column whatever was passed."""
    for st in body:
        if isinstance(st, A.Comment):
            continue
        if isinstance(st, A.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], A.Id) \
                and st.targets[0].name == name and isinstance(st.expr, A.Index) \
                and isinstance(st.expr.base, A.Id) and st.expr.base.name == name \
                and len(st.expr.args) == 1 and isinstance(st.expr.args[0], A.Colon):
            return True
        if isinstance(st, A.Assign) and all(isinstance(t, A.Id) and t.name != name
                                            for t in st.targets):
            continue
        return False
    return False


def find_doubling_vars(stmts: list, scope: Scope):
    """Variables that multiply themselves inside a while loop (a = a + a, b = b * beta):
    held as reals, since only floating-point arithmetic makes such loops end as in
    Octave (machine-constant searches)."""
    out = set()
    for loop in walk_nodes(stmts):
        if not isinstance(loop, A.While):
            continue
        for st in walk_nodes(loop.body):
            if not (isinstance(st, A.Assign) and len(st.targets) == 1
                    and isinstance(st.targets[0], A.Id)):
                continue
            x = st.targets[0].name
            e = st.expr
            while isinstance(e, A.Index) and isinstance(e.base, A.Id) \
                    and e.base.name in ("single", "double") and len(e.args) == 1:
                e = e.args[0]
            if isinstance(e, A.BinOp) and e.op in ("+", "*", ".*") and (
                    isinstance(e.left, A.Id) and e.left.name == x
                    or isinstance(e.right, A.Id) and e.right.name == x):
                other = e.right if isinstance(e.left, A.Id) and e.left.name == x else e.left
                if e.op == "+" and not (isinstance(other, A.Id) and other.name == x):
                    continue          # a = a + a only (not counters such as i = i + 1)
                out.add(x)
    scope.doubling_vars = out


def find_grow_vars(stmts: list, scope: Scope):
    """Variables whose first textual definition is an indexed assignment."""
    whole: set[str] = set(scope.params)
    grow: set[str] = set()

    def visit(sts):
        for st in sts:
            if isinstance(st, A.Assign):
                for tg in st.targets:
                    if isinstance(tg, A.Id):
                        # x = [] and c = {} do not give x a size
                        if not (isinstance(st.expr, (A.Matrix, A.Cell)) and not st.expr.rows):
                            whole.add(tg.name)
                        continue
                    node, first = tg, None
                    while not isinstance(node, A.Id):
                        if not isinstance(node, (A.Index, A.CellIndex, A.Field)):
                            break
                        first = node
                        node = node.base
                    if isinstance(node, A.Id) and isinstance(first, (A.Index, A.CellIndex)) \
                            and node.name not in whole:
                        grow.add(node.name)
            elif isinstance(st, A.For):
                whole.add(st.var)
                visit(st.body)
            elif isinstance(st, (A.While, A.DoUntil)):
                visit(st.body)
            elif isinstance(st, A.If):
                for _, b in st.clauses:
                    visit(b)
                if st.else_body:
                    visit(st.else_body)
            elif isinstance(st, A.Switch):
                for _, b in st.cases:
                    visit(b)
                if st.otherwise:
                    visit(st.otherwise)
            elif isinstance(st, A.TryCatch):
                visit(st.body)
    visit(stmts)
    scope.grow_vars = grow
    # the shape of a grown array from all its two-subscript assignments: always
    # x(i, 1) makes a column, always x(1, j) a row
    shapes: dict[str, set] = {}
    for n in walk_nodes(stmts):
        if isinstance(n, A.Assign):
            for tg in n.targets:
                if isinstance(tg, A.Index) and isinstance(tg.base, A.Id) and tg.base.name in grow:
                    kinds = shapes.setdefault(tg.base.name, set())
                    if len(tg.args) != 2:
                        kinds.add("other")
                        continue
                    one = [isinstance(a, A.Num) and a.text == "1" for a in tg.args]
                    kinds.add("col" if one[1] and not one[0] else "row" if one[0] and not one[1]
                              else "11" if all(one) else "mat")
    # variables assigned rows other than the first: m(i, :) = 'text'
    scope.row_vars = set()
    for n in walk_nodes(stmts):
        if isinstance(n, A.Assign):
            for tg in n.targets:
                if isinstance(tg, A.Index) and isinstance(tg.base, A.Id) and len(tg.args) == 2 \
                        and not (isinstance(tg.args[0], A.Num) and tg.args[0].text == "1") \
                        and not isinstance(tg.args[0], A.Colon):
                    scope.row_vars.add(tg.base.name)
    # (only x(1, 1) says nothing: a column, as the x(i, 1) code it usually comes with)
    scope.grow_shape = {k: ("col" if v <= {"col", "11"} else
                            "row" if v <= {"row", "11"} and "row" in v else None)
                        for k, v in shapes.items()}
    # variables that only ever hold a range (Octave stores and displays them as ranges)
    rng: dict[str, list] = {}       # the expressions assigned, None for anything else
    for st in walk_nodes(stmts):
        if isinstance(st, A.Assign):
            for tg in st.targets:
                if isinstance(tg, A.Id) and len(st.targets) == 1 and st.op == "=":
                    own = any(isinstance(n, A.Id) and n.name == tg.name
                              for n in walk_nodes([st.expr]))
                    rng.setdefault(tg.name, []).append(None if own else st.expr)
                else:
                    b = tg
                    while isinstance(b, (A.Index, A.CellIndex, A.Field)):
                        b = b.base
                    if isinstance(b, A.Id):
                        rng.setdefault(b.name, []).append(None)
        elif isinstance(st, A.For):
            rng.setdefault(st.var, []).append(None)
        elif isinstance(st, A.BinOp) and st.op in ("+", "-", "*", ".*"):
            scope.range_operands |= {x.name for x in (st.left, st.right) if isinstance(x, A.Id)}
        elif isinstance(st, A.UnOp) and isinstance(st.operand, A.Id):
            scope.range_operands.add(st.operand.name)
    names = {n for n in rng if n not in scope.params}
    while True:
        keep = {n for n in names if all(x is not None and is_range_node(x, names) for x in rng[n])}
        if keep == names:
            break
        names = keep
    scope.range_vars = names


def is_range_node(e, range_vars) -> bool:
    """e is a value that Octave keeps as a range: a:b, and r + x, r - x, r * x, -r of a
    range r and a scalar x (but not r / x, r' or [r])."""
    if isinstance(e, A.Range):
        return True
    if isinstance(e, A.Id):
        return e.name in range_vars
    if isinstance(e, A.UnOp):
        return e.op in ("-", "+") and is_range_node(e.operand, range_vars)
    if isinstance(e, A.BinOp) and e.op in ("+", "-", "*", ".*"):
        return is_range_node(e.left, range_vars) != is_range_node(e.right, range_vars)
    return False


def literal_value(code: str):
    """The value of a Fortran numeric literal (in parentheses if negative), else None."""
    m = re.fullmatch(r"\(?(-?[0-9.]+(?:e[-+]?\d+)?)(?:_dp)?\)?", code)
    return float(m.group(1)) if m else None


def real_literal(text: str) -> str:
    t = text.lower().replace("d", "e")
    try:
        v = float(t)
    except ValueError:
        v = None
    if v is not None and "e" in t:
        import math
        import struct
        if math.isinf(v):
            return "inf"                  # beyond the range of doubles, as Octave reads it
        if v == 0.0 and any(c in "123456789" for c in t.split("e")[0]):
            return "0.0_dp"               # below the smallest subnormal
        if 0.0 < v < 2.2250738585072014e-308:
            # a subnormal: gfortran's reading of such a constant is not exact
            bits = struct.unpack("<q", struct.pack("<d", v))[0]
            return f"transfer({bits}_int64, 1.0_dp)"
    if t.startswith("."):
        t = "0" + t
    if "e" in t:
        mant, ex = t.split("e", 1)
        if "." not in mant:
            mant += ".0"
        elif mant.endswith("."):
            mant += "0"
        if ex.startswith("+"):
            ex = ex[1:]
        return f"{mant}e{ex}_dp"
    if "." not in t:
        t += ".0"
    elif t.endswith("."):
        t += "0"
    return t + "_dp"


def complex_literal(re_text: str, im_text: str, re_neg: bool = False, im_neg: bool = False) -> str:
    """Fortran complex constant such as (1.0_dp, -2.0_dp)."""
    r = real_literal(re_text)
    i = real_literal(im_text)
    return f"({'-' if re_neg else ''}{r}, {'-' if im_neg else ''}{i})"


def fortran_string(s: str) -> str:
    """Fortran expression for a character constant (handles control chars)."""
    if s == "":
        return '""'
    parts = []
    buf = []
    for ch in s:
        o = ord(ch)
        if o < 32 or o == 127:
            if buf:
                parts.append('"' + "".join(buf).replace('"', '""') + '"')
                buf = []
            parts.append(f"achar({o})")
        else:
            buf.append(ch)
    if buf:
        parts.append('"' + "".join(buf).replace('"', '""') + '"')
    return " // ".join(parts)


def paren(ex: Ex, min_prec: int, right: bool = False) -> str:
    if ex.prec < min_prec or (right and ex.neg):
        return f"({ex.code})"
    return ex.code


# calls with a value that also move a file's position (kept as statements)
FILE_POSITION_CALLS = {"fseek", "fgetl", "fgets", "fscanf", "fread", "fskipl"}

NOOP_FUNCS = {"gca", "gcf", "odeplot", "odephas2", "odephas3", "bar3", "ezcontour", "ezmesh", "ezsurf", "movie", "pie3", "stem3", "uimenu", "waitbar", "tetramesh", "treeplot", "polarplot", "plotmatrix", "xline", "yline", "hggroup", "quiverc", "stackedplot", "lightangle", "campos", "camtarget", "camup", "camzoom", "camva", "rotate", "bar3h", "scatterbar", 
    "figure", "plot", "hold", "xlabel", "ylabel", "zlabel", "title", "legend", "grid", "axis",
    "subplot", "close", "clf", "drawnow", "print", "semilogx", "semilogy", "loglog", "bar",
    "hist", "histogram", "scatter", "surf", "mesh", "contour", "colorbar", "colormap", "text",
    "pause", "more", "clc", "clear", "clearvars", "pkg", "warning", "set", "line", "fill",
    "area", "stairs", "stem", "errorbar", "plot3", "graphics_toolkit", "beep", "page_screen_output",
    "page_output_immediately", "format", "addpath", "rmpath", "diary", "echo", "fflush",
    "box", "xlim", "ylim", "zlim", "saveas", "polar", "pie", "rand_seed_noop", "close_all",
    "input_noop", "keyboard", "dbstop", "profile", "rethrow", "lasterr",
    # more graphics: drawing has no effect on the computed output
    "view", "caxis", "patch", "quiver", "quiver3", "waterfall", "surfl", "surfc", "meshc",
    "meshz", "contourf", "contour3", "trisurf", "trimesh", "triplot", "image", "imagesc",
    "imshow", "spy", "pbaspect", "daspect", "camlight", "lighting", "material", "shading",
    "rectangle", "annotation", "scatter3", "fill3", "barh", "pcolor", "ribbon", "slice",
    "isosurface", "streamline", "comet", "comet3", "feather", "compass", "rose", "ezplot",
    "fplot", "plotyy", "hidden", "rotate3d", "zoom", "pan", "datetick", "xticks", "yticks",
    "zticks", "xticklabels", "yticklabels", "xtickangle", "axes", "uicontrol", "colororder",
    "alpha", "light", "whitebg", "refresh", "movegui", "imwrite", "getframe", "writeVideo",
    "open", "close_figure", "linkaxes", "sgtitle", "suptitle", "gtext", "ginput", "voronoi",
    "surface", "clabel", "trisurf3", "streamslice", "coneplot", "scatter3d",
    # colormaps (used only to color plots)
    "prism", "jet", "hsv", "gray", "hot", "cool", "spring", "summer", "autumn", "winter",
    "bone", "contrast", "copper", "pink", "colorcube", "flag", "parula", "viridis", "cubehelix",
}


class Translator:
    def __init__(self, program: A.Program, name: str = "main", script_functions=None):
        _add_runtime_names()
        self.persist_decls: dict = {}
        self.persist_types: dict = {}
        self.program = program
        self._weak = False
        self._cur_binop = None
        self._vector_ctx: set = set()
        self.functions: dict[str, A.Function] = dict(program.functions)
        if script_functions:
            self.functions.update(script_functions)
        self.prog_name = re.sub(r"\W", "_", name) or "main"
        if not self.prog_name[0].isalpha():
            self.prog_name = "x" + self.prog_name
        self.specs: dict = {}
        self.anon_specs: dict = {}
        self.anon_nodes: dict[int, tuple] = {}
        self.handle_cache: dict[int, A.AnonFunc] = {}
        self.anon_uid = 1_000_000_000   # above the parser's ids
        self.anon_clones: dict = {}
        self.mode = "infer"
        self.pass_no = 0
        self.changed = False
        self.lines: list[str] = []
        self.indent = 1
        self.pre: list[str] = []
        self.scope: Scope = None
        self.end_ctx: list = []
        self.loop_depth = 0
        self.warnings: list[str] = []
        self.uses_rng = False
        self.saved_files = {}       # a .mat file the program saves: its variables and types
        self.main = Scope("main", self.prog_name)
        self.gscope = Scope("global", "globals")
        self.init_aggregates()
        self.main.reserve(self.prog_name)
        self.main.reserve(self.prog_name + "_funcs")
        self.main.reserve(self.prog_name + "_types")
        self.main.reserve(self.prog_name + "_globals")
        for fn in self.functions:
            self.main.reserve(fn)
        self.current_line = 0

    # ================================================================ driver
    def translate(self) -> str:
        collect_assigned(self.program.body, self.main.assigned)
        find_grow_vars(self.program.body, self.main)
        find_doubling_vars(self.program.body, self.main)
        for p in range(MAX_PASSES):
            self.pass_no = p
            self.changed = False
            self.mode = "infer"
            self.run_scope_body(self.main, self.program.body)
            if not self.changed and p > 0:
                break
        else:
            raise TranslateError("type inference did not converge")
        self.final_pass = self.pass_no
        self.assign_names()
        self.mode = "emit"
        return self.emit_program()

    def mark_changed(self):
        self.changed = True

    def set_var(self, scope: Scope, name: str, t: T, line: int = 0):
        if not t.known:
            return
        if name in scope.globals and scope is not self.gscope:
            self.set_var(self.gscope, name, t, line)
            scope.vars[name] = self.gscope.vars.get(name, UNKNOWN)
            return
        if t.base == "struct" and scope.kind != "global":
            d = self.sdef(t.target)
            if d.hint == "struct":
                d.hint = name
        if t.base == "sparse" and name in scope.sparse_denied:
            t = T("real", 2)        # a sparse matrix used in ways only full ones support
        if t.base == "int" and name in getattr(scope, "doubling_vars", ()):
            t = T("real", t.rank, t.orient)
        if t.base == "int" and scope.kind == "func" and name in scope.outputs:
            # results are returned as reals: build them as reals
            t = T("real", t.rank, t.orient)

        if scope.kind == "func" and name in scope.persistents:
            # one variable for all specializations: one type
            key = scope.fname(name).lower()
            prev = self.persist_types.get(key, UNKNOWN)
            try:
                t = self.join_t(prev, t)
            except TypeConflict as exc:
                raise TranslateError(f"variable '{name}': {exc}", line)
            self.persist_types[key] = t
        old = self.canon(scope.vars.get(name, UNKNOWN))
        # a variable holding one character or a number keeps the character code
        if old == CHAR1 and t.rank <= 1 and t.base in ("bool", "int", "real"):
            old = INT
        elif t == CHAR1 and old.rank <= 1 and old.base in ("bool", "int", "real"):
            t = INT
        try:
            new = self.join_t(old, t)
        except TypeConflict as exc:
            raise TranslateError(f"variable '{name}': {exc}", line)
        if new != old:
            if self.mode == "emit":
                raise TranslateError(f"internal: type of '{name}' changed during emission "
                                     f"({old} -> {new})", line)
            scope.vars[name] = new
            self.mark_changed()
        elif scope.vars.get(name) != new:
            scope.vars[name] = new

    def owner_scope(self, name: str) -> Scope:
        return self.gscope if name in self.scope.globals else self.scope

    def warn(self, msg: str):
        m = f"line {self.current_line}: {msg}" if self.current_line else msg
        if m not in self.warnings:
            self.warnings.append(m)

    # ------------------------------------------------------------ scopes
    def run_scope_body(self, scope: Scope, body: list):
        saved = (self.scope, self.lines, self.indent, self.pre, self.loop_depth)
        self.scope = scope
        scope.body = body
        self.lines = []
        self.indent = 1
        self.pre = []
        self.loop_depth = 0
        try:
            self.stmts(body)
            return self.lines
        finally:
            self.scope, self.lines, self.indent, self.pre, self.loop_depth = saved

    def lookup_var(self, name: str):
        """Return (scope, type) for a variable visible from the current scope."""
        s = self.scope
        while s is not None:
            if name in s.globals:
                return self.gscope, self.canon(self.gscope.vars.get(name, UNKNOWN))
            if name in s.vars or name in s.assigned or name in s.params:
                t = s.vars.get(name, UNKNOWN)
                if not t.known and s.kind == "func" and name in s.persistents:
                    # one variable for all specializations: typed by any of them
                    t = self.persist_types.get(s.fname(name).lower(), UNKNOWN)
                    if t.known:
                        s.vars[name] = t
                return s, self.canon(t)
            if s.kind == "anon":
                s = s.host
            else:
                break
        return None, None

    # ------------------------------------------------------------ output
    def emit(self, line: str):
        self.lines.append("   " * self.indent + line)

    def flush_pre(self):
        for ln in self.pre:
            self.emit(ln)
        self.pre = []

    # ================================================================ statements
    def stmts(self, body: list):
        dead = False
        for st in body:
            if dead:
                # after a call that stops the program: its types still count (as
                # they did), but it is not emitted, and what cannot be translated
                # there does not matter
                if self.mode == "emit":
                    break
                self.in_dead = getattr(self, "in_dead", 0) + 1
                try:
                    self.stmt(st)
                except TranslateError:
                    pass
                finally:
                    self.in_dead -= 1
                continue
            n0 = len(self.lines)
            self.stmt_stops = False
            self.stmt(st)
            if self.stmt_stops:
                dead = True     # a statement that always stops the program (load of a .mat)
                self.stmt_stops = False
            if isinstance(st, (A.Return, A.Break, A.Continue)):
                dead = True     # the rest of the block never runs
            if isinstance(st, (A.ExprStmt, A.Assign)) and self.calls_undefined(st) and any(
                    "undefined_function(" in ln for ln in self.lines[n0:]):
                dead = True     # Octave stops at this call

    def stmt_try(self, st):
        """try ... catch err ... end: error() calls directly in the try block leave it
        (a named block) with the message, and the catch block runs; errors raised in
        called functions still stop the program."""
        k = getattr(st, "o2f_k", None)
        if k is None:
            k = getattr(self, "_try_count", 0) + 1
            self._try_count = k
            st.o2f_k = k            # the same names in every pass
        ident = st.ident
        base = ident if ident else f"o2f_err{k}"
        msgv, idv, flag = f"{base}_message", f"{base}_identifier", f"o2f_caught{k}"
        line = st.line
        for name, val in ((msgv, A.Str("", line)), (idv, A.Str("", line)),
                          (flag, A.Id("false", line))):
            self.stmt(A.Assign([A.Id(name, line)], val, False, line=line))
        # the flag is also set to true (by an error() call), so it is not a constant
        self.scope.bool_lits.setdefault(flag, set()).add("true")
        if any(isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.base.name in self.functions
               for n in walk_nodes(st.body)):
            self.warn("try/catch: only error() calls directly in the try block are caught")
        catch_body = st.catch_body or []
        if ident:
            # err.message, err.identifier -> the recorded text
            import copy as _copy
            catch_body = _copy.deepcopy(catch_body)

            def repl(node):
                if isinstance(node, list):
                    return [repl(x) for x in node]
                if isinstance(node, tuple):
                    return tuple(repl(x) for x in node)
                if not isinstance(node, A.Node):
                    return node
                if isinstance(node, A.Field) and isinstance(node.base, A.Id) \
                        and node.base.name == ident and node.name in ("message", "identifier"):
                    return A.Id(msgv if node.name == "message" else idv, node.line)
                for kk, v in vars(node).items():
                    if isinstance(v, (A.Node, list, tuple)):
                        setattr(node, kk, repl(v))
                return node
            catch_body = repl(catch_body)
        label = f"try{k}"
        self.flush_pre()
        self.emit(f"{label}: block")
        self.indent += 1
        stack = getattr(self, "try_stack", None)
        if stack is None:
            stack = self.try_stack = []
        stack.append({"scope": self.scope, "label": label, "msg": msgv, "id": idv, "flag": flag})
        try:
            self.stmts(st.body)
        finally:
            stack.pop()
            self.indent -= 1
        self.emit(f"end block {label}")
        if catch_body:
            self.stmt(A.If(clauses=[(A.Id(flag, line), catch_body)], else_body=None, line=line))

    def calls_undefined(self, st) -> bool:
        """st is a statement whose call is to a function neither the program nor
        Octave has (so the program stops there)."""
        from .builtins import knows_function
        e = st.expr if isinstance(st, (A.ExprStmt, A.Assign)) else None
        if isinstance(e, (A.Index, A.Field)) and self.undefined_package(e) is not None:
            return True                 # netcdf.open(...) without the package
        if not isinstance(e, (A.Index, A.Id)):
            return False
        name = e.base.name if isinstance(e, A.Index) and isinstance(e.base, A.Id) \
            else getattr(e, "name", None)
        if name is None or name in self.functions or self.lookup_var(name)[0] is not None:
            return False
        if name.startswith("o2f_") or self.is_statement_builtin(name):
            return False                # internal or handled by the translator
        return not knows_function(name)

    def undefined_call_in(self, st):
        """The name of a function st calls that neither the program nor Octave has."""
        from .builtins import knows_function
        e = st.expr if isinstance(st, (A.ExprStmt, A.Assign)) else None
        if e is None:
            return None
        for n in walk_nodes(e):
            if isinstance(n, A.Index) and isinstance(n.base, A.Id):
                name = n.base.name
                if name in self.functions or self.lookup_var(name)[0] is not None \
                        or name.startswith("o2f_") or self.is_statement_builtin(name):
                    continue
                if not knows_function(name):
                    return name
        return None

    def stmt(self, st):
        self.current_line = getattr(st, "line", 0)
        self.pre = []
        tc = getattr(self, "try_stack", None)
        if tc and tc[-1]["scope"] is self.scope and isinstance(st, (A.Assign, A.ExprStmt)):
            bad = self.undefined_call_in(st)
            if bad is not None:
                # Octave fails here, and the catch block runs
                ctx = tc[-1]
                self.emit(f"{self.scope.fname(ctx['msg'])} = {fortran_string(repr(bad) + ' undefined')}")
                self.emit(f"{self.scope.fname(ctx['id'])} = \"Octave:undefined-function\"")
                self.emit(f"{self.scope.fname(ctx['flag'])} = .true.")
                self.emit(f"exit {ctx['label']}")
                return
        try:
            if isinstance(st, A.Assign) and isinstance(st.expr, A.Index) \
                    and isinstance(st.expr.base, A.Id) and st.expr.base.name in ("getframe", "im2frame") \
                    and st.expr.base.name not in self.functions:
                # a movie frame: only used for drawing and video, which are not translated
                self.emit(f"! {st.expr.base.name}(...) omitted")
            elif isinstance(st, A.Assign):
                self.stmt_assign(st)
            elif isinstance(st, A.ExprStmt):
                self.stmt_expr(st)
            elif isinstance(st, A.If):
                self.stmt_if(st)
            elif isinstance(st, A.For):
                self.stmt_for(st)
            elif isinstance(st, A.While):
                self.stmt_while(st)
            elif isinstance(st, A.DoUntil):
                self.stmt_do_until(st)
            elif isinstance(st, A.Switch):
                self.stmt_switch(st)
            elif isinstance(st, A.Break):
                self.emit("exit")
            elif isinstance(st, A.Continue):
                self.emit("cycle")
            elif isinstance(st, A.Return):
                self.unset_output_check(st)
                for o, rn in getattr(self.scope, "global_outputs", {}).items():
                    self.emit(f"{rn} = {self.scope.fname(o)}")
                self.emit("stop" if self.scope.kind == "main" else "return")
            elif isinstance(st, A.Command):
                self.stmt_command(st)
            elif isinstance(st, A.Global):
                self.stmt_global(st)
            elif isinstance(st, A.TryCatch):
                self.stmt_try(st)
            else:
                raise TranslateError(f"unsupported statement {type(st).__name__}", st.line)
        except TranslateError as exc:
            if not exc.line and self.current_line:
                exc2 = TranslateError(str(exc), self.current_line)
            else:
                exc2 = exc
            if not getattr(exc2, "where", False) and self.scope.kind == "func":
                # name the function, since its file and line numbers are its own
                fname = self.scope.name.split("#")[0]
                exc2 = TranslateError(f"{exc2} (in function {fname})")
                exc2.line = self.current_line
                exc2.where = True
            if exc2 is exc:
                raise
            raise exc2 from None

    def unset_output_check(self, st: A.Return):
        """Octave fails when a function returns with an output the caller asked for unset."""
        sc = self.scope
        spec = getattr(sc, "spec", None)
        if sc.kind != "func" or spec is None or spec.nargout is None:
            return
        cache = getattr(self, "_unset_cache", None)
        if cache is None:
            cache = self._unset_cache = {}
        f = spec.func
        if id(f) not in cache:
            cache[id(f)] = (f, unset_at_returns(f))
        left, never = cache[id(f)][1].get(id(st), (set(), set()))
        for o in f.outputs[:spec.nargout]:
            if o in never:
                self.emit(f'call error_stop("\'{o}\' undefined")')
                return
            t = sc.vars.get(o)
            if o in left and t is not None and t.known and (t.rank > 0 or t.base == "char" and t != CHAR1) \
                    and o not in sc.params:
                self.emit(f'if (.not. allocated({sc.fname(o)})) '
                          f'call error_stop("\'{o}\' undefined")')

    def stmt_global(self, st: A.Global):
        sc = self.scope
        if st.kind == "global":
            for n in st.names:
                sc.globals.add(n)
                fn = self.gscope.fname(n)
                sc.fnames[n] = fn
                sc.reserve(fn)
                if n in self.gscope.vars:
                    sc.vars[n] = self.gscope.vars[n]
                init = st.inits.get(n) if st.inits else None
                if init is not None:
                    self.assign_whole(n, init, st.line)
            return
        if sc.kind != "func":
            raise TranslateError("persistent variables are allowed only in functions", st.line)
        for n in st.names:
            init = st.inits.get(n) if st.inits else None
            if init is not None:
                if not (isinstance(init, A.Num) or (isinstance(init, A.UnOp) and isinstance(init.operand, A.Num))):
                    raise TranslateError("a persistent variable can only be initialized with a "
                                         "number", st.line)
                self.set_var(sc, n, self.expr(init).t, st.line)
            sc.persistents[n] = init
            sc.assigned.add(n)
            if n not in sc.fnames:
                # one variable for every specialization of the function: a module variable
                owner = sc.spec.func.name if sc.spec is not None else sc.name
                mangled = f"{owner}_{n}"
                sc.fnames[n] = mangled
                sc.taken.add(mangled.lower())
            sc.reserve(self.persistent_flag(n))

    def load_statement(self, fname: str, st):
        if fname.lower().endswith(".mat"):
            saved = self.saved_files.get(fname.lower())
            if saved and all(t.base in ("real", "int") and t.rank <= 2 for t in saved.values()):
                # a file in Octave's text format that the program itself saves: its
                # variables, of the types they had there
                self.flush_pre()
                fs = fortran_string(fname)
                for var, t in saved.items():
                    self.set_var(self.scope, var, t, st.line)
                    v = self.scope.fname(var)
                    fn = {0: "load_text_s", 1: "load_text_v", 2: "load_text_m"}[t.rank]
                    code = f'{fn}({fs}, "{var}")'
                    if t.base == "int":
                        code = f"nint({code})"
                    self.emit(f"{v} = {code}")
                return
            # Octave stops if the file is missing; reading one is not translated
            self.flush_pre()
            self.emit(f'call load_mat("{fname}")')
            self.stmt_stops = True
            return
        var = load_target(st)
        self.assign_whole(var, A.Index(base=A.Id(name="load"), args=[A.Str(value=fname)]),
                          st.line)

    def save_statement(self, words: list, fname_code: str = None):
        opts = [x for x in words if x.startswith("-")]
        rest = [x for x in words if not x.startswith("-")]
        if "-ascii" not in opts:
            # Octave's text format: each variable with its name, type and size
            if opts and any(o not in ("-text",) for o in opts):
                raise TranslateError(f"save {' '.join(opts)} is not supported")
            if not rest:
                raise TranslateError("save needs a file name")
            fname, names = rest[0], rest[1:]
            if not names:
                # the whole workspace: only standard output is compared, so the file is
                # not written (a warning says so)
                self.warn(f"save {fname} of the whole workspace is not translated: no file is written")
                self.emit(f"! save {fname} (the whole workspace) omitted")
                return
            fcode = fname_code if fname_code is not None else fortran_string(fname)
            items = []
            saved = {}
            for var in names:
                x = self.var_ex(var)
                if not x.t.known:
                    return
                saved[var] = x.t
                if x.t.base == "char" and x.t.rank == 0:
                    items.append(f'call save_text_str({fcode}, "{var}", {x.code})')
                    continue
                if x.t.base not in ("int", "real", "bool"):
                    raise TranslateError(f"save of {x.t.base} data is not supported")
                x = self.to_real(self.to_num(x))
                code = self.as_matrix(x)
                items.append(f'call save_text_mat({fcode}, "{var}", {code}, {".true." if x.t.rank == 0 else ".false."})')
            self.flush_pre()
            self.emit(f"call save_text_begin({fcode})")
            for it in items:
                self.emit(it)
            if fname_code is None:
                # what a load of this file elsewhere in the program defines
                key = fname.lower()
                old = self.saved_files.get(key)
                if old != saved:
                    self.saved_files[key] = saved if old is None else {}
                    self.mark_changed()
            return
        if len(rest) != 2:
            raise TranslateError("save -ascii is supported with one file and one variable")
        fname, var = rest
        x = self.var_ex(var)
        if not x.t.known:
            return
        x = self.to_real(self.to_num(x))
        code = f"col_mat({x.code})" if x.t.rank == 1 and x.t.orient == "col" else x.code
        if x.t.rank == 0:
            code = f"reshape([{code}], [1, 1])"
        fcode = fname_code if fname_code is not None else fortran_string(fname)
        self.flush_pre()
        self.emit(f"call save_ascii({fcode}, {code})")

    def line_flag(self, name: str) -> str:
        """Logical variable recording that fgetl/fgets into ``name`` read a line."""
        sc = self.scope
        flag = sc.line_vars.get(name)
        if flag is None:
            base = sc.fname(name).rstrip("_") + "_ok"
            flag = base
            k = 2
            while flag.lower() in sc.taken:
                flag = f"{base}{k}"
                k += 1
            sc.taken.add(flag.lower())
            sc.temps[flag] = BOOL
            sc.line_vars[name] = flag
        return flag

    def is_line_var(self, node) -> Optional[str]:
        if isinstance(node, A.Id) and node.name in self.scope.line_vars:
            return self.scope.line_vars[node.name]
        return None

    def persistent_flag(self, name: str) -> str:
        """Name of the flag recording that persistent variable ``name`` was set."""
        return self.scope.fname(name).rstrip("_") + "_set"

    def stmt_command(self, st: A.Command):
        w = st.words
        cmd = w[0]
        if cmd == "format":
            arg = "".join(x.lower() for x in w[1:]) or "short"
            if arg in ("long", "short"):
                self.emit(f"call format_{arg}()")
            elif arg in ("longe", "shorte"):
                self.emit(f"call format_{arg[:-1]}_e()")
            else:
                self.emit(f"! format {' '.join(w[1:])} (ignored)")
            return
        if cmd == "disp":
            self.emit(f"call disp({fortran_string(' '.join(w[1:]))})")
            return
        if cmd == "load":
            files = [x for x in w[1:] if not x.startswith("-")]
            if not files:
                raise TranslateError("load needs a file name")
            self.load_statement(files[0].strip("'\""), st)
            return
        if cmd == "save":
            self.save_statement([x.strip("'\"") for x in w[1:]])
            return
        if cmd not in NOOP_FUNCS and cmd not in COMMAND_WORDS_IGNORED:
            # command syntax: f a b is f('a', 'b')
            call = A.Index(base=A.Id(name=cmd, line=st.line),
                           args=[A.Str(value=x.strip("'\""), line=st.line) for x in w[1:]],
                           line=st.line)
            self.stmt_expr(A.ExprStmt(expr=call, printed=getattr(st, "printed", False),
                                      line=st.line))
            return
        self.emit(f"! {' '.join(w)}")

    # ------------------------------------------------------------ expression statements
    def stmt_expr(self, st: A.ExprStmt):
        e = st.expr
        if isinstance(e, A.Postfix) and isinstance(e.operand, A.Index) \
                and isinstance(e.operand.base, A.Id) and e.operand.base.name in ("fprintf", "printf") \
                and self.lookup_var(e.operand.base.name)[0] is None:
            # fprintf(...)' : the transpose of the byte count, which is not shown with ';'
            call = e.operand
            self.statement_builtin(call.base.name, call.args, False)
            if st.printed:
                fmt_args = call.args[1:] if call.base.name == "fprintf" and len(call.args) > 1 \
                    and not isinstance(call.args[0], A.Str) else call.args
                n = self.builtin("sprintf", fmt_args)
                self.emit_show("ans", Ex(f"len({n.code})", INT))
            return
        if isinstance(e, A.Num) and not st.printed:
            return          # e.g. the "1;" that marks a script file with functions
        # calls whose result is not used
        name = None
        args: list = []
        if isinstance(e, A.Index) and isinstance(e.base, A.Id):
            name, args = e.base.name, e.args
        elif isinstance(e, A.Id):
            name = e.name
        if name == "load" and load_target(st) and self.lookup_var("load")[0] is None:
            self.load_statement(args[0].value, st)
            return
        if name is not None and self.lookup_var(name)[0] is None:
            if name in self.functions:
                f = self.functions[name]
                if not f.outputs or not st.printed or output_never_set(f):
                    if True:
                        code = self.call_user(name, args, nargout=0, statement=True)
                        if code != "! ?" or not f.outputs:
                            self.flush_pre()
                            self.emit(code)
                            return
            elif self.is_statement_builtin(name):
                self.statement_builtin(name, args, st.printed)
                return
        if isinstance(e, A.Id):
            sc, t = self.lookup_var(e.name)
            if sc is not None and t.base != "func":
                if st.printed:
                    self.emit_show(e.name, self.var_ex(e.name))
                return
        try:
            ex = self.expr(e)
            if "undefined_function(" in ex.code and self.mode == "emit":
                # a call of an undefined function as a statement: fail where Octave does
                self.flush_pre()
                self.emit(f"call error_stop(\"'{name or 'function'}' undefined\")")
                return
        except TranslateError as exc:
            if name is None or str(exc) != f"unsupported function '{name}'" \
                    or self.lookup_var(name)[0] is not None:
                raise
            # like Octave, fail only if the statement is reached
            if self.mode == "emit":
                self.warn(f"'{name}' is undefined: the statement stops "
                          "the program if it is reached")
                self.flush_pre()
                self.emit(f'call error_stop("\'{name}\' undefined")')
            return
        if not ex.t.known:
            return
        if ex.t.base == "func":
            return
        moves = any(isinstance(n, A.Index) and isinstance(n.base, A.Id)
                    and n.base.name in FILE_POSITION_CALLS and self.lookup_var(n.base.name)[0] is None
                    for n in walk_nodes(e))
        if not self.ans_is_read() and not self.has_user_call(e) and not moves:
            # the value is only displayed: no need for an 'ans' variable
            if st.printed and isinstance(e, A.Index) and isinstance(e.base, A.Id) \
                    and e.base.name == "sum" and len(e.args) == 1 and isinstance(e.args[0], A.Id) \
                    and e.args[0].name in self.scope.sparse_denied \
                    and ex.t.base in ("real", "int") and ex.t.rank == 1:
                # sum of a matrix that is sparse in Octave (here a full one): a sparse row
                ex = Ex(f"sp_from_full(reshape(real({ex.code}, dp), [1, size({ex.code})]))", SPARSE)
            if st.printed:
                self.flush_pre()
                self.emit_show("ans", ex, is_range=ex.rinc is not None)
            return
        if not self.ans_is_read() and not st.printed:
            # a function called for its effects: its value goes to a temporary of its
            # own type ('ans' may hold values of other shapes elsewhere)
            tmp = self.temp_for(ex.t)
            self.flush_pre()
            self.emit(f"{tmp} = {ex.code}")
            return
        self.set_var(self.scope, "ans", ex.t)
        self.scope.uses_ans = True
        tgt = self.scope.vars.get("ans", ex.t)
        self.flush_pre()
        self.emit(f"{self.scope.fname('ans')} = {self.convert(ex, tgt)}")
        if st.printed:
            self.emit_show("ans", self.var_ex("ans"))

    def ans_is_read(self) -> bool:
        sc = self.scope
        if not hasattr(sc, "_ans_read"):
            body = self.program.body if sc.kind == "main" else (sc.spec.func.body if sc.spec else [])
            sc._ans_read = any(isinstance(n, A.Id) and n.name == "ans" for n in walk_nodes(body))
        return sc._ans_read

    def has_user_call(self, e) -> bool:
        for n in walk_nodes(e):
            if isinstance(n, (A.Index, A.Id)):
                nm = n.base.name if isinstance(n, A.Index) and isinstance(n.base, A.Id) else (
                    n.name if isinstance(n, A.Id) else None)
                if nm in self.functions and self.lookup_var(nm)[0] is None:
                    return True
        return False

    def emit_show(self, name: str, ex: Ex, is_range: bool = False):
        if ex.t.base == "func" and ex.t.target in self.anon_nodes:
            node = self.anon_nodes[ex.t.target][0]
            hname = getattr(node, "handle_name", None)
            if hname is not None:
                label = getattr(self.program, "aliases", {}).get(name, name)
                self.emit(f'call put_line("{label} = @{hname}")')
            return
        if not ex.t.known or ex.t.base == "func":
            return
        if name in self.scope.line_vars and ex.t.base == "char":
            self.emit(f'call show_line("{name}", {ex.code}, {self.scope.line_vars[name]})')
            return
        col = ", col=.true." if ex.t.rank == 1 and ex.t.orient == "col" else ""
        if (is_range or ex.rinc is not None) and ex.t.base == "real" and ex.t.rank == 1:
            col += ", range=.true."
        label = getattr(self.program, "aliases", {}).get(name, name)
        self.emit(f'call show("{label}", {ex.code}{col})')

    # ------------------------------------------------------------ assignment
    def stmt_assign(self, st: A.Assign):
        if len(st.targets) > 1:
            self.stmt_multi_assign(st)
            return
        tgt = st.targets[0]
        rhs = st.expr
        if st.op != "=":
            op = {"+=": "+", "-=": "-", "*=": "*", "/=": "/", "^=": "^"}[st.op]
            rhs = A.BinOp(op=op, left=tgt, right=rhs, line=st.line)
        if isinstance(tgt, A.Tilde):
            return
        if isinstance(tgt, A.Id):
            if isinstance(rhs, A.Index) and isinstance(rhs.base, A.Id) \
                    and rhs.base.name == "input" and len(rhs.args) == 1 \
                    and self.lookup_var("input")[0] is None:
                # x = input(prompt) for a variable that holds text (a file name not
                # given): read the reply as text
                _, xt = self.lookup_var(tgt.name)
                texty = xt is not None and xt.known and xt.base == "char"
                if not texty and self.scope is not None and self.scope.spec is not None:
                    # or another assignment gives it text (a literal or a text argument)
                    ptypes = self.scope.param_types
                    for n in walk_nodes(self.scope.spec.func.body):
                        if isinstance(n, A.Assign) and len(n.targets) == 1 \
                                and isinstance(n.targets[0], A.Id) \
                                and n.targets[0].name == tgt.name and (
                                    isinstance(n.expr, A.Str) or
                                    isinstance(n.expr, A.Id) and n.expr.name in ptypes
                                    and ptypes[n.expr.name].known
                                    and ptypes[n.expr.name].base == "char"):
                            texty = True
                            break
                if texty:
                    rhs = A.Index(rhs.base, list(rhs.args) + [A.Str("s", st.line)], st.line)
            # a single-output assignment from a multi-output user function
            if isinstance(rhs, (A.Index, A.Id)) and self.is_multi_output_call(rhs):
                self.stmt_multi_assign(A.Assign(targets=[tgt], expr=rhs, printed=st.printed,
                                                line=st.line))
                return
            self._weak = getattr(st, "weak", False)
            try:
                self.assign_whole(tgt.name, rhs, st.line)
            finally:
                self._weak = False
        elif isinstance(tgt, A.Index) and isinstance(tgt.base, A.Id) and not self.needs_path(tgt, rhs):
            self.assign_indexed(tgt, rhs, st.line)
        else:
            self.assign_path(tgt, rhs, st.line, st.printed)
        if st.printed:
            b = tgt
            while isinstance(b, (A.Index, A.Field, A.CellIndex)):
                b = b.base
            if isinstance(b, A.Id):
                ex = self.var_ex(b.name)
                if (b is tgt and ex.t.base == "complex" and isinstance(rhs, A.Index)
                        and isinstance(rhs.base, A.Id) and rhs.base.name == "complex"):
                    # a value made by complex() keeps its zero imaginary part
                    ex = Ex(ex.code + ", narrow=.false.", ex.t)
                self.emit_show(b.name, ex)

    def needs_path(self, tgt: A.Index, rhs) -> bool:
        """x(i) = v that involves struct arrays or cell arrays."""
        _, t = self.lookup_var(tgt.base.name)
        if t is not None and t.base in ("struct", "cell"):
            return True
        if isinstance(rhs, A.Cell):
            return True
        if isinstance(rhs, A.Index) and isinstance(rhs.base, A.Id) and rhs.base.name == "struct":
            return True
        if isinstance(rhs, A.Id):
            _, rt = self.lookup_var(rhs.name)
            return rt is not None and rt.base in ("struct", "cell")
        return False

    def is_multi_output_call(self, e) -> bool:
        name = e.base.name if isinstance(e, A.Index) and isinstance(e.base, A.Id) else (
            e.name if isinstance(e, A.Id) else None)
        if name is None or self.lookup_var(name)[0] is not None:
            return False
        f = self.functions.get(name)
        return f is not None and len(f.outputs) > 1

    def var_ex(self, name: str) -> Ex:
        sc, t = self.lookup_var(name)
        if sc is None:
            raise TranslateError(f"undefined variable '{name}'")
        return Ex(sc.fname(name), t, rinc=self.range_var_inc(name, sc, t))

    def range_var_inc(self, name: str, sc, t: T) -> Optional[str]:
        """Code for the increment of a variable that holds a range, else None."""
        if sc is not self.scope or name not in sc.range_vars or t.rank != 1 \
                or t.base not in ("int", "real"):
            return None
        incs = sc.range_incs.get(name, set())
        if not incs or None in incs:
            return None
        if len(incs) == 1 and isinstance(next(iter(incs)), float):
            v = next(iter(incs))
            code = str(int(abs(v))) if t.base == "int" else real_literal(repr(abs(v)))
            return code if v >= 0 else f"(-{code})"
        if t.base == "int":
            return f"range_step({sc.fname(name)})"
        if name not in sc.range_operands or self.mode != "emit":
            return "range_inc"
        if name not in sc.range_inc_temps:
            sc.range_inc_temps[name] = sc.new_temp(f"{sc.fname(name)}_inc", REAL)
        return sc.range_inc_temps[name]

    def note_range(self, scope, name: str, ex: Ex):
        """Record the increment of a range assigned to a variable, and keep it at run time
        if the variable needs it."""
        if scope is not self.scope or name not in scope.range_vars:
            return
        v = None
        if ex.rinc is not None:
            v = literal_value(ex.rinc)
            if v is None:
                v = "?"
        seen = scope.range_incs.setdefault(name, set())
        if v not in seen:
            seen.add(v)
            self.mark_changed()
        if self.mode == "emit" and ex.rinc is not None and name in scope.range_operands:
            inc = self.range_var_inc(name, scope, self.canon(scope.vars.get(name, UNKNOWN)))
            if inc is not None and inc == scope.range_inc_temps.get(name):
                v = literal_value(ex.rinc)
                code = ex.rinc if v is None else real_literal(repr(v)) if v >= 0 \
                    else f"-{real_literal(repr(-v))}"
                self.emit(f"{inc} = {code}")

    def range_op(self, e: A.BinOp, l: Ex, r: Ex) -> Optional[Ex]:
        """r + x, r - x, x - r or r * x of a range r and a real scalar x: Octave keeps a
        range with the changed first element and increment, and computes its elements from
        these (the last one is that of r, changed)."""
        op = e.op
        if (l.rinc is None) == (r.rinc is None):
            return None
        a, x, xn = (l, r, e.right) if l.rinc is not None else (r, l, e.left)
        if a.t.rank != 1 or a.t.base not in ("int", "real") or x.t.rank != 0 \
                or x.t.base not in ("int", "real", "bool"):
            return None
        x = self.to_num(x)
        mul = op in ("*", ".*")
        neg = op == "-" and a is r
        real = "real" in (a.t.base, x.t.base)
        inc = f"(-{a.rinc})" if neg else a.rinc
        v = literal_value(a.rinc)
        if real and a.t.base == "int":
            inc = f"real({inc}, dp)" if v is None else real_literal(repr(abs(v)))
            if v is not None and (v < 0) != neg:
                inc = f"(-{inc})"
        if mul:
            xr = self.to_real(x) if real else x
            if not self.repeatable(xn):
                inc = None
            elif v == 1:
                inc = xr.code if xr.prec == P_ATOM and not xr.neg else f"({xr.code})"
            else:
                inc = f"({inc} * {paren(xr, P_MUL + 1, right=True)})"
        if not real:
            # integers: exact either way
            if mul:
                code, prec = f"{paren(l, P_MUL)} * {paren(r, P_MUL + 1, right=True)}", P_MUL
            else:
                code = f"{paren(l, P_ADD)} {op} {paren(r, P_ADD + (1 if op == '-' else 0), right=True)}"
                prec = P_ADD
            return Ex(code, a.t, prec, neg=l.neg and not mul, rinc=inc)
        args = [f"-{paren(a, P_MUL)}" if neg else a.code]
        if a.t.base == "real":
            args.append(f"-{a.rinc}" if neg else a.rinc)
        xc = self.to_real(x)
        args.append(f"-{paren(xc, P_MUL)}" if op == "-" and not neg else xc.code)
        return Ex(f"{'range_mul' if mul else 'range_add'}({', '.join(args)})",
                  T("real", 1, a.t.orient), rinc=inc)

    def repeatable(self, e) -> bool:
        """e may be evaluated twice: no calls but those of a few intrinsic functions."""
        for n in walk_nodes([e]):
            if isinstance(n, (A.AnonFunc, A.FuncHandle, A.CellIndex)):
                return False
            if isinstance(n, A.Id) and self.lookup_var(n.name)[0] is None \
                    and n.name not in self.CONSTANTS \
                    and n.name not in ("sqrt", "sin", "cos", "exp", "log", "abs", "floor",
                                       "numel", "length", "size"):
                return False
        return True

    def note_bool(self, scope, name: str, rhs):
        """Record whether a variable is only ever assigned one literal true/false."""
        val = rhs.name if isinstance(rhs, A.Id) and rhs.name in ("true", "false") else "other"
        seen = scope.bool_lits.setdefault(name, set())
        if val not in seen:
            seen.add(val)
            self.mark_changed()

    def assign_whole(self, name: str, rhs, line: int):
        scope = self.owner_scope(name)
        self.note_bool(scope, name, rhs)
        if name in scope.params:
            scope.modified_params.add(name)
        if isinstance(rhs, (A.AnonFunc, A.FuncHandle)):
            uid = self.register_handle(rhs)
            self.set_var(scope, name, T("func", target=uid), line)
            return
        if isinstance(rhs, A.Index) and isinstance(rhs.base, A.Id) \
                and rhs.base.name in ("fgetl", "fgets") and self.lookup_var(rhs.base.name)[0] is None:
            if len(rhs.args) != 1:
                raise TranslateError(f"{rhs.base.name} with a length argument is not supported")
            fid = self.to_int(self.expr(rhs.args[0]))
            self.set_var(scope, name, CHAR, line)
            flag = self.line_flag(name)
            self.flush_pre()
            self.emit(f"{scope.fname(name)} = {rhs.base.name}({fid.code}, {flag})")
            return
        if isinstance(rhs, A.Matrix) and not rhs.rows:
            # x = []
            self.set_var(scope, name, EMPTY, line)
            t = scope.vars.get(name, EMPTY)
            if t.base == "empty" and scope.kind == "func" and name in scope.outputs:
                t = T("real", 1, "row")     # an empty result is returned as a vector
            if self.mode == "emit":
                self.emit(f"{scope.fname(name)} = {self.empty_value(t)}")
            return
        cur = scope.vars.get(name, UNKNOWN)
        if cur.known and cur.rank == 1:
            # x is a vector: row op column there is element-wise (1-element vectors)
            self._vector_ctx = arith_chain(rhs)
        self.sparse_ok(rhs)
        try:
            ex = self.expr(rhs)
        finally:
            self._vector_ctx = set()
        if not ex.t.known:
            return
        if ex.t.base == "func":
            self.set_var(scope, name, ex.t, line)
            return
        if self._weak:
            # a copy inserted before a return: it takes the type the variable gets from
            # its other assignments ([] still makes it an array)
            if ex.t.base == "empty":
                self.set_var(scope, name, EMPTY, line)
            elif self.canon(scope.vars.get(name, UNKNOWN)).base == "empty":
                # its other assignments are only []: the copy gives it its type
                self.set_var(scope, name, ex.t, line)
            elif ex.t.base == "struct" and self.canon(scope.vars.get(name, UNKNOWN)).base == "struct":
                # one struct type for both (the same fields)
                self.set_var(scope, name, ex.t, line)
            elif not self.canon(scope.vars.get(name, UNKNOWN)).known:
                # nothing else gives it a type (its other value comes from a recursive
                # call that returns it): the copy does
                self.set_var(scope, name, ex.t, line)
            cur = self.canon(scope.vars.get(name, UNKNOWN))
            if not cur.known or self.mode != "emit":
                return
            self.flush_pre()
            if ex.t.base == "empty":
                self.emit(f"{scope.fname(name)} = {self.empty_value(cur)}")
            elif cur.rank == 1 and ex.t.rank == 1:
                self.emit(f"{scope.fname(name)} = {ex.code}")
            elif cur.rank == 2 and ex.t.rank == 1:
                orient = ex.t.orient or "row"
                shape = f"[1, size({ex.code})]" if orient == "row" else f"[size({ex.code}), 1]"
                self.emit(f"{scope.fname(name)} = reshape({ex.code}, {shape})")
            else:
                self.emit(f"{scope.fname(name)} = {self.convert(ex, cur)}")
            return
        if self._weak and ex.t.rank == 1:
            # a copy inserted before a return: it takes the variable's orientation
            cur = scope.vars.get(name, UNKNOWN)
            if not cur.known:
                return
            if cur.rank == 1:
                ex = Ex(ex.code, T(ex.t.base, 1, cur.orient, ex.t.target, ex.t.item), ex.prec)
        self.set_var(scope, name, ex.t, line)
        t = self.canon(scope.vars[name])
        if t.rank in (1, 2) and ex.t.rank == 0 and name not in scope.scalar_promoted:
            scope.scalar_promoted.add(name)
            self.mark_changed()
        self.flush_pre()
        if scope is self.gscope and isinstance(rhs, A.Index) and isinstance(rhs.base, A.Id) \
                and rhs.base.name in self.functions and ex.t.rank > 0:
            # a global given a function's result: the function may change the global
            # itself, so the result goes through a temporary
            tmp = self.temp_for(ex.t)
            self.emit(f"{tmp} = {ex.code}")
            ex = Ex(tmp, ex.t)
        if t == CHARMAT and "char_vcat(" in ex.code:
            # gfortran's reallocation can lose rows when the row length changes
            self.emit(f"call set_charmat({scope.fname(name)}, {self.convert(ex, t)})")
        elif t == CHARMAT and ex.t.rank == 0 and ex.t.base == "char":
            # one string into a character matrix: assigning a scalar to an unallocated
            # array is invalid (it can hang an optimized program), so as a one-row array
            self.emit(f"call set_charmat({scope.fname(name)}, [character(len=len({ex.code})) :: {ex.code}])")
        else:
            self.emit(f"{scope.fname(name)} = {self.convert(ex, t)}")
        self.note_range(scope, name, ex)
        if name in self.scope.persistents:
            self.emit(f"{self.persistent_flag(name)} = .true.")

    def empty_value(self, t: T) -> str:
        if t.base == "char":
            # a character matrix (an array of rows) as no rows: a scalar assigned to
            # an unallocated array is invalid
            return "[character(len=0) ::]" if t.rank >= 1 else '""'
        if t.base == "cell":
            return "[cell_t ::]"
        if t.base == "struct":
            raise TranslateError("assigning [] to a struct")
        ft = self.ftype_scalar(t.base if t.base != "empty" else "real")
        if t.rank == 3:
            return f"reshape([{ft} ::], [0, 0, 0])"
        if t.rank == 2 or t.base == "empty":
            return f"reshape([{ft} ::], [0, 0])"
        return f"[{ft} ::]"

    def ftype_scalar(self, base: str) -> str:
        return {"int": "integer", "real": "real(dp)", "bool": "logical",
                "complex": "complex(dp)"}.get(base, "real(dp)")

    # ------------------------------------------------------------ conversions
    def convert(self, ex: Ex, target: T) -> str:
        """Code for ``ex`` converted so it can be assigned to a ``target`` variable."""
        if target.base == "sparse":
            if ex.t.base == "sparse":
                return ex.code
            return f"sp_from_full({self.as_matrix(self.to_real(self.to_num(ex)))})"
        if ex.t.base == "sparse" and target.base != "sparse":
            ex = Ex(f"sp_full({ex.code})", T("real", 2))
        t = ex.t
        code = ex.code
        if target.base == "char" and target.rank == 2 and t.base == "char" and t.rank == 0:
            return f"[character(len=len({code})) :: {code}]"     # one row
        if target.base in ("char", "struct", "cell"):
            return code
        e2 = ex
        if target.base in ("int", "real", "complex") and t.base == "char":
            e2 = ex = self.to_num(ex)
            t = ex.t
        if target.base == "complex" and t.base == "bool":
            e2 = self.to_num(ex)
        if target.base in ("int", "real") and t.base == "bool":
            e2 = self.to_num(ex)
        elif target.base == "bool" and t.base in ("int", "real"):
            e2 = Ex(f"{paren(ex, P_REL)} /= 0", T("bool", t.rank, t.orient), P_REL)
        elif target.base == "int" and t.base == "real":
            e2 = Ex(f"nint({ex.code})", T("int", t.rank, t.orient))
        elif target.base in ("real", "complex") and ex.as_real is not None:
            e2 = Ex(ex.as_real, T("real", t.rank, t.orient))
        code = e2.code
        if target.rank == t.rank:
            return code
        if target.rank == 1 and t.rank == 0:
            return f"[{code}]"
        if target.rank == 2 and t.rank == 0:
            return f"reshape([{code}], [1, 1])"
        if target.rank == 2 and t.rank == 1:
            if getattr(ex, "flex", False) and code is ex.code and t.base == "real" \
                    and code.startswith("get_linear(") and code.endswith(")"):
                # v(idx) of a matrix variable: a v that is one row or one column at run
                # time keeps its orientation (else the index's shape)
                col = ".true." if t.orient == "col" else ".false."
                return f"get_linear_vec({code[len('get_linear('):-1]}, {col})"
            if t.orient == "col":
                return f"col_mat({code})"
            return f"row_mat({code})"
        if target.rank == 1 and t.rank == 2:
            return f"reshape({code}, [size({code})])"
        if target.rank == 3 and t.rank == 2:
            # a matrix stored in a 3-D array: one page
            return f"reshape({code}, [size({code}, 1), size({code}, 2), 1])"
        if target.rank == 3 and t.rank == 1:
            if t.orient == "col":
                return f"reshape({code}, [size({code}), 1, 1])"
            return f"reshape({code}, [1, size({code}), 1])"
        if target.rank == 3 and t.rank == 0:
            return f"reshape([{code}], [1, 1, 1])"
        if target.rank == 0 and t.rank >= 1:
            # a 1x1 array result assigned to a scalar
            return f"sum({code})" if t.base != "bool" else f"any({code})"
        return code

    def to_complex(self, ex: Ex) -> Ex:
        t = ex.t
        if t.base == "complex" or not t.known:
            return ex
        if t.base == "int" and ex.neg and re.fullmatch(r"-\d+", ex.code):
            return Ex(f"(-{real_literal(ex.code[1:])}, 0.0_dp)", COMPLEX)
        if t.base == "int" and ex.lit is None:
            return Ex(f"cmplx({ex.code}, kind=dp)", T("complex", t.rank, t.orient))
        r = self.to_real(ex)
        if r.prec == P_ATOM and r.code.endswith("_dp") and not r.code.startswith("("):
            return Ex(f"({r.code}, 0.0_dp)", COMPLEX)
        if re.fullmatch(r"-[0-9.e-]+_dp", r.code):
            return Ex(f"({r.code}, 0.0_dp)", COMPLEX)
        return Ex(f"cmplx({r.code}, kind=dp)", T("complex", t.rank, t.orient))

    def to_real(self, ex: Ex) -> Ex:
        t = ex.t
        if t.base == "real" or not t.known:
            return ex
        if t.base == "complex":
            raise TranslateError("a complex value is used where a real value is needed "
                                 "(use real(), imag() or abs())")
        if t.base == "int":
            if ex.as_real is not None:
                return Ex(ex.as_real, T("real", t.rank, t.orient))
            if ex.lit is not None:
                return Ex(real_literal(ex.lit), REAL, P_ATOM, lit=None)
            if ex.neg and ex.code.startswith("-") and re.fullmatch(r"-\d+", ex.code):
                return Ex(f"-{real_literal(ex.code[1:])}", REAL, P_ADD, neg=True)
            return Ex(f"real({ex.code}, dp)", T("real", t.rank, t.orient))
        if t.base == "bool":
            return Ex(f"merge(1.0_dp, 0.0_dp, {ex.code})", T("real", t.rank, t.orient))
        if t.base == "empty":
            return Ex("[real(dp) ::]", vec("real"))
        raise TranslateError(f"expected a numeric value, got {t.base}")

    def to_num(self, ex: Ex) -> Ex:
        if ex.t.base == "bool":
            return Ex(f"merge(1, 0, {ex.code})", T("int", ex.t.rank, ex.t.orient))
        if ex.t.base == "char":
            # character codes: a number for one character, else a row vector
            if ex.t == CHAR1:
                return Ex(f"iachar({ex.code})", INT)
            return Ex(f"char_codes({ex.code})", vec("int", "row"))
        if ex.t.base == "empty":
            return Ex("[real(dp) ::]", vec("real"))
        return ex

    def to_base(self, ex: Ex, base: str) -> Ex:
        if base == "complex":
            return self.to_complex(ex)
        if base == "real":
            return self.to_real(ex)
        if base == "int":
            if ex.t.base == "bool":
                return self.to_num(ex)
            if ex.t.base == "real":
                return Ex(f"nint({ex.code})", T("int", ex.t.rank, ex.t.orient))
            return ex
        if base == "bool":
            return self.to_bool(ex)
        return ex

    def to_int(self, ex: Ex) -> Ex:
        """Subscript or count: integer-valued expression."""
        if ex.t.base == "int":
            return ex
        if ex.t.base == "real":
            return Ex(f"int({ex.code})", T("int", ex.t.rank, ex.t.orient))
        if ex.t.base == "bool":
            return self.to_num(ex)
        if not ex.t.known:
            return ex
        if ex.t.base == "complex":
            raise TranslateError("a complex value is used as an index or count")
        raise TranslateError("expected an integer value")

    def to_bool(self, ex: Ex) -> Ex:
        if ex.t.base == "bool" or not ex.t.known:
            return ex
        if ex.t.base in ("int", "real", "complex"):
            zero = "0" if ex.t.base == "int" else "0.0_dp"
            return Ex(f"{paren(ex, P_ADD)} /= {zero}", T("bool", ex.t.rank, ex.t.orient), P_REL)
        raise TranslateError(f"expected a logical value, got {ex.t.base}")

    def short_circuit_cond(self, e):
        """In an if or while condition Octave short-circuits & and | whose left side
        is a scalar: the same as && and ||."""
        if isinstance(e, A.BinOp) and e.op in ("&", "|"):
            left = self.short_circuit_cond(e.left)
            saved = self.pre
            self.pre = []
            try:
                lt = self.expr(left).t
            except TranslateError:
                lt = UNKNOWN
            finally:
                self.pre = saved
            if lt.known and lt.rank == 0:
                return A.BinOp("&&" if e.op == "&" else "||", left,
                               self.short_circuit_cond(e.right), e.line)
        return e

    def cond(self, e) -> str:
        e = self.short_circuit_cond(e)
        ex = self.expr(e)
        if not ex.t.known:
            return ".true."
        if ex.t.base == "char":
            return f"len({ex.code}) > 0"
        b = self.to_bool(ex)
        if ex.t.rank == 0:
            return b.code
        # Octave: true when not empty and all true
        return f"is_true({b.code})"

    # ------------------------------------------------------------ indexed assignment
    def assign_indexed(self, tgt: A.Index, rhs, line: int):
        self.note_bool(self.owner_scope(tgt.base.name), tgt.base.name, None)
        if len(tgt.args) > 2:
            tgt = A.Index(base=tgt.base, args=trailing_ones_dropped(tgt.args), line=tgt.line)
        scope = self.owner_scope(tgt.base.name)
        name = tgt.base.name
        if name in scope.params:
            scope.modified_params.add(name)
        if self.lookup_var(name)[0] is None:
            raise TranslateError(f"'{name}' is not a variable")
        if scope.kind == "anon":
            raise TranslateError("assignment inside an anonymous function")
        nargs = len(tgt.args)
        t3 = self.canon(scope.vars.get(name, UNKNOWN))
        if nargs == 2 and t3.rank == 3 and t3.base == "real" \
                and isinstance(tgt.args[1], (A.Id, A.Index, A.UnOp, A.BinOp)):
            # a(i, M) = v with a logical matrix M over the folded dimensions 2 and 3
            m = self.expr(tgt.args[1])
            rv = self.expr(rhs) if m.t.known and m.t.base == "bool" and m.t.rank == 2 else None
            if rv is not None and rv.t.known and rv.t.rank == 0:
                v = scope.fname(name)
                self.end_ctx.append((v, t3, 0, 2))
                try:
                    c0, k0 = self.subscript(tgt.args[0])
                finally:
                    self.end_ctx.pop()
                ii = {"scalar": f"[{c0}]", "colon": f"colon(1, size({v}, 1))",
                      "mask": f"find({c0})"}.get(k0, range_to_vector(c0, k0) if k0 == "range" else c0)
                if self.mode == "emit":
                    self.flush_pre()
                    self.emit(f"call set3_fold({v}, {ii}, find(reshape({m.code}, [size({m.code})])), "
                              f"{self.to_real(rv).code})")
                return
        if nargs == 2 and self.canon(scope.vars.get(name, UNKNOWN)).rank == 3:
            # a(i, j) = v of a 3-D array: the first page (a trailing 1 was dropped)
            tgt = A.Index(base=tgt.base, args=list(tgt.args) + [A.Num("1")], line=tgt.line)
            nargs = 3
        if nargs == 3:
            return self.assign3(scope, name, tgt, rhs, line)
        if nargs > 2:
            raise TranslateError("arrays with more than two dimensions are not supported", line)
        old = scope.vars.get(name, UNKNOWN)
        if self.canon(old).base == "sparse":
            # a(i, j) = x of a sparse matrix; any other form: a full matrix
            if nargs == 2 and not any(isinstance(n, (A.Colon, A.Range, A.End))
                                      for n in walk_nodes(tgt.args)) \
                    and not (isinstance(rhs, A.Matrix) and not rhs.rows):
                i, j = (self.expr(a) for a in tgt.args)
                num = ("int", "real", "bool")
                add = isinstance(rhs, A.BinOp) and rhs.op == "+" and isinstance(rhs.left, A.Index) \
                    and rhs.left.base == tgt.base and rhs.left.args == tgt.args
                x = self.expr(rhs.right if add else rhs)
                if all(v.t.known and v.t.rank == 0 and v.t.base in num for v in (i, j, x)):
                    if self.mode == "emit":
                        self.flush_pre()
                        fn = "sp_add_to" if add else "sp_set"
                        self.emit(f"call {fn}({scope.fname(name)}, {self.to_int(i).code}, "
                                  f"{self.to_int(j).code}, {self.to_real(self.to_num(x)).code})")
                    return
                if not all(v.t.known for v in (i, j, x)):
                    return
            self.deny_sparse(scope, name)
            return
        # a(:) = [] or a(idx) = [] deletes elements
        if isinstance(rhs, A.Matrix) and not rhs.rows:
            self.delete_elements(name, tgt, line)
            return
        if old.known and old.rank == 0 and old.base in ("int", "real", "bool") and nargs == 2 \
                and name not in scope.grow_vars \
                and all(isinstance(a, A.Id) and (self.lookup_var(a.name)[1] or UNKNOWN).rank == 0
                        and (self.lookup_var(a.name)[1] or UNKNOWN).known for a in tgt.args):
            # x(i, j) = v with x a scalar (made as zeros(size(y)) for a scalar y, say):
            # x stays a scalar; i and j must be 1
            ex = self.expr(rhs)
            if not ex.t.known:
                return
            if ex.t.rank == 0 and ex.t.base in ("int", "real", "bool"):
                self.set_var(scope, name, T(ex.t.base), line)
                t = self.canon(scope.vars[name])
                if t.rank == 0:
                    if self.mode == "emit":
                        v = scope.fname(name)
                        i0, j0 = (self.to_int(self.expr(a)).code for a in tgt.args)
                        self.flush_pre()
                        self.emit(f'if ({i0} /= 1 .or. {j0} /= 1) call error_stop("index out of '
                                  f'bound; value out of bound 1")')
                        self.emit(f"{v} = {self.convert(ex, t)}")
                    return
        if old.known and old.rank == 0 and old.base in ("int", "real", "bool") and nargs == 1 \
                and isinstance(tgt.args[0], A.Id) and name not in scope.grow_vars:
            # x(i) = v with x a scalar and i an index vector (from find, say): x stays a
            # scalar, set when i holds 1
            it = self.lookup_var(tgt.args[0].name)[1]
            if it is not None and it.known and it.rank == 1 and it.base in ("int", "real"):
                ex = self.expr(rhs)
                if not ex.t.known:
                    return
                if ex.t.rank == 0:
                    self.set_var(scope, name, T(ex.t.base) if ex.t.base != old.base else old, line)
                    t = self.canon(scope.vars[name])
                    if t.rank == 0 and self.mode == "emit":
                        v = scope.fname(name)
                        ic = self.to_int(self.expr(tgt.args[0])).code
                        self.flush_pre()
                        self.emit(f"if (any({ic} == 1)) {v} = {self.convert(ex, t)}")
                        self.emit(f'if (any({ic} > 1)) call error_stop("index out of bound; value '
                                  f'out of bound 1")')
                    if t.rank == 0:
                        return
        saved_pre = list(self.pre)
        def one_free(args):
            # exactly one subscript (':' or a range) selects several elements
            return sum(1 for a in args if isinstance(a, (A.Colon, A.Range))) == 1
        if old.known and (old.rank == 1 and nargs == 1 or old.rank in (1, 2) and nargs == 2
                          and one_free(tgt.args)):
            self._vector_ctx = arith_chain(rhs)
        try:
            ex = self.expr(rhs)
        finally:
            self._vector_ctx = set()
        if not ex.t.known:
            return
        if ex.t.base in ("struct", "cell"):
            self.pre = saved_pre
            self.assign_path(tgt, rhs, line, False)
            return
        if ex.t.base == "char" and ex.t.rank == 0 and nargs == 2 \
                and not isinstance(tgt.args[0], A.Colon) \
                and (not old.known or old.base == "empty" or old == CHARMAT
                     or old.base == "char" and old.rank == 0
                     and name in getattr(scope, "row_vars", ())):
            # m(i, :) = 'text' or m(i, j1:j2) = 'text': a character matrix built by rows
            self.set_var(scope, name, CHARMAT, line)
            if self.mode == "emit":
                v = scope.fname(name)
                i = self.to_int(self.expr(tgt.args[0])).code
                a1 = tgt.args[1]
                if isinstance(a1, A.Colon):
                    j1, j2 = "1", f"len({ex.code})"
                elif isinstance(a1, A.Range) and a1.step is None:
                    j1 = self.to_int(self.expr(a1.start)).code
                    j2 = self.to_int(self.expr(a1.stop)).code
                else:
                    j1 = j2 = self.to_int(self.expr(a1)).code
                self.flush_pre()
                self.emit(f"call set_char_row({v}, {i}, {j1}, {j2}, {ex.code})")
            return
        if old.base == "char" or ex.t.base == "char":
            self.set_var(scope, name, CHAR, line)
        else:
            def single(a):
                return isinstance(a, A.Colon) or isinstance(a, A.Num) and a.text == "1"
            if old.known and old.rank == 1 and nargs == 2 and name in scope.grow_vars \
                    and not single(tgt.args[0 if old.orient == "row" else 1]):
                # x(1, :) = ... and later x(k, :) = ...: x is a matrix built by rows
                rank, orient = 2, ""
            elif old.known and old.rank > 0:
                rank = old.rank
                orient = old.orient
            elif old.known and old.rank == 0 and old.base != "empty":
                rank, orient = (1, "row") if nargs == 1 else (2, "")
            elif getattr(scope, "grow_shape", {}).get(name) and nargs == 2:
                rank, orient = 1, scope.grow_shape[name]
            else:
                rank, orient = (1, "row") if nargs == 1 else (2, "")
                if nargs == 2 and isinstance(tgt.args[1], A.Num) and tgt.args[1].text == "1" and not (
                        isinstance(tgt.args[0], A.Num) and tgt.args[0].text == "1"):
                    rank, orient = 1, "col"
                elif nargs == 2 and isinstance(tgt.args[0], A.Num) and tgt.args[0].text == "1":
                    rank, orient = 1, "row"
            base = ex.t.base if ex.t.base != "empty" else "real"
            self.set_var(scope, name, T(base, rank, orient if rank == 1 else ""), line)
        t = scope.vars.get(name, UNKNOWN)
        v = scope.fname(name)
        grow = name in self.scope.grow_vars
        if self.mode != "emit" or not t.known:
            # still translate the subscripts to infer types used inside them
            self.index_target_code(v, t, tgt.args, ex, grow)
            return
        self.flush_pre()
        for ln in self.index_target_code(v, t, tgt.args, ex, grow):
            self.emit(ln)
        if name in self.scope.persistents:
            self.emit(f"{self.persistent_flag(name)} = .true.")

    def delete_elements(self, name: str, tgt: A.Index, line: int):
        t = self.scope.vars.get(name, UNKNOWN)
        if not t.known:
            return
        v = self.scope.fname(name)
        if t.rank == 1 and len(tgt.args) == 1:
            self.end_ctx.append((v, t, 0, 1))
            try:
                idx = self.expr(tgt.args[0])
            finally:
                self.end_ctx.pop()
            if idx.t.base == "bool":
                self.emit(f"{v} = pack({v}, .not. ({idx.code}))")
            else:
                self.emit(f"{v} = delete_elements({v}, {self.to_int(idx).code})")
            return
        if t.rank == 2 and len(tgt.args) == 2:
            a0, a1 = tgt.args
            if isinstance(a0, A.Colon):
                self.end_ctx.append((v, t, 1, 2))
                try:
                    idx = self.to_int(self.expr(a1))
                finally:
                    self.end_ctx.pop()
                self.emit(f"{v} = delete_cols({v}, {idx.code})")
                return
            if isinstance(a1, A.Colon):
                self.end_ctx.append((v, t, 0, 2))
                try:
                    idx = self.to_int(self.expr(a0))
                finally:
                    self.end_ctx.pop()
                self.emit(f"{v} = delete_rows({v}, {idx.code})")
                return
        if t.rank == 0 and self.mode == "emit":
            # a scalar here (a [] argument, say): reached only if the program is wrong
            self.emit('call error_stop("deleting elements of a scalar is not supported")')
            return
        if t.rank == 2 and len(tgt.args) == 1 and t.base in ("real", "int", "bool") \
                and not isinstance(tgt.args[0], A.Colon):
            # linear indices into a matrix: the result is a column (a row stays one)
            self.end_ctx.append((v, t, 0, 1))
            try:
                idx = self.expr(tgt.args[0])
            finally:
                self.end_ctx.pop()
            if not idx.t.known:
                return
            if idx.t.base == "bool":
                ic = f"find({idx.code})"
            else:
                i = self.to_int(idx)
                ic = f"[{i.code}]" if i.t.rank == 0 else (f"reshape({i.code}, [size({i.code})])"
                                                          if i.t.rank == 2 else i.code)
            src = v if t.base == "real" else f"real({v}, dp)"
            res = f"delete_lin_m({src}, {ic})"
            if t.base == "int":
                res = f"nint({res})"
            elif t.base == "bool":
                res = f"({res} /= 0)"
            self.emit(f"{v} = {res}")
            return
        if self.mode == "infer":
            return          # the type may still change (x = [x; a, b] grows into a matrix)
        raise TranslateError("unsupported element deletion", line)

    def is_end_plus(self, e, k: int = 1) -> bool:
        return (isinstance(e, A.BinOp) and e.op == "+" and isinstance(e.left, A.End)
                and isinstance(e.right, A.Num) and e.right.text == str(k))

    def index_target_code(self, v: str, t: T, args: list, rhs: Ex, grow: bool = False) -> list[str]:
        if t.base == "char" and t.rank == 2:
            if len(args) == 2 and isinstance(args[1], A.Colon) and rhs.t.base == "char":
                i = self.to_int(self.expr(args[0])).code
                return [f"{v}({i}) = {rhs.code}"]
            raise TranslateError("this assignment to a character matrix is not supported")
        if t.base == "char":
            if len(args) != 1:
                raise TranslateError("2-D indexing of a character variable")
            self.end_ctx.append((v, t, 0, 1))
            try:
                sub = self.char_subscript(v, args[0])
            finally:
                self.end_ctx.pop()
            val = rhs.code
            if rhs.t.base != "char":
                n = self.to_int(self.to_num(rhs))
                val = f"achar({n.code})" if n.t.rank == 0 else f"codes_to_char({n.code})"
            if sub == ":":
                return [f"{v}(:) = {val}"]
            lo, hi = split_top(sub)[:2]
            # like Octave, assigning past the end lengthens the string
            return [f"call set_chars({v}, {lo}, {hi}, {val})"]
        elem = T(t.base)
        # x(end+1) = value  ->  x = [x, value]
        if t.rank == 1 and len(args) == 1 and self.is_end_plus(args[0]):
            if t.base in ("struct", "cell"):
                if t.base == "cell":
                    return [f"{v} = cell_cat({v}, {rhs.code})"]
                return [f"call ensure_size({v}, size({v}) + 1)", f"{v}(size({v})) = {rhs.code}"]
            val = self.to_base(rhs, t.base) if rhs.t.base != t.base else rhs
            return [f"{v} = [{v}, {val.code}]"]
        if t.rank == 2 and len(args) == 2 and (self.is_end_plus(args[0]) or self.is_end_plus(args[1])):
            val = self.to_base(rhs, t.base) if rhs.t.base != t.base else rhs
            if self.is_end_plus(args[0]) and isinstance(args[1], A.Colon):
                return [f"{v} = vcat({v}, row_mat({val.code}))"]
            if self.is_end_plus(args[1]) and isinstance(args[0], A.Colon):
                return [f"{v} = hcat({v}, col_mat({val.code}))"]
        subs = []
        kinds = []
        nd = len(args)
        for d, a in enumerate(args):
            self.end_ctx.append((v, t, d, nd))
            try:
                code, kind = self.subscript(a)
            finally:
                self.end_ctx.pop()
            subs.append(code)
            kinds.append(kind)
        val = rhs
        if rhs.t.base != t.base:
            val = self.to_base(rhs, t.base) if t.base != "bool" else self.to_bool(rhs)
        if all(k == "scalar" for k in kinds) and val.t.rank > 0 and val.t.base in ("real", "int"):
            # one element receives an array: Octave requires it to hold one value
            val = Ex(f"scalar_of({val.code})", T(val.t.base))
        elif all(k == "scalar" for k in kinds) and val.t.rank > 0 and val.t.base == "complex":
            val = Ex(f"sum({val.code})", T("complex"))      # its one value
        if t.rank == 1 and val.t.rank == 2 and nd == 1 and kinds[0] in ("range", "vector", "colon"):
            # v(range) = M with M one row or one column: its elements in order
            val = Ex(f"reshape({val.code}, [size({val.code})])", T(val.t.base, 1, t.orient))
        lines = []
        if not grow and all(k in ("scalar", "range") for k in kinds) and t.rank in (1, 2) \
                and t.base in ("int", "real", "bool", "complex") and v.isidentifier() \
                and (t.rank == 2 or nd == 1):
            # Octave enlarges an array assigned beyond its end
            top = []
            for a, code, k in zip(args, subs, kinds):
                if k == "scalar":
                    top.append(code)
                else:
                    parts = split_top(code)
                    if len(parts) == 3:
                        # a stepped range: a descending one reaches furthest at its start
                        top.append(f"max({parts[0]}, {parts[1]})")
                    else:
                        top.append(parts[1])     # the range's end bounds it
            if top is not None:
                lines.append(f"call ensure_size({v}, {', '.join(top)})")
        elif not grow and t.rank == 2 and nd == 2 and sorted(kinds) in (["colon", "scalar"],
                                                                    ["colon", "range"]) \
                and t.base in ("int", "real", "bool", "complex") and v.isidentifier():
            # A(i, :) = row (A(:, j) = column) past the last row (column)
            top = [f"size({v}, {d + 1})" if k == "colon" else
                   code if k == "scalar" else split_top(code)[1]
                   for d, (code, k) in enumerate(zip(subs, kinds))]
            lines.append(f"if (allocated({v})) call ensure_size({v}, {', '.join(top)})")
        elif not grow and t.rank == 1 and nd == 2 and all(k in ("scalar", "range") for k in kinds) \
                and t.base in ("int", "real", "bool", "complex") and v.isidentifier():
            # x(i, 1) = v on a column (x(1, j) on a row) past its end
            top = [code if k == "scalar" else split_top(code)[1] for code, k in zip(subs, kinds)]
            lines.append(f"call ensure_size({v}, {self.vector_2d_sub(t, top, kinds, args)})")
        if grow and any(k == "colon" for k in kinds) and val.t.rank >= 1 \
                and not re.fullmatch(r"\w+", val.code):
            tmp = self.temp_for(val.t)
            lines.append(f"{tmp} = {val.code}")
            val = Ex(tmp, val.t)
        if grow and all(k in ("scalar", "range", "vector", "colon") for k in kinds):
            # the largest subscript in each dimension (the value's extent for ':')
            bounds = []
            for d, (a, code, k) in enumerate(zip(args, subs, kinds)):
                if k == "colon":
                    if val.t.rank == 0:
                        bounds.append("1")
                    elif val.t.rank == 1:
                        bounds.append(f"size({val.code})")
                    else:
                        nfree = [i for i, kk in enumerate(kinds) if kk != "scalar"]
                        bounds.append(f"size({val.code}, {nfree.index(d) + 1})")
                elif k == "scalar":
                    bounds.append(code)
                elif k == "range":
                    stop = self.to_int(self.range_bound(self.expr(a.stop))).code
                    if getattr(a, "step", None) is not None:
                        # a stepped range (9:-1:1) reaches furthest at either end
                        start = self.to_int(self.range_bound(self.expr(a.start))).code
                        stop = f"max({start}, {stop})"
                    bounds.append(stop)
                elif k == "vector":
                    bounds.append(f"maxval({code})")
                else:
                    bounds = None
                    break
            if bounds is not None:
                if t.rank == 1 and nd == 2:
                    bounds = [self.vector_2d_sub(t, bounds, kinds, args)]
                lines.append(f"call ensure_size({v}, {', '.join(bounds)})")
        if nd == 1 and kinds[0] == "mask":
            mask = subs[0]
            mt = getattr(self, "last_mask_type", None)
            if t.rank == 1 and mt is not None and mt.rank == 2:
                # a logical matrix (one row or column at run time) picks elements of
                # a vector: its elements in column order
                mask = f"reshape({mask}, [size({mask})])"
            if rhs.t.rank == 0:
                return lines + [f"where ({mask}) {v} = {val.code}"]
            return lines + [f"{v} = unpack({val.code}, {mask}, {v})"]
        if t.rank == 3 and nd == 1 and t.base == "real" and kinds[0] in ("scalar", "vector", "range"):
            # linear indexing of a three-dimensional array
            sub = subs[0] if kinds[0] != "range" else range_to_vector(subs[0], "range")
            code = self.to_real(val).code if val.t.base != "real" else val.code
            if val.t.rank >= 2:
                code = f"reshape({code}, [size({code})])"
            return lines + [f"call set_linear3({v}, {sub}, {code})"]
        if t.rank == 2 and nd == 1:
            if kinds[0] == "colon":
                return lines + [f"{v} = {val.code}" if rhs.t.rank == 0 else
                                f"{v} = reshape({val.code}, shape({v}))"]
            if kinds[0] == "scalar":
                return lines + [f"call set_linear({v}, {subs[0]}, {val.code})"]
            if t.base not in ("real", "int", "complex"):
                raise TranslateError("vector linear indexing of a matrix on the left of '='")
            code = val.code
            if rhs.t.rank == 2:
                code = f"reshape({code}, [size({code})])"
            return lines + [f"call set_linear({v}, {range_to_vector(subs[0], kinds[0])}, {code})"]
        if t.rank == 1 and nd == 2:
            # x(1, j) on a vector
            sub = self.vector_2d_sub(t, subs, kinds, args)
            k = kinds[subs.index(sub)] if sub in subs else "scalar"
            if k == "mask":
                if grow:
                    lines.append(f"call ensure_size({v}, size({sub}))")
                if rhs.t.rank == 0:
                    return lines + [f"where ({sub}) {v} = {val.code}"]
                return lines + [f"{v} = unpack({val.code}, {sub}, {v})"]
            if val.t.rank == 2 and k != "scalar":
                # a one-row or one-column matrix stored in a vector section
                return lines + [f"{v}({sub}) = reshape({val.code}, [size({val.code})])"]
            return lines + [f"{v}({sub}) = {val.code}"]
        if nd == 2 and kinds[0] == "mask" or nd == 2 and kinds[1] == "mask":
            subs = [f"find({s})" if k == "mask" else s for s, k in zip(subs, kinds)]
        code = f"{v}({', '.join(subs)})"
        if rhs.t.rank == 2 and kinds.count("scalar") == 1 and nd == 2:
            val = Ex(f"reshape({val.code}, [size({val.code})])", vec(val.t.base))
        if t.rank == 1 and val.t.rank == 2 and any(k != "scalar" for k in kinds):
            # a matrix stored in a vector section (one of its extents is 1 in Octave)
            return lines + [f"{code} = reshape({val.code}, [size({val.code})])"]
        if nd == 2 and t.rank == 2 and val.t.rank == 1 and kinds.count("scalar") == 0:
            # a vector stored in a 2-D section (one of its extents is 1 in Octave)
            return lines + [f"{code} = reshape({val.code}, shape({code}))"]
        if nd == 2 and t.rank == 2 and val.t.rank == 1 and kinds.count("scalar") == 1 \
                and val.t.base in ("real", "int") and t.base == val.t.base \
                and any(k == "colon" for k in kinds):
            # A(:, j) = v: a one-element v fills the column (Octave's scalar rule)
            return lines + [f"{code} = fill_like({val.code}, {code})"]
        if nd == 1 and t.rank == 1 and val.t.rank == 1 and kinds[0] == "vector" \
                and val.t.base in ("real", "int") and t.base == val.t.base:
            # v(k) = w with a vector of indices: a one-element w fills them all (none
            # when k is empty), as Octave's scalar rule
            return lines + [f"{code} = fill_like({val.code}, {code})"]
        return lines + [f"{code} = {val.code}"]

    def cell2_index(self, v: str, t: T, args: list) -> Ex:
        """c(i, j), c(:, j), c(i, :) and c(:) of a 2-D cell array: a cell array of the
        same elements."""
        item = t.item
        if len(args) == 1:
            if not isinstance(args[0], A.Colon):
                raise TranslateError("linear () indexing of a 2-D cell array is supported only as c(:)")
            return Ex(f"cell_flat2({v})", T("cell", 1, "col", None, item))
        subs, kinds = [], []
        for d, a in enumerate(args):
            self.end_ctx.append((v, t, d, 2))
            try:
                code, kind = self.subscript(a)
            finally:
                self.end_ctx.pop()
            if kind == "mask":
                raise TranslateError("logical indexing of a 2-D cell array is not supported")
            subs.append(code)
            kinds.append(kind)
        if kinds[0] == "scalar" and kinds[1] == "scalar":
            return Ex(f"{v}({subs[0]}:{subs[0]}, {subs[1]})", T("cell", 1, "row", None, item))
        if kinds[1] == "scalar":
            return Ex(f"{v}({subs[0]}, {subs[1]})", T("cell", 1, "col", None, item))
        if kinds[0] == "scalar":
            return Ex(f"{v}({subs[0]}, {subs[1]})", T("cell", 1, "row", None, item))
        return Ex(f"{v}({subs[0]}, {subs[1]})", T("cell", 2, "", None, item))

    def charmat_index(self, v: str, t: T, args: list) -> Ex:
        """m(i, :), m(i, j) and m(i, j1:j2) of a character matrix."""
        if len(args) == 1 and not isinstance(args[0], (A.Colon, A.Range)):
            self.end_ctx.append((v, T("real", 1, "col"), 0, 1))
            try:
                k = self.expr(args[0])
            finally:
                self.end_ctx.pop()
            if k.t.rank == 0:
                # m(k): the characters in column order
                return Ex(f"charmat_elem({v}, {self.to_int(k).code})", CHAR1)
        if len(args) != 2:
            raise TranslateError("linear indexing of a character matrix is not supported")
        if isinstance(args[0], A.Colon):
            raise TranslateError("a column of a character matrix is not supported")
        self.end_ctx.append((v, T("real", 1, "col"), 0, 1))
        try:
            i = self.expr(args[0])
        finally:
            self.end_ctx.pop()
        ic = self.to_int(i).code
        if i.t.rank != 0:
            if isinstance(args[1], A.Colon):
                return Ex(f"{v}({ic})", CHARMAT)
            raise TranslateError("this character matrix subscript is not supported")
        row = f"{v}({ic})"
        if isinstance(args[1], A.Colon):
            return Ex(row, CHAR)
        self.end_ctx.append((row, CHAR, 0, 1))
        try:
            sub = self.char_subscript(row, args[1])
        finally:
            self.end_ctx.pop()
        one = not isinstance(args[1], A.Range)
        return Ex(f"{row}({sub})", CHAR1 if one else CHAR)

    def char_row(self, row: list) -> Ex:
        """One row of a character matrix literal, as a string."""
        parts = []
        for x in row:
            if x.t.base == "char" and x.t.rank == 0:
                parts.append(paren(x, P_CAT))
            elif x.t.base in ("int", "real") and x.t.rank == 0:
                parts.append(f"achar({self.to_int(x).code})")
            else:
                raise TranslateError("a character matrix row must be a string")
        return Ex(" // ".join(parts), CHAR, P_CAT)

    def char_matrix(self, rows: list, nodes=None) -> Ex:
        """Rows padded to equal length: a Fortran array of strings."""
        if nodes is not None and all(all(isinstance(x, A.Str) for x in r) for r in nodes):
            n = str(max(sum(len(x.value) for x in r) for r in nodes))
        elif len(rows) > 1:
            n = "max(" + ", ".join(f"len({r.code})" for r in rows) + ")"
        else:
            n = f"len({rows[0].code})"
        return Ex(f"[character(len={n}) :: {', '.join(r.code for r in rows)}]", CHARMAT)

    def index_orient(self, a) -> str:
        """Orientation of a vector subscript (a row unless it is a column)."""
        if isinstance(a, A.Id):
            _, t = self.lookup_var(a.name)
            if t is not None and t.rank == 1:
                return t.orient
        if isinstance(a, A.Matrix):
            return "row" if len(a.rows) == 1 else "col"
        if isinstance(a, A.Postfix) and isinstance(a.operand, A.Matrix):
            return "col" if len(a.operand.rows) == 1 else "row"
        return "col"

    def vector_2d_sub(self, t: T, subs, kinds, args) -> str:
        """Subscript for x(i, j) when x is a vector: drop the singleton subscript."""
        def is_one(a):
            return isinstance(a, A.Num) and a.text == "1"
        if t.orient == "row":
            if is_one(args[0]) or kinds[0] == "colon":
                return subs[1]
            return subs[0] if is_one(args[1]) else subs[1]
        if is_one(args[1]) or kinds[1] == "colon":
            return subs[0]
        return subs[1] if is_one(args[0]) else subs[0]

    def char_subscript(self, v: str, a) -> str:
        if isinstance(a, A.Colon):
            return ":"
        if isinstance(a, A.Range):
            if a.step is not None:
                raise TranslateError("strided character subscripts are not supported")
            lo = self.to_int(self.expr(a.start)).code
            hi = self.to_int(self.expr(a.stop)).code
            return f"{lo}:{hi}"
        i = self.to_int(self.expr(a)).code
        return f"{i}:{i}"

    def subscript(self, a) -> tuple[str, str]:
        """Translate one subscript; returns (code, kind) with kind in
        scalar/colon/range/vector/mask."""
        if isinstance(a, A.Colon):
            return ":", "colon"
        if isinstance(a, A.Range):
            lo = self.to_int(self.range_bound(self.expr(a.start)))
            hi = self.to_int(self.range_bound(self.expr(a.stop)))
            if a.step is None:
                return f"{lo.code}:{hi.code}", "range"
            st = self.to_int(self.range_bound(self.expr(a.step)))
            return f"{lo.code}:{hi.code}:{st.code}", "range"
        ex = self.expr(a)
        if not ex.t.known:
            return "?", "scalar"
        if ex.t.base == "bool":
            if ex.t.rank == 0:
                return f"merge(1, 0, {ex.code})", "scalar"
            self.last_mask_type = ex.t
            return ex.code, "mask"
        if ex.t.base == "empty":
            return "[integer ::]", "vector"
        if ex.t.base == "char":
            # Octave indexes with the character codes (x('a') is x(97))
            codes = self.to_int(self.to_num(ex))
            if codes.t.rank == 0:
                return codes.code, "scalar"
            return codes.code, "vector"
        ie = self.to_int(ex)
        if ex.t.rank == 0:
            return ie.code, "scalar"
        if ex.t.rank == 2:
            return f"reshape({ie.code}, [size({ie.code})])", "vector"
        return ie.code, "vector"

    # ------------------------------------------------------------ multiple assignment
    def stmt_multi_assign(self, st: A.Assign):
        for tg in st.targets:
            b = tg
            while isinstance(b, (A.Index, A.Field, A.CellIndex)):
                b = b.base
            if isinstance(b, A.Id):
                self.note_bool(self.owner_scope(b.name), b.name, None)
        rhs = st.expr
        pkg = self.undefined_package(rhs) if isinstance(rhs, (A.Field, A.Index)) else None
        if pkg is not None:
            # [a, b] = pkg.f(...) of an undefined package: Octave fails here
            self.warn(f"'{pkg}' is undefined: the program stops if it is used")
            self.flush_pre()
            self.emit(f'call error_stop("\'{pkg}\' undefined")')
            for tg in st.targets:
                if isinstance(tg, A.Id) and self.lookup_var(tg.name)[0] is None:
                    self.set_var(self.owner_scope(tg.name), tg.name, REAL, st.line)
            return
        if isinstance(rhs, A.Id):
            name, args = rhs.name, []
        elif isinstance(rhs, A.Index) and isinstance(rhs.base, A.Id):
            name, args = rhs.base.name, rhs.args
        else:
            raise TranslateError("the right side of a multiple assignment must be a function call")
        if name == "feval" and args and self.lookup_var("feval")[0] is None:
            # [a, b] = feval(f, x): f is a function name or a handle
            f0 = args[0]
            if isinstance(f0, A.Str):
                name, args = f0.value, args[1:]
            elif isinstance(f0, A.FuncHandle):
                name, args = f0.name, args[1:]
            elif isinstance(f0, A.Id):
                name, args = f0.name, args[1:]
        sc, vt = self.lookup_var(name)
        if sc is not None and vt.base == "func" and vt.target in self.anon_nodes:
            # [a, b] = h(...) where h is a handle to a named function
            hname = getattr(self.anon_nodes[vt.target][0], "handle_name", None)
            if hname is not None:
                name, sc = hname, None
        elif sc is not None and not vt.known:
            return
        if sc is not None:
            raise TranslateError(f"'{name}' is a variable; cannot return multiple values")
        nout = len(st.targets)
        if name in self.functions:
            outs = self.user_multi(name, args, nout)
        else:
            outs = self.builtin_multi(name, args, nout)
        self.store_outputs(st, outs)

    def store_outputs(self, st: A.Assign, outs):
        """outs is ('exprs', [Ex...]) or ('call', prefix, argcodes, [T...])."""
        scope = self.scope
        kind = outs[0]
        targets = st.targets
        if kind == "exprs":
            exprs = outs[1]
            # [a, b] = deal(b, a): evaluate every value before assigning any target
            names = {scope.fname(tg.name).lower() for tg in targets if isinstance(tg, A.Id)}
            if len(exprs) > 1 and any(
                    ex is not None and names & {w.lower() for w in re.findall(r"[A-Za-z]\w*", ex.code)}
                    for ex in exprs[1:]):
                held = []
                for ex in exprs:
                    if ex is None or not ex.t.known:
                        held.append(ex)
                        continue
                    tmp = self.temp_for(ex.t)
                    self.flush_pre()
                    self.emit(f"{tmp} = {ex.code}")
                    held.append(Ex(tmp, ex.t))
                exprs = held
            for tg, ex in zip(targets, exprs):
                if isinstance(tg, A.Tilde) or ex is None:
                    continue
                if isinstance(tg, A.Id):
                    if not ex.t.known:
                        continue
                    if tg.name in scope.params:
                        scope.modified_params.add(tg.name)
                    scope = self.owner_scope(tg.name)
                    self.set_var(scope, tg.name, ex.t, st.line)
                    t = scope.vars[tg.name]
                    self.flush_pre()
                    self.emit(f"{scope.fname(tg.name)} = {self.convert(ex, t)}")
                else:
                    self.assign_from_ex(tg, ex, st.line)
        else:
            _, prefix, argcodes, out_types = outs
            actuals = []
            post = []
            for k, ot in enumerate(out_types):
                tg = targets[k] if k < len(targets) else None
                if isinstance(tg, A.Id) and any(isinstance(t2, A.Id) and t2.name == tg.name
                                                for t2 in targets[k + 1:]):
                    tg = None          # [k, k] = f(...): only the last one stays
                if tg is not None and isinstance(tg, A.Id) and ot.known:
                    if tg.name in scope.params:
                        scope.modified_params.add(tg.name)
                    self.set_var(scope, tg.name, ot, st.line)
                    vt = scope.vars[tg.name]
                    fn = scope.fname(tg.name)
                    # an output that is also passed as an input must not alias it
                    aliased = any(re.search(rf"(?<![\w%]){re.escape(fn)}\b", c, re.I)
                                  for c in argcodes)
                    if (vt == ot or (vt.base == ot.base and vt.rank == ot.rank)) and not aliased \
                            and tg.name not in self.scope.globals and scope is not self.gscope:
                        # (a global goes through a temporary: the function may use it too)
                        actuals.append(fn)
                        continue
                    tmp = self.temp_for(ot)
                    actuals.append(tmp)
                    post.append((tg, Ex(tmp, ot)))
                    continue
                tmp = self.temp_for(ot if ot.known else REAL)
                actuals.append(tmp)
                if tg is not None and not isinstance(tg, A.Tilde):
                    post.append((tg, Ex(tmp, ot)))
            self.flush_pre()
            allargs = ", ".join(argcodes + actuals)
            self.emit(f"call {prefix}({allargs})")
            for tg, ex in post:
                if isinstance(tg, A.Id):
                    vt = scope.vars.get(tg.name, ex.t)
                    if not vt.known:
                        vt = ex.t if ex.t.known else REAL
                    self.emit(f"{scope.fname(tg.name)} = {self.convert(ex, vt)}")
                else:
                    self.assign_from_ex(tg, ex, st.line)
        for tg in targets:
            if isinstance(tg, A.Id) and tg.name in self.scope.persistents:
                # a persistent variable set by [a, b] = f(...)
                self.emit(f"{self.persistent_flag(tg.name)} = .true.")
        if st.printed:
            for tg in targets:
                b = tg
                while isinstance(b, A.Index):
                    b = b.base
                if isinstance(b, A.Id):
                    self.emit_show(b.name, self.var_ex(b.name))

    def assign_from_ex(self, tg, ex: Ex, line: int):
        """Indexed assignment of an already translated value."""
        holder = A.Id(name="\0ex", line=line)
        self._held_ex = ex
        if isinstance(tg, A.Index) and isinstance(tg.base, A.Id):
            self.assign_indexed(tg, holder, line)
        else:
            self.assign_path(tg, holder, line, False)

    def temp_for(self, t: T) -> str:
        prefix = {"int": "itmp", "real": "tmp", "bool": "ltmp", "char": "stmp"}.get(t.base, "tmp")
        if self.mode != "emit":
            return prefix
        name = self.scope.new_temp(prefix, t)
        return name

    # ------------------------------------------------------------ control flow
    def const_cond(self, e):
        """Value of a condition that is a comparison of integer literals
        (typically ``nargin < 3`` inside a specialized function), else None."""
        if isinstance(e, A.UnOp) and e.op == "!":
            v = self.const_cond(e.operand)
            return None if v is None else not v
        n = self.const_varargin_count(e, "isempty")
        if n is not None:
            return n == 0
        if isinstance(e, A.Id) and e.name in ("true", "false") and self.lookup_var(e.name)[0] is None:
            return e.name == "true"
        if isinstance(e, A.Num) and not e.is_imag:
            return float(e.text.replace("d", "e").replace("D", "e")) != 0
        if isinstance(e, (A.Id, A.Index)) and not (isinstance(e, A.Index) and e.args):
            nm = e.name if isinstance(e, A.Id) else getattr(e.base, "name", None)
            f_ = self.functions.get(nm) if nm in ("is_octave", "isoctave") else None
            if f_ is not None and not f_.params and self.lookup_var(nm)[0] is None and any(
                    isinstance(n, A.Str) and n.value == "OCTAVE_VERSION"
                    for n in walk_nodes(f_.body)):
                return True       # the program runs as under Octave
        if isinstance(e, A.Id) and self.scope.kind == "func" and e.name not in self.scope.params \
                and e.name not in self.scope.globals and e.name not in self.scope.persistents:
            seen = self.scope.bool_lits.get(e.name)
            if seen in ({"true"}, {"false"}):
                return seen == {"true"}
        if isinstance(e, A.Index) and isinstance(e.base, A.Id) and e.base.name == "isfield" \
                and e.args and self.lookup_var("isfield")[0] is None:
            x = self.expr(e.args[0])
            if x.t.known and x.t.base != "struct":
                return False
            if x.t.known and x.t.base == "struct" and len(e.args) == 2 \
                    and isinstance(e.args[1], A.Str) and x.t.target is not None \
                    and e.args[1].value not in self.sdef(x.t.target).fields:
                return False      # a field the program never sets on this struct
        v = self.const_type_test(e)
        if v is not None:
            return v
        if isinstance(e, A.BinOp) and e.op in ("&&", "||", "&", "|"):
            a, b = self.const_cond(e.left), self.const_cond(e.right)
            if e.op in ("&&", "&"):
                if a is False or b is False:
                    return False
                return None if a is None or b is None else True
            if a is True or b is True:
                return True
            return None if a is None or b is None else False
        if not (isinstance(e, A.BinOp) and e.op in ("==", "~=", "<", "<=", ">", ">=")):
            return None
        vals = []
        for side in (e.left, e.right):
            if isinstance(side, A.Num) and side.is_int:
                vals.append(int(side.text))
            elif isinstance(side, A.Id) and side.name in ("nargin", "nargout") \
                    and self.scope.kind == "func" and self.lookup_var(side.name)[0] is None:
                vals.append(self.scope.nargin if side.name == "nargin" else self.scope.nargout)
            elif self.const_varargin_count(side, "numel", "length") is not None:
                vals.append(self.const_varargin_count(side, "numel", "length"))
            else:
                return None
        a, b = vals
        return {"==": a == b, "~=": a != b, "<": a < b, "<=": a <= b, ">": a > b,
                ">=": a >= b}[e.op]

    TYPE_TESTS = {
        "ischar": lambda t: t.base == "char",
        "isnumeric": lambda t: t.base in ("int", "real", "complex"),
        "isreal": lambda t: t.base in ("int", "real", "bool", "char"),
        "islogical": lambda t: t.base == "bool",
        "iscell": lambda t: t.base == "cell",
        "isstruct": lambda t: t.base == "struct",
        "isa_function_handle": lambda t: t.base == "func",
        "is_function_handle": lambda t: t.base == "func",
    }

    def const_type_test(self, e):
        """ischar(p), isnumeric(p), ... of a parameter: its type is fixed by the
        specialization, so the test is a constant."""
        if not (isinstance(e, A.Index) and isinstance(e.base, A.Id)
                and e.base.name in self.TYPE_TESTS and len(e.args) == 1
                and isinstance(e.args[0], A.Id) and self.scope.kind == "func"
                and e.args[0].name in self.scope.params
                and self.lookup_var(e.base.name)[0] is None):
            return None
        t = self.scope.param_types.get(e.args[0].name)
        if t is None or not t.known:
            return None
        return self.TYPE_TESTS[e.base.name](t)

    def const_varargin_count(self, e, *fns):
        """Number of extra arguments for fn(varargin) with fn in ``fns``."""
        if (isinstance(e, A.Index) and isinstance(e.base, A.Id) and e.base.name in fns
                and len(e.args) == 1 and isinstance(e.args[0], A.Id)
                and e.args[0].name == "varargin" and self.scope.kind == "func"
                and self.lookup_var("varargin")[0] is None):
            return self.scope.varargin_count
        return None

    def stmt_if(self, st: A.If):
        # drop branches decided at translation time (nargin checks)
        clauses = []
        else_body = st.else_body
        for c, body in st.clauses:
            v = self.const_cond(c)
            if v is False:
                continue
            if v is True:
                else_body = body
                break
            clauses.append((c, body))
        if not clauses:
            if else_body:
                self.stmts(else_body)
            return
        if len(clauses) != len(st.clauses) or else_body is not st.else_body:
            st = A.If(clauses=clauses, else_body=else_body, line=st.line)
        first = True
        opened = 0
        for k, (c, body) in enumerate(st.clauses):
            self.pre = []
            code = self.cond(c)
            if first:
                self.flush_pre()
                self.emit(f"if ({code}) then")
                first = False
            elif self.pre:
                # the condition needs statements: nest inside an else block
                self.emit("else")
                self.indent += 1
                self.flush_pre()
                self.emit(f"if ({code}) then")
                opened += 1
            else:
                self.emit(f"else if ({code}) then")
            self.indent += 1
            self.stmts(body)
            self.indent -= 1
        if st.else_body:
            self.emit("else")
            self.indent += 1
            self.stmts(st.else_body)
            self.indent -= 1
        self.emit("end if")
        for _ in range(opened):
            self.indent -= 1
            self.emit("end if")

    def stmt_while(self, st: A.While):
        self.pre = []
        code = self.cond(st.cond)
        if self.pre:
            self.emit("do")
            self.indent += 1
            self.flush_pre()
            self.emit(f"if (.not. ({code})) exit")
        else:
            self.emit(f"do while ({code})")
            self.indent += 1
        self.loop_depth += 1
        self.stmts(st.body)
        self.loop_depth -= 1
        self.indent -= 1
        self.emit("end do")

    def stmt_do_until(self, st: A.DoUntil):
        self.emit("do")
        self.indent += 1
        self.loop_depth += 1
        self.stmts(st.body)
        self.loop_depth -= 1
        self.pre = []
        code = self.cond(st.cond)
        self.flush_pre()
        self.emit(f"if ({code}) exit")
        self.indent -= 1
        self.emit("end do")

    def body_assigns(self, body: list, name: str) -> bool:
        s: set = set()
        collect_assigned(body, s)
        return name in s

    def stmt_for(self, st: A.For):
        scope = self.scope
        var = st.var
        self.note_bool(scope, var, None)
        e = st.expr
        if var in scope.params:
            scope.modified_params.add(var)
        if isinstance(e, A.Range):
            start = self.range_bound(self.expr(e.start))
            stop = self.range_bound(self.expr(e.stop))
            step = self.range_bound(self.expr(e.step)) if e.step is not None else None
            ints = start.t.base in ("int", "bool") and (step is None or step.t.base in ("int", "bool"))
            if not (start.t.known and stop.t.known and (step is None or step.t.known)):
                self.set_var(scope, var, INT if ints else REAL)
                self.loop_body(st.body)
                return
            self.set_var(scope, var, INT if ints else REAL, st.line)
            vt = scope.vars[var]
            v = scope.fname(var)
            if ints:
                s0 = self.to_num(start).code
                if stop.t.base == "real":
                    neg_step = step is not None and step.neg
                    s1 = f"{'ceiling' if neg_step else 'floor'}({stop.code})"
                else:
                    s1 = self.to_num(stop).code
                rng = f"{s0}, {s1}" + (f", {self.to_num(step).code}" if step is not None else "")
                if vt.base == "int" and vt.rank == 0 and not self.body_assigns(st.body, var) \
                        and not self.loop_var_read_outside(var):
                    self.flush_pre()
                    self.emit(f"do {v} = {rng}")
                    self.loop_body(st.body)
                    return
                ctr = self.loop_counter()
                self.flush_pre()
                self.emit(f"do {ctr} = {rng}")
                self.indent += 1
                self.emit(f"{v} = {self.convert(Ex(ctr, INT), vt)}")
                self.indent -= 1
                self.loop_body(st.body)
                return
            if start.t.rank == 0 and stop.t.rank == 0 and (step is None or step.t.rank == 0) \
                    and vt.base == "real" and vt.rank == 0:
                # a real range of scalars: counted, its elements computed one at a
                # time as colon() gives them (the range itself is never built)
                a_ = self.temp_for(REAL)
                b_ = self.temp_for(REAL)
                s_ = self.temp_for(REAL)
                n_ = self.temp_for(INT)
                ctr = self.loop_counter()
                self.flush_pre()
                self.emit(f"{a_} = {self.to_real(self.to_num(start)).code}")
                self.emit(f"{s_} = {self.to_real(self.to_num(step)).code if step is not None else '1.0_dp'}")
                self.emit(f"{b_} = {self.to_real(self.to_num(stop)).code}")
                self.emit(f"{n_} = colon_count({a_}, {s_}, {b_})")
                self.emit(f"do {ctr} = 1, {n_}")
                self.indent += 1
                self.emit(f"{v} = colon_elem({a_}, {s_}, {b_}, {ctr}, {n_})")
                self.indent -= 1
                self.loop_body(st.body)
                return
            # real-valued range: loop over the elements of colon(...)
            rng_ex = self.expr(e)
            self.loop_over_vector(var, rng_ex, st.body, st.line)
            return
        ex = self.expr(e)
        if not ex.t.known:
            self.loop_body(st.body)
            return
        if ex.t.base == "char" and ex.t.rank == 0 and ex.t != CHAR1:
            # for c = 'text': one character at a time
            self.set_var(scope, var, CHAR1, st.line)
            tmp = self.temp_for(CHAR)
            k = self.scope.new_temp("i", INT) if self.mode == "emit" else "i_"
            self.flush_pre()
            self.emit(f"{tmp} = {ex.code}")
            self.emit(f"do {k} = 1, len({tmp})")
            self.indent += 1
            self.emit(f"{scope.fname(var)} = {tmp}({k}:{k})")
            self.loop_depth += 1
            try:
                self.stmts(st.body)
            finally:
                self.loop_depth -= 1
            self.indent -= 1
            self.emit("end do")
            return
        if ex.t.rank == 0:
            self.set_var(scope, var, ex.t, st.line)
            self.flush_pre()
            self.emit(f"{scope.fname(var)} = {self.convert(ex, scope.vars[var])}")
            self.emit("do")
            self.indent += 1
            self.stmts(st.body)
            self.emit("exit")
            self.indent -= 1
            self.emit("end do")
            return
        self.loop_over_vector(var, ex, st.body, st.line)

    def loop_var_read_outside(self, var: str) -> bool:
        """True if ``var`` may be read where a loop over it has finished: after a
        completed Fortran do loop the variable is one step past Octave's last value."""
        scope = self.scope
        if var in scope.outputs or var in scope.globals or var in scope.persistents:
            return True

        def reads(node) -> bool:
            if isinstance(node, list):
                return any(reads(x) for x in node)
            if isinstance(node, A.For) and node.var == var:
                return reads(node.expr)       # the body sees the loop's own value
            if isinstance(node, A.Id) and node.name == var:
                return True
            if isinstance(node, A.Assign):
                return reads(node.expr) or any(
                    reads(t) for t in node.targets if not isinstance(t, A.Id))
            if isinstance(node, A.AnonFunc):
                return any(isinstance(x, A.Id) and x.name == var for x in walk_nodes(node.body))
            if isinstance(node, A.Node):
                return any(reads(v) for v in vars(node).values()
                           if isinstance(v, (A.Node, list, tuple)))
            if isinstance(node, tuple):
                return any(reads(x) for x in node)
            return False

        return reads(getattr(scope, "body", []))

    def loop_counter(self) -> str:
        if self.mode != "emit":
            return "k_"
        name = self.scope.new_temp("k", INT)
        return name

    def loop_over_vector(self, var: str, ex: Ex, body: list, line: int):
        scope = self.scope
        if ex.t.rank == 1:
            et = ex.t.elem()
        elif ex.t.base == "char":
            et = CHAR
        else:
            et = T(ex.t.base, 1, "col")
        self.set_var(scope, var, et, line)
        v = scope.fname(var)
        vt = scope.vars.get(var, et)
        if re.fullmatch(r"[A-Za-z]\w*", ex.code):
            arr = ex.code
        else:
            arr = self.temp_for(ex.t) if self.mode == "emit" else "tmp"
            self.flush_pre()
            self.emit(f"{arr} = {ex.code}")
        ctr = self.loop_counter()
        self.flush_pre()
        if ex.t.rank == 1:
            self.emit(f"do {ctr} = 1, size({arr})")
            self.indent += 1
            self.emit(f"{v} = {self.convert(Ex(f'{arr}({ctr})', et), vt)}")
        else:
            self.emit(f"do {ctr} = 1, size({arr}, 2)")
            self.indent += 1
            self.emit(f"{v} = {arr}(:, {ctr})")
        self.indent -= 1
        self.loop_body(body)

    def loop_body(self, body: list):
        self.indent += 1
        self.loop_depth += 1
        self.stmts(body)
        self.loop_depth -= 1
        self.indent -= 1
        self.emit("end do")

    def stmt_switch(self, st: A.Switch):
        sel = self.expr(st.expr)
        if not sel.t.known:
            for _, b in st.cases:
                self.stmts(b)
            if st.otherwise:
                self.stmts(st.otherwise)
            return
        use_select = sel.t.rank == 0 and sel.t.base in ("int", "char")
        case_vals = []
        for val, _ in st.cases:
            items = val.rows[0] if isinstance(val, A.Cell) else [val]
            exs = [self.expr(x) for x in items]
            case_vals.append(exs)
            for x in exs:
                if sel.t.base == "int" and not (x.t.base == "int" and x.lit is not None or
                                                 (x.neg and re.fullmatch(r"-\d+", x.code))):
                    use_select = False
                if sel.t.base == "char" and x.t.base != "char":
                    use_select = False
        self.flush_pre()
        if use_select:
            self.emit(f"select case ({sel.code})")
            for exs, (_, body) in zip(case_vals, st.cases):
                self.emit(f"case ({', '.join(x.code for x in exs)})")
                self.indent += 1
                self.stmts(body)
                self.indent -= 1
            if st.otherwise is not None:
                self.emit("case default")
                self.indent += 1
                self.stmts(st.otherwise)
                self.indent -= 1
            self.emit("end select")
            return
        first = True
        for exs, (_, body) in zip(case_vals, st.cases):
            conds = []
            for x in exs:
                if sel.t.base == "char" or x.t.base == "char":
                    conds.append(f"{sel.code} == {x.code}")
                else:
                    l, r = self.coerce_pair(sel, x)
                    conds.append(f"{paren(l, P_ADD)} == {paren(r, P_ADD)}")
            c = " .or. ".join(conds) if conds else ".false."
            self.emit(f"{'if' if first else 'else if'} ({c}) then")
            first = False
            self.indent += 1
            self.stmts(body)
            self.indent -= 1
        if st.otherwise is not None:
            if first:
                self.stmts(st.otherwise)
                return
            self.emit("else")
            self.indent += 1
            self.stmts(st.otherwise)
            self.indent -= 1
        if not first:
            self.emit("end if")

    # ================================================================ expressions
    SPARSE_MAKERS = ("sparse", "spalloc", "spzeros", "speye")

    def is_sparse_node(self, n) -> bool:
        """n may give a sparse matrix (checked again on its value)."""
        if isinstance(n, A.Id):
            sc, t = self.lookup_var(n.name)
            return sc is not None and self.canon(t).base == "sparse"
        if isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.base.name in self.SPARSE_MAKERS:
            return self.lookup_var(n.base.name)[0] is None and n.base.name not in self.functions
        if isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.base.name == "sum" \
                and n.args and self.lookup_var("sum")[0] is None:
            return self.is_sparse_node(n.args[0])
        if isinstance(n, A.Postfix) and n.op in ("'", ".'"):
            return self.is_sparse_node(n.operand)
        if isinstance(n, A.UnOp) and n.op == "-":
            return self.is_sparse_node(n.operand)
        if isinstance(n, A.BinOp) and n.op in ("+", "-", "*", "/"):
            return self.is_sparse_node(n.left) or self.is_sparse_node(n.right)
        return False

    def deny_sparse(self, scope, name: str):
        """name is used in ways only full matrices support: it becomes one."""
        if self.mode == "emit":
            raise TranslateError(f"internal: '{name}' found to be used as a full matrix too late")
        if name not in scope.sparse_denied:
            scope.sparse_denied.add(name)
            if name in scope.params:
                scope.modified_params.add(name)
            scope.vars[name] = T("real", 2)
            self.mark_changed()

    def sparse_binop(self, e):
        """A binary operation with a sparse operand: native where possible."""
        self.sparse_ok(e.left, e.right)
        lx, rx = self.expr(e.left), self.expr(e.right)
        if not lx.t.known or not rx.t.known:
            return unknown()
        ls, rs = lx.t.base == "sparse", rx.t.base == "sparse"
        num = ("int", "real", "bool")
        def real(x):
            return self.to_real(self.to_num(x))
        op = e.op
        if op == "*" and ls and not rs and rx.t.base in num:
            if rx.t.rank == 0:
                return Ex(f"sp_scale({lx.code}, {real(rx).code}, .false.)", SPARSE)
            if rx.t.rank == 1 and rx.t.orient == "col":
                return Ex(f"sp_matvec({lx.code}, {real(rx).code})", vec("real", "col"))
            if rx.t.rank == 2:
                return Ex(f"sp_matmat({lx.code}, {real(rx).code})", mat("real"))
        if op == "*" and rs and not ls and lx.t.base in num and lx.t.rank == 0:
            return Ex(f"sp_scale({rx.code}, {real(lx).code}, .false.)", SPARSE)
        if op == "/" and ls and not rs and rx.t.base in num and rx.t.rank == 0:
            return Ex(f"sp_scale({lx.code}, {real(rx).code}, .true.)", SPARSE)
        if op == "\\" and ls and not rs and rx.t.base in num and rx.t.rank == 1 and rx.t.orient == "col":
            return Ex(f"sp_solve({lx.code}, {real(rx).code})", vec("real", "col"))
        if op in ("+", "-") and ls and rs:
            return Ex(f"sp_plus({lx.code}, {rx.code}, {'1' if op == '+' else '-1'}.0_dp)", SPARSE)
        # anything else: with the full matrices
        def full(x):
            return Ex(f"sp_full({x.code})", T("real", 2)) if x.t.base == "sparse" else x
        return self._expr_binop(A.BinOp(op, A.Pre(full(lx), e.line), A.Pre(full(rx), e.line), e.line))

    SPARSE_QUERIES = ("size", "numel", "rows", "columns", "length", "isempty", "nnz", "issparse",
                      "full", "nzmax")

    def sparse_query(self, name: str, args: list):
        """size(a), nnz(a) ... of a sparse matrix, without making it full; None if the
        value turns out not to be sparse."""
        self.sparse_ok(args[0])
        x = self.expr(args[0])
        if x.t.base != "sparse":
            return None, x
        a = x.code
        if name == "size" and len(args) == 1:
            return Ex(f"sp_size({a})", vec("int", "row")), x
        if name == "size" and len(args) == 2:
            d = self.to_int(self.expr(args[1])).code
            return Ex(f"merge({a}%m, merge({a}%n, 1, {d} == 2), {d} == 1)", INT), x
        if len(args) != 1:
            return None, x
        code = {"numel": f"({a}%m * {a}%n)", "rows": f"{a}%m", "columns": f"{a}%n",
                "length": f"merge(0, max({a}%m, {a}%n), {a}%m == 0 .or. {a}%n == 0)",
                "isempty": f"({a}%m == 0 .or. {a}%n == 0)", "nnz": f"sp_nnz({a})",
                "nzmax": f"max(1, sp_nnz({a}))",
                "issparse": ".true.", "full": f"sp_full({a})"}[name]
        t = {"isempty": BOOL, "issparse": BOOL, "full": T("real", 2)}.get(name, INT)
        return Ex(code, t), x

    def sparse_ok(self, *nodes):
        """The caller accepts a sparse value for these expressions."""
        ok = getattr(self, "_sparse_ok", None)
        if ok is None:
            ok = self._sparse_ok = set()
        for n in nodes:
            ok.add(id(n))

    def expr(self, e) -> Ex:
        ex = self.expr_any(e)
        if ex.t.base == "sparse" and id(e) not in getattr(self, "_sparse_ok", ()):
            # anything that does not handle sparse matrices gets the full matrix
            return Ex(f"sp_full({ex.code})", T("real", 2))
        if ex.rinc is not None and not isinstance(e, (A.Range, A.Id, A.UnOp, A.BinOp, A.Pre)):
            ex = replace(ex, rinc=None)      # [r], double(r), ...: a matrix, not a range
        return ex

    def undefined_package(self, e):
        """The name of an undefined package or object read as name.f(...) or name.f
        (netcdf.create(...) in Octave 6), else None."""
        n = e.base if isinstance(e, A.Index) else e
        if not isinstance(n, A.Field):
            return None
        while isinstance(n, (A.Field, A.Index)):
            n = n.base
        if not isinstance(n, A.Id):
            return None
        from .builtins import knows_function
        if self.lookup_var(n.name)[0] is not None or n.name in self.functions \
                or knows_function(n.name):
            return None
        return n.name

    def expr_any(self, e) -> Ex:
        if isinstance(e, A.Pre):
            return e.ex
        if isinstance(e, (A.Field, A.Index)):
            pkg = self.undefined_package(e)
            if pkg is not None:
                # Octave fails when this is reached
                self.warn(f"'{pkg}' is undefined: the program stops if it is used")
                return Ex(f'undefined_function("{pkg}")', REAL)
        if isinstance(e, A.Num):
            if e.is_imag:
                return Ex(complex_literal("0", e.text[:-1]), COMPLEX)
            if e.is_int and int(e.text) < 2**31:
                return Ex(e.text, INT, P_ATOM, lit=e.text)
            return Ex(real_literal(e.text), REAL)       # beyond 32 bits: a double
        if isinstance(e, A.Str):
            return Ex(fortran_string(e.value), CHAR1 if len(e.value) == 1 else CHAR,
                      P_ATOM if "//" not in fortran_string(e.value) else P_CAT)
        if isinstance(e, A.Id):
            if e.name == "\0ex":
                return self._held_ex
            return self.expr_id(e)
        if isinstance(e, A.BinOp):
            return self.expr_binop(e)
        if isinstance(e, A.UnOp):
            return self.expr_unop(e)
        if isinstance(e, A.Postfix):
            if e.op in ("'", ".'") and self.is_sparse_node(e.operand):
                self.sparse_ok(e.operand)
                x = self.expr(e.operand)
                if x.t.base == "sparse":
                    return Ex(f"sp_transpose({x.code})", SPARSE)
                return self.expr_any(A.Postfix(op=e.op, operand=A.Pre(x, e.line), line=e.line))
            x = self.expr(e.operand)
            if not x.t.known:
                return x
            op_ = e.operand
            if getattr(x, "flex", False) and x.t.base == "real" and x.t.rank == 1 \
                    and x.code.startswith("get_linear(") and isinstance(op_, A.Index) \
                    and isinstance(op_.base, A.Id) and len(op_.args) == 1:
                sc_, vt_ = self.lookup_var(op_.base.name)
                if sc_ is not None and vt_.rank == 2:
                    # v(idx)' of a matrix: v(idx) keeps the orientation of a v that is one
                    # row or one column (else the index's), then the transpose
                    col = ".true." if x.t.orient == "col" else ".false."
                    inner = x.code[len("get_linear("):-1]
                    return Ex(f"transpose(get_linear_vec({inner}, {col}))", T("real", 2))
            if x.t.base == "complex" and e.op == "'":
                # conjugate transpose
                if x.t.rank == 2:
                    return Ex(f"conjg(transpose({x.code}))", x.t)
                return Ex(f"conjg({x.code})", x.t.transposed())
            if x.t.rank == 2:
                return Ex(f"transpose({x.code})", x.t)
            return Ex(x.code, x.t.transposed(), x.prec, x.neg, x.lit)
        if isinstance(e, A.Range):
            return self.expr_range(e)
        if isinstance(e, A.Index):
            return self.expr_index(e)
        if isinstance(e, A.Matrix):
            return self.expr_matrix(e)
        if isinstance(e, A.End):
            return self.expr_end()
        if isinstance(e, (A.AnonFunc, A.FuncHandle)):
            uid = self.register_handle(e)
            return Ex(f"<handle {uid}>", T("func", target=uid))
        if isinstance(e, A.Colon):
            raise TranslateError("':' used outside an index")
        if isinstance(e, A.Field):
            return self.expr_field(e)
        if isinstance(e, A.CellIndex):
            return self.expr_cellindex(e)
        if isinstance(e, A.Cell):
            return self.expr_cell_literal(e)
        raise TranslateError(f"unsupported expression {type(e).__name__}")

    def expr_end(self) -> Ex:
        if not self.end_ctx:
            if self.mode == "infer":
                return Ex("1", INT)       # the indexed value's type is not known yet
            raise TranslateError("'end' used outside an index")
        base, t, d, nd = self.end_ctx[-1]
        if t.base == "char":
            return Ex(f"len({base})", INT)
        if nd == 1:
            if t.rank == 0:
                return Ex("1", INT, lit="1")
            return Ex(f"size({base})", INT)
        if t.rank == 1:
            if (t.orient == "row") == (d == 1):
                return Ex(f"size({base})", INT)
            return Ex("1", INT, lit="1")
        if t.rank == 0:
            return Ex("1", INT, lit="1")
        return Ex(f"size({base}, {d + 1})", INT)

    CONSTANTS = {
        "pi": ("pi", REAL), "Inf": ("inf", REAL), "inf": ("inf", REAL), "NaN": ("nan", REAL),
        "nan": ("nan", REAL), "NA": ("nan", REAL), "eps": ("epsilon(1.0_dp)", REAL),
        "realmax": ("huge(1.0_dp)", REAL), "realmin": ("tiny(1.0_dp)", REAL),
        "true": (".true.", BOOL), "false": (".false.", BOOL), "e": ("exp(1.0_dp)", REAL),
        "intmax": ("huge(1)", INT), "flintmax": ("2.0_dp**53", REAL),
        "i": ("(0.0_dp, 1.0_dp)", COMPLEX), "j": ("(0.0_dp, 1.0_dp)", COMPLEX),
        "I": ("(0.0_dp, 1.0_dp)", COMPLEX), "J": ("(0.0_dp, 1.0_dp)", COMPLEX),
    }

    def expr_id(self, e: A.Id) -> Ex:
        name = e.name
        sc, t = self.lookup_var(name)
        if sc is not None:
            if t.base == "func":
                return Ex(f"<handle {t.target}>", t)
            return Ex(sc.fname(name), t, rinc=self.range_var_inc(name, sc, t))
        if name in ("nargin", "nargout") and self.scope.kind == "func":
            v = self.scope.nargin if name == "nargin" else self.scope.nargout
            return Ex(str(v), INT, lit=str(v))
        if name in self.functions:
            return self.call_function(name, [], e)
        if name in self.CONSTANTS:
            code, t = self.CONSTANTS[name]
            return Ex(code, t, P_POW if "**" in code else P_ATOM)
        return self.call_function(name, [], e)

    # ------------------------------------------------------------ operators
    def coerce_pair(self, l: Ex, r: Ex):
        """Bring two numeric operands to a common Fortran type."""
        l = self.to_num(l)
        r = self.to_num(r)
        if l.t.base == "complex" or r.t.base == "complex":
            return self.to_complex(l), self.to_complex(r)
        if l.t.base == "real" or r.t.base == "real":
            l, r = self.to_real(l), self.to_real(r)
        return l, r

    def arith_base(self, l: Ex, r: Ex) -> str:
        bases = (l.t.base, r.t.base)
        if "complex" in bases:
            return "complex"
        return "real" if "real" in bases else "int"

    def fold_complex(self, l: Ex, r: Ex, op: str):
        """Fold a constant such as 1 + 2i into (1.0_dp, 2.0_dp)."""
        import re as _re
        m = _re.fullmatch(r"\(0\.0_dp, (-?[0-9.e-]+_dp)\)", r.code)
        num = _re.fullmatch(r"-?\d+(\.\d*)?(e-?\d+)?(_dp)?", l.code)
        if m and num and l.t.base in ("int", "real") and l.t.rank == 0:
            re_text = l.code if l.code.endswith("_dp") else real_literal(l.code.lstrip("-"))
            if not l.code.endswith("_dp") and l.code.startswith("-"):
                re_text = "-" + re_text
            im = m.group(1)
            if op == "-":
                im = im[1:] if im.startswith("-") else "-" + im
            return Ex(f"({re_text}, {im})", COMPLEX)
        return None

    def arith_pair(self, l: Ex, r: Ex):
        """Operands of + - * /: Fortran mixed-mode arithmetic promotes an integer
        operand to real exactly, so only logical operands need converting."""
        return self.to_num(l), self.to_num(r)

    def broadcast(self, l: Ex, r: Ex, op: str):
        """Apply Octave automatic broadcasting between vectors and matrices."""
        lt, rt = l.t, r.t
        if lt.rank == 0 or rt.rank == 0:
            return l, r, (lt if lt.rank else rt)
        if {lt.rank, rt.rank} == {1, 3}:
            # a 3-D array of one row and column (1 x 1 x n) with a slice a(i, j, :):
            # element by element, as vectors
            if lt.rank == 3:
                l = Ex(f"reshape({l.code}, [size({l.code})])", T(lt.base, 1, rt.orient))
            else:
                r = Ex(f"reshape({r.code}, [size({r.code})])", T(rt.base, 1, lt.orient))
            return l, r, (l.t if lt.rank == 3 else lt)
        if lt.rank == rt.rank == 1:
            if lt.orient == rt.orient:
                return l, r, lt
            if id(self._cur_binop) in self._vector_ctx:
                # the result is stored in a vector: Octave accepts row op column
                # there only for vectors of one element, so combine element-wise
                return l, r, lt
            # column op row -> matrix
            if lt.orient == "col":
                lc = f"spread({l.code}, 2, size({r.code}))"
                rc = f"spread({r.code}, 1, size({l.code}))"
            else:
                lc = f"spread({l.code}, 1, size({r.code}))"
                rc = f"spread({r.code}, 2, size({l.code}))"
            return Ex(lc, mat(lt.base)), Ex(rc, mat(rt.base)), mat(lt.base)
        if lt.rank == 2 and rt.rank == 1:
            if rt.orient == "row":
                rc = f"spread({r.code}, 1, size({l.code}, 1))"
            else:
                rc = f"spread({r.code}, 2, size({l.code}, 2))"
            return l, Ex(rc, mat(rt.base)), lt
        if lt.rank == 1 and rt.rank == 2:
            if lt.orient == "row":
                lc = f"spread({l.code}, 1, size({r.code}, 1))"
            else:
                lc = f"spread({l.code}, 2, size({r.code}, 2))"
            return Ex(lc, mat(lt.base)), r, rt
        return l, r, lt

    def shape_of(self, t: T, base: str) -> T:
        return T(base, t.rank, t.orient)

    def expr_binop(self, e: A.BinOp) -> Ex:
        prev = self._cur_binop
        try:
            if e.op in ("*", "/", "\\", "+", "-") and (self.is_sparse_node(e.left)
                                                       or self.is_sparse_node(e.right)):
                return self.sparse_binop(e)
            return self._expr_binop(e)
        finally:
            self._cur_binop = prev

    def indexes_array(self, e) -> bool:
        """e reads an element of an array variable (which may be out of bounds)."""
        for n in walk_nodes([e]):
            if isinstance(n, (A.Index, A.CellIndex)) and isinstance(n.base, A.Id):
                sc, t = self.lookup_var(n.base.name)
                if sc is not None and t.known and t.base != "func" and (t.rank > 0 or t.base == "char"):
                    return True
        return False

    def _expr_binop(self, e: A.BinOp) -> Ex:
        op = e.op
        if op in ("&&", "||", "&", "|"):
            # a constant left side decides (Octave short-circuits & and | in conditions)
            lc = self.const_cond(e.left)
            if lc is None and isinstance(e.left, A.Index) and isinstance(e.left.base, A.Id) \
                    and e.left.base.name == "isfield" and self.lookup_var("isfield")[0] is None:
                lx = self.expr(e.left)
                lc = {".false.": False, ".true.": True}.get(lx.code)
            if lc is False and op in ("&&", "&"):
                return Ex(".false.", BOOL)
            if lc is True and op in ("||", "|"):
                return Ex(".true.", BOOL)
        if op in ("&&", "||"):
            l = self.cond_ex(e.left)
            if self.indexes_array(e.right):
                # Octave evaluates the right side only when needed (it may index past
                # an array's bounds, guarded by the left side): a logical temporary
                saved, self.pre = self.pre, []
                try:
                    r = self.cond_ex(e.right)
                    rpre = self.pre
                finally:
                    self.pre = saved
                if not (l.t.known and r.t.known):
                    return Ex("?", BOOL)
                tmp = self.temp_for(BOOL)
                self.pre.append(f"{tmp} = {l.code}")
                self.pre.append(f"if ({tmp if op == '&&' else '.not. ' + tmp}) then")
                self.pre.extend("   " + x for x in rpre)
                self.pre.append(f"   {tmp} = {r.code}")
                self.pre.append("end if")
                return Ex(tmp, BOOL)
            r = self.cond_ex(e.right)
            if not (l.t.known and r.t.known):
                return Ex("?", BOOL)
            if op == "&&":
                return Ex(f"{paren(l, P_AND)} .and. {paren(r, P_AND + 1)}", BOOL, P_AND)
            return Ex(f"{paren(l, P_OR)} .or. {paren(r, P_OR + 1)}", BOOL, P_OR)
        l = self.expr(e.left)
        r = self.expr(e.right)
        self._cur_binop = e
        if not (l.t.known and r.t.known):
            return unknown()
        if op in ("+", "-", ".*", "./", ".^", "==", "~=", "<", "<=", ">", ">=", "&", "|") \
                and l.t.rank == 1 and r.t.rank == 1 and l.t.orient != r.t.orient \
                and l.flex != r.flex:
            # A(v) of a matrix with one column (or row) at run time, and a vector: the
            # vector's orientation (Octave gives the column or row of A, not v's shape)
            if l.flex:
                l = Ex(l.code, T(l.t.base, 1, r.t.orient), l.prec)
            else:
                r = Ex(r.code, T(r.t.base, 1, l.t.orient), r.prec)
        if op in ("&", "|"):
            lb, rb = self.to_bool(l), self.to_bool(r)
            lb, rb, st = self.broadcast(lb, rb, op)
            if op == "&":
                return Ex(f"{paren(lb, P_AND)} .and. {paren(rb, P_AND + 1)}", self.shape_of(st, "bool"), P_AND)
            return Ex(f"{paren(lb, P_OR)} .or. {paren(rb, P_OR + 1)}", self.shape_of(st, "bool"), P_OR)
        if op in ("==", "~=", "<", "<=", ">", ">="):
            for a, b in ((e.left, e.right), (e.right, e.left)):
                flag = self.is_line_var(a)
                if flag and op in ("==", "~=") and not isinstance(b, A.Str):
                    # fgetl returned -1 at the end of the file
                    return Ex(f".not. {flag}" if op == "==" else flag, BOOL,
                              P_NOT if op == "==" else P_ATOM)
                if op in ("==", "~=") and isinstance(b, A.UnOp) and b.op == "-" \
                        and isinstance(b.operand, A.Num) and b.operand.text == "1" \
                        and (l if a is e.left else r).t.base == "char":
                    # a line read by fgetl in another function: -1 at the end of the file
                    return Ex(".not. last_line_ok" if op == "==" else "last_line_ok", BOOL,
                              P_NOT if op == "==" else P_ATOM)
            return self.compare(op, l, r)
        if l.t.base == "char" or r.t.base == "char":
            if op in ("&&", "||", "&", "|"):
                raise TranslateError(f"operator '{op}' on character data is not supported")
            # arithmetic uses the character codes
            l, r = (self.to_num(x) if x.t.base == "char" else x for x in (l, r))
        if op in ("+", "-", ".*", "./") and l.t.rank == 2 and r.t.rank == 2 \
                and "complex" not in (l.t.base, r.t.base) and any(
                    isinstance(x, A.Id) and x.name in self.scope.scalar_promoted
                    for x in (e.left, e.right)):
            # one operand may be a 1x1 matrix (a scalar assigned to it): expanded at run time
            fn = {"+": "ew_add", "-": "ew_sub", ".*": "ew_mul", "./": "ew_div"}[op]
            return Ex(f"{fn}({self.to_real(l).code}, {self.to_real(r).code})", mat("real"))
        if op in ("+", "-", ".*", "./") and l.t.rank == 1 and r.t.rank == 1 \
                and l.t.orient == r.t.orient \
                and "complex" not in (l.t.base, r.t.base) and self.scope.scalar_promoted and any(
                    isinstance(x, A.Id) and x.name in self.scope.scalar_promoted
                    and self.scope.vars.get(x.name, UNKNOWN).rank == 1
                    for x in walk_nodes([e.left, e.right])):
            # one operand may hold one value (a scalar assigned to it): expanded at run time
            o = {"+": "+", "-": "-", ".*": "*", "./": "/"}[op]
            return Ex(f'ew_v({self.to_real(l).code}, {self.to_real(r).code}, "{o}")',
                      T("real", 1, l.t.orient))
        if op in ("+", "-", ".*", "./") and {l.t.rank, r.t.rank} == {1, 2} \
                and all(x.t.base in ("int", "real", "bool") for x in (l, r)):
            # a vector and a matrix: Octave's broadcasting, by the shapes at run time
            # (the matrix may be a row or a column whose orientation varies)
            o = {"+": "+", "-": "-", ".*": "*", "./": "/"}[op]
            lm = self.as_matrix(self.to_real(self.to_num(l)))
            rm = self.as_matrix(self.to_real(self.to_num(r)))
            return Ex(f'bc_op({lm}, {rm}, "{o}")', mat("real"))
        if op in ("+", "-", "*", ".*"):
            rng = self.range_op(e, l, r)
            if rng is not None:
                return rng
        if op in ("+", "-"):
            l, r = self.arith_pair(l, r)
            l, r, st = self.broadcast(l, r, op)
            base = self.arith_base(l, r)
            folded = self.fold_complex(l, r, op)
            if folded is not None:
                return folded
            code = f"{paren(l, P_ADD)} {op} {paren(r, P_ADD + (1 if op == '-' else 0), right=True)}"
            return Ex(code, self.shape_of(st, base), P_ADD, neg=l.neg)
        if op in (".*",) or (op == "*" and (l.t.rank == 0 or r.t.rank == 0)):
            l, r = self.arith_pair(l, r)
            l, r, st = self.broadcast(l, r, op)
            base = self.arith_base(l, r)
            # a * (b * c) and a * (b / c) keep their parentheses: Octave evaluates them
            # as written, and Fortran would compute (a * b) * c
            code = f"{paren(l, P_MUL)} * {paren(r, P_MUL + 1, right=True)}"
            return Ex(code, self.shape_of(st, base), P_MUL)
        if op == "/" and r.t.rank == 1 and r.t.base in ("int", "real", "bool") \
                and l.t.base in ("int", "real", "bool") and l.t.rank <= 1:
            rr = self.to_real(self.to_num(r))
            ll = self.to_real(self.to_num(l))
            if l.t.rank == 0 and r.t.orient == "col":
                # a / v (v a column): the least-squares row a * v' / (v' * v)
                return Ex(f"{paren(ll, P_MUL)} * {paren(rr, P_MUL)} / dot_product({rr.code}, {rr.code})",
                          vec("real", "row"), P_MUL)
            if l.t.rank == 1 and l.t.orient == "row" and r.t.orient == "row":
                # u / v for rows: the least-squares scalar (u . v) / (v . v)
                return Ex(f"mrdiv_rows({ll.code}, {rr.code})", REAL)
        if op == "/" and r.t.rank == 1 and r.t.base in ("int", "real", "bool"):
            # otherwise a vector divisor must hold one element
            r = Ex(f"scalar_of({self.to_real(self.to_num(r)).code})", REAL)
        if op == "./" or (op == "/" and r.t.rank == 0):
            l, r = self.to_num(l), self.to_num(r)
            if l.t.base == "int" and r.t.base == "int":
                # integer / integer is real division in Octave
                if r.lit is not None:
                    r = self.to_real(r)
                else:
                    l = self.to_real(l)
            l, r, st = self.broadcast(l, r, op)
            code = f"{paren(l, P_MUL)} / {paren(r, P_MUL + 1, right=True)}"
            return Ex(code, self.shape_of(st, "complex" if "complex" in (l.t.base, r.t.base)
                                          else "real"), P_MUL)
        if op == ".\\" or (op == "\\" and l.t.rank == 0):
            return self.expr_binop(A.BinOp(op="./", left=e.right, right=e.left, line=e.line))
        if op == "*":
            return self.matmul(l, r)
        if op == "/":
            # mrdivide: x / A = (A.' \ x.').'
            l, r = self.lin_pair(l, r)
            b = l.t.base
            if r.t.rank == 2 and l.t.rank == 2:
                return Ex(f"transpose(solve(transpose({r.code}), transpose({l.code})))", mat(b))
            if r.t.rank == 2 and l.t.rank == 1:
                return Ex(f"solve(transpose({r.code}), {l.code})", vec(b, "row"))
            if l.t.rank <= 1 and r.t.rank <= 1:
                # u / v of vectors that hold one value each (as in Octave's code here)
                l1, r1 = self.one_value(l), self.one_value(r)
                l1, r1, st = self.broadcast(l1, r1, "./")
                base = "complex" if "complex" in (l1.t.base, r1.t.base) else "real"
                return Ex(f"{paren(l1, P_MUL)} / {paren(r1, P_MUL + 1, right=True)}",
                          T(base), P_MUL)
            if l.t.rank == 0 and r.t.rank == 2 and b != "complex":
                # x / A needs A to have one column, and so (x a scalar) one element:
                # Octave fails on a larger A when the division is made
                r = Ex(f"scalar_of({self.to_real(r).code})", REAL)
                l, r, st = self.broadcast(l, r, "./")
                return Ex(f"{paren(l, P_MUL)} / {paren(r, P_MUL + 1, right=True)}",
                          self.shape_of(st, "real"), P_MUL)
            raise TranslateError("unsupported operand shapes for '/'")
        if op == "\\":
            l, r = self.lin_pair(l, r)
            if l.t.rank == 2 and r.t.rank == 0:
                # A \ s: a right-hand side of one value (A one row, or one by one)
                return Ex(f"solve({l.code}, [{r.code}])", vec(l.t.base, "col"))
            if l.t.rank == 2:
                b = l.t.base
                t = vec(b, "col") if r.t.rank == 1 else mat(b)
                return Ex(f"solve({l.code}, {r.code})", t)
            if l.t.rank == 0 and l.t.base in ("int", "real", "complex", "bool"):
                # a \ x with a scalar a is x / a
                return self._expr_binop(A.BinOp("/", e.right, e.left, e.line))
            if l.t.rank == 1 and l.t.orient == "col" and r.t.rank in (1, 2) \
                    and l.t.base in ("int", "real", "bool") and r.t.base in ("int", "real", "bool"):
                # a column v \ x: least squares with v as an n x 1 matrix
                lm = f"col_mat({self.to_real(self.to_num(l)).code})"
                rr = self.to_real(self.to_num(r))
                if r.t.rank == 1:
                    return Ex(f"scalar_of(solve({lm}, {rr.code}))", REAL)
                return Ex(f"solve({lm}, {rr.code})", mat("real"))
            if l.t.rank == 1:
                # v \ x with a vector v ('text'\n): Octave fails when this is reached
                return Ex('error_value("operator \\: nonconformant arguments")', REAL)
            raise TranslateError("unsupported operand shapes for '\\'")
        if op == ".^" or (op == "^" and l.t.rank == 0 and r.t.rank == 0):
            return self.power(l, r, op)
        if op == "^" and l.t.rank == 1 and r.t.rank == 0 and l.t.base in ("int", "real", "bool"):
            # v^k needs a square matrix or a scalar: a one-element vector here
            return self.power(Ex(f"scalar_of({self.to_real(self.to_num(l)).code})", REAL), r, op)
        if op == "^":
            if l.t.rank == 2 and r.t.rank == 0:
                l = self.to_num(l)
                if l.t.base != "complex":
                    l = self.to_real(l)
                return Ex(f"mpower({l.code}, {self.to_int(r).code})", mat(l.t.base))
            if l.t.rank == 0 and r.t.rank == 1 and r.t.base in ("int", "real", "bool"):
                # x^v needs a one-element v (Octave fails otherwise when it is computed)
                return self.power(l, Ex(f"scalar_of({self.to_real(self.to_num(r)).code})",
                                        REAL), op)
            if l.t.rank <= 1 and r.t.rank <= 1:
                # u^v of vectors: both must hold one value
                return self.power(self.one_value(l), self.one_value(r), op)
            raise TranslateError("unsupported operand shapes for '^'")
        raise TranslateError(f"unsupported operator {op}")

    def power(self, l: Ex, r: Ex, op: str) -> Ex:
        l, r = self.to_num(l), self.to_num(r)
        if l.lit is not None and r.lit is not None and l.t.base == r.t.base == "int" \
                and 0 <= int(r.lit) <= 1100:
            # fold n^k of integer literals; a value beyond 32 bits is a double
            v = int(l.lit) ** int(r.lit)
            if abs(v) < 2**31:
                return Ex(str(v), INT, P_ATOM, lit=str(v))
            if abs(v) < 10**300:
                return Ex(real_literal(repr(float(v))), REAL)
        if r.t.base == "int" and r.lit is not None and r.lit.lstrip("-").isdigit() \
                and "complex" not in (l.t.base,) and (l.t.base == "real" or int(r.lit) < 0
                                                      or l.t.base in ("bool",)) \
                and int(r.lit) not in (0, 1, 2):
            # x^k is Octave's pow(): rounded once (x**k rounds at each product)
            k = -int(r.lit) if r.neg and not r.lit.startswith("-") else int(r.lit)
            if k not in (0, 1, 2):
                lr = self.to_real(l)
                return Ex(f"ipow({lr.code}, {k})", T("real", lr.t.rank, lr.t.orient))
        int_exp_ok = r.t.base == "int" and r.lit is not None
        neg_lit = False
        if r.t.base == "int" and r.lit is not None:
            try:
                neg_lit = int(r.lit) < 0
            except ValueError:
                neg_lit = False
        if r.t.base == "int" and r.lit is not None and r.neg:
            neg_lit = True
        if neg_lit:
            # x^-k is computed by pow() in Octave (and 2^-3 is not an integer)
            l = self.to_real(l)
            r = Ex(real_literal(str(float(int(r.lit)))) if r.lit.lstrip("-").isdigit()
                   else f"real({r.code}, dp)", REAL, P_ATOM)
        elif l.t.base == "int" and not int_exp_ok:
            l = self.to_real(l)
        if r.t.base == "real" and l.t.base == "int":
            l = self.to_real(l)
        # x^2 with integer literal exponent stays x**2
        l2, r2, st = self.broadcast(l, r, op)
        base = "int" if l.t.base == "int" and r.t.base == "int" else "real"
        if "complex" in (l.t.base, r.t.base):
            base = "complex"
        if r.t.base == "real" and r.code == "0.5_dp":
            return Ex(f"sqrt({l2.code})", self.shape_of(st, "real"))
        if base == "real" and r.t.base == "int" and r.lit is None:
            # an integer exponent known at run time
            return Ex(f"ipow({l2.code}, {r2.code})", self.shape_of(st, "real"))
        if base == "real" and r.t.base == "real" and l.t.base == "real":
            # Octave computes x^y by std::pow(double, int) when y has an integer value
            return Ex(f"rpow({l2.code}, {r2.code})", self.shape_of(st, "real"))
        code = f"{paren(l2, P_POW + 1)}**{paren(r2, P_POW + 1, right=True)}"
        return Ex(code, self.shape_of(st, base), P_POW)

    def one_value(self, x: Ex) -> Ex:
        """The one value of a scalar or a one-element vector."""
        if x.t.rank == 0:
            return x
        if x.t.base == "complex":
            return Ex(f"sum({x.code})", T("complex"))
        return Ex(f"scalar_of({self.to_real(self.to_num(x)).code})", REAL)

    def lin_pair(self, l: Ex, r: Ex):
        """Operands of a linear solve: both real or both complex."""
        l, r = self.to_num(l), self.to_num(r)
        if "complex" in (l.t.base, r.t.base):
            return self.to_complex(l), self.to_complex(r)
        return self.to_real(l), self.to_real(r)

    def matmul(self, l: Ex, r: Ex) -> Ex:
        l, r = self.coerce_pair(l, r)
        base = self.arith_base(l, r)
        lt, rt = l.t, r.t
        if lt.rank == 2 and rt.rank == 2:
            if base == "real":
                return Ex(f"gemm_o({l.code}, {r.code})", mat(base))
            return Ex(f"matmul({l.code}, {r.code})", mat(base))
        if lt.rank == 2 and rt.rank == 1:
            if rt.orient == "row":
                return Ex(f"matmul({l.code}, row_mat({r.code}))", mat(base))
            if base == "real":
                tr = re.fullmatch(r"transpose\((\w+)\)", l.code)
                if tr:
                    # a' * x: OpenBLAS's dgemv ("T") order, as Octave
                    return Ex(f"gemv_t({tr.group(1)}, {r.code})", vec(base, "col"))
                # BLAS dgemv's order of summation, as Octave
                return Ex(f"gemv_n({l.code}, {r.code})", vec(base, "col"))
            return Ex(f"matmul({l.code}, {r.code})", vec(base, "col"))
        if lt.rank == 1 and rt.rank == 2:
            if lt.orient == "col":
                return Ex(f"matmul(col_mat({l.code}), {r.code})", mat(base))
            if base == "real":
                # x' * a: dgemv ("T") of a
                return Ex(f"gemv_t({r.code}, {l.code})", vec(base, "row"))
            return Ex(f"matmul({l.code}, {r.code})", vec(base, "row"))
        if lt.rank == 1 and rt.rank == 1:
            if lt.orient == "row" and rt.orient == "col":
                if base == "complex":
                    # dot_product would conjugate its first argument
                    return Ex(f"sum({paren(l, P_MUL)} * {paren(r, P_MUL)})", T(base))
                if base == "real":
                    # BLAS ddot's order of summation, as Octave
                    return Ex(f"blas_dot({l.code}, {r.code})", T(base))
                return Ex(f"dot_product({l.code}, {r.code})", T(base))
            if lt.orient == "col" and rt.orient == "row":
                return Ex(f"outer({l.code}, {r.code})", mat(base))
            if base in ("real", "int"):
                # legal in Octave only when the vectors have one element each
                return Ex(f"scalar_product({self.to_real(l).code}, {self.to_real(r).code})",
                          REAL)
            if base == "complex":
                return Ex(f"scalar_product_z({self.to_complex(l).code}, {self.to_complex(r).code})",
                          T("complex"))
            raise TranslateError("matrix product of two vectors with the same orientation")
        raise TranslateError("unsupported operands for '*'")

    def compare(self, op: str, l: Ex, r: Ex) -> Ex:
        fop = {"==": "==", "~=": "/=", "<": "<", "<=": "<=", ">": ">", ">=": ">="}[op]
        if l.t.base == "char" and r.t.base == "char" and op not in ("==", "~="):
            # compare character codes, element by element
            return self.compare(op, self.to_num(l), self.to_num(r))
        if l.t.base == "char" and r.t.base == "char" and l.t.rank == 0 and r.t.rank == 0 \
                and (l.t == CHAR1) != (r.t == CHAR1):
            # one character against a string: element by element
            return self.compare(op, self.to_num(l), self.to_num(r))
        if l.t.base == "char" and r.t.base == "char" and l.t.rank == 0 and r.t.rank == 0:
            # Octave compares character by character: a logical row (if/while take all of it)
            ne = ".true." if op == "~=" else ".false."
            return Ex(f"char_eq_v({l.code}, {r.code}, {ne})", vec("bool", "row"))
        if l.t.base == "char" and r.t.base == "char":
            return Ex(f"{paren(l, P_CAT)} {fop} {paren(r, P_CAT)}", BOOL, P_REL)
        if l.t.base == "bool" and r.t.base == "bool" and op in ("==", "~="):
            l2, r2, st = self.broadcast(l, r, op)
            fop2 = ".eqv." if op == "==" else ".neqv."
            return Ex(f"{paren(l2, P_AND + 1)} {fop2} {paren(r2, P_AND + 1)}", self.shape_of(st, "bool"), 0)
        l, r = self.arith_pair(l, r)
        if op not in ("==", "~=") and "complex" in (l.t.base, r.t.base):
            # Octave orders complex numbers by their real parts
            if l.t.base == "complex":
                l = Ex(f"real({l.code})", T("real", l.t.rank, l.t.orient))
            if r.t.base == "complex":
                r = Ex(f"real({r.code})", T("real", r.t.rank, r.t.orient))
        l, r, st = self.broadcast(l, r, op)
        return Ex(f"{paren(l, P_ADD)} {fop} {paren(r, P_ADD)}", self.shape_of(st, "bool"), P_REL)

    def cond_ex(self, e) -> Ex:
        """Operand of && / ||: a logical scalar."""
        ex = self.expr(e)
        if not ex.t.known:
            return ex
        b = self.to_bool(ex)
        if ex.t.rank > 0:
            return Ex(f"all({b.code})", BOOL)
        return b

    def expr_unop(self, e: A.UnOp) -> Ex:
        if e.op == "-" and self.is_sparse_node(e.operand):
            self.sparse_ok(e.operand)
            x = self.expr(e.operand)
            if x.t.base == "sparse":
                return Ex(f"sp_scale({x.code}, -1.0_dp, .false.)", SPARSE)
            return self.expr_unop(A.UnOp(e.op, A.Pre(x, e.line), e.line))
        x = self.expr(e.operand)
        if not x.t.known:
            return x
        if e.op == "!":
            b = self.to_bool(x)
            return Ex(f".not. {paren(b, P_NOT + 1)}", b.t, P_NOT)
        if e.op == "-":
            x = self.to_num(x)
            if x.t.base == "char":
                raise TranslateError("negation of character data")
            m = re.fullmatch(r"\((-?)([0-9.e-]+_dp), (-?)([0-9.e-]+_dp)\)", x.code)
            if m and x.t.base == "complex":
                # fold -(a, b) into (-a, -b)
                re_s = ("" if m.group(1) else "-") + m.group(2)
                im_s = ("" if m.group(3) else "-") + m.group(4)
                re_s = re_s.lstrip("-") if re_s.lstrip("-") == "0.0_dp" else re_s
                im_s = im_s.lstrip("-") if im_s.lstrip("-") == "0.0_dp" else im_s
                return Ex(f"({re_s}, {im_s})", x.t)
            lit = None
            code = f"-{paren(x, P_MUL)}"
            return Ex(code, x.t, P_ADD, neg=True, lit=lit,
                      rinc=f"(-{x.rinc})" if x.rinc is not None else None)
        return x

    # ------------------------------------------------------------ ranges and matrices
    def range_bound(self, ex: Ex) -> Ex:
        """A colon operand: Octave uses the first element of an array."""
        if ex.t.known and ex.t.rank > 0 and ex.t.base in ("int", "real", "bool"):
            base = "int" if ex.t.base in ("int", "bool") else "real"
            return Ex(f"first_of({self.to_num(ex).code})", T(base))
        return ex

    def expr_range(self, e: A.Range) -> Ex:
        start = self.range_bound(self.expr(e.start))
        stop = self.range_bound(self.expr(e.stop))
        step = self.range_bound(self.expr(e.step)) if e.step is not None else None
        if not (start.t.known and stop.t.known and (step is None or step.t.known)):
            return unknown()
        ints = start.t.base in ("int", "bool") and stop.t.base in ("int", "bool") and (
            step is None or step.t.base in ("int", "bool"))
        if ints:
            args = [self.to_num(start).code, self.to_num(stop).code]
            if step is not None:
                args.insert(1, self.to_num(step).code)
            inc = "1" if step is None else args[1]
            return Ex(f"colon({', '.join(args)})", vec("int"),
                      rinc=inc if inc.isdigit() else f"({inc})")
        args = [self.to_real(start).code, self.to_real(stop).code]
        if step is not None:
            args.insert(1, self.to_real(step).code)
        inc = "1.0_dp" if step is None else args[1]
        return Ex(f"colon({', '.join(args)})", vec("real"),
                  rinc=inc if inc[0].isdigit() else f"({inc})")

    def expr_matrix(self, e: A.Matrix) -> Ex:
        if len(e.rows) == 1 and len(e.rows[0]) == 1 and self.cs_list(e.rows[0][0]) is not None:
            c = self.expr(self.cs_list(e.rows[0][0]))
            if not c.t.known:
                return unknown()
            if c.t.base != "cell":
                raise TranslateError("{:} of a value that is not a cell array")
            item = self.canon(c.t.item) if c.t.item is not None else UNKNOWN
            if item.base == "char":
                return Ex(f"cat_str({c.code})", CHAR)
            if item.base == "real":
                return Ex(f"cat_num({c.code})", vec("real"))
            raise TranslateError("[c{:}] needs a cell array of strings or of numbers")
        rows = []
        for row in e.rows:
            items = []
            for x in row:
                if isinstance(x, A.Matrix) and not x.rows:
                    continue
                ex = self.expr(x)
                if ex.t.base == "empty":
                    continue
                items.append(ex)
            if items:
                rows.append(items)
        if not rows:
            return Ex("[real(dp) ::]", EMPTY)
        allx = [x for row in rows for x in row]
        if any(not x.t.known for x in allx):
            return unknown()
        if any(x.t.base == "char" for x in allx) and len(rows) > 1:
            if any(len(r) == 1 and r[0].t == CHARMAT for r in rows):
                # [M; s] with M a character matrix: stack its rows and the strings
                pieces = [r[0].code if len(r) == 1 and r[0].t == CHARMAT else self.char_row(r).code
                          for r in rows]
                code = pieces[0]
                for pc in pieces[1:]:
                    code = f"char_vcat({code}, {pc})"
                return Ex(code, CHARMAT)
            return self.char_matrix([self.char_row(r) for r in rows], e.rows)
        if any(x.t.base == "cell" for x in allx) and len(rows) == 1 \
                and all(x.t.base in ("cell", "char") for x in allx):
            # [c, 'text']: the text is one more element of the cell array
            t0 = None
            codes = []
            for x in allx:
                if x.t.base == "char":
                    codes.append(f"[{self.cell_values([x], CHAR)[0]}]")
                    xt = T("cell", 1, "row", None, CHAR)
                else:
                    codes.append(x.code)
                    xt = x.t
                t0 = xt if t0 is None else self.join_t(t0, xt)
            return Ex(self.nest("cell_cat", codes), t0)
        if any(x.t.base == "char" for x in allx):
            parts = []
            for x in allx:
                if x.t.base == "char":
                    parts.append(paren(x, P_CAT))
                elif x.t.rank == 0:
                    parts.append(f"achar({self.to_int(x).code})")
                else:
                    raise TranslateError("concatenation of characters and numeric arrays")
            return Ex(" // ".join(parts), CHAR, P_CAT)
        if any(x.t.base == "func" for x in allx):
            raise TranslateError("arrays of function handles are not supported")
        if any(x.t.base in ("struct", "cell") for x in allx):
            if all(x.t.base == allx[0].t.base for x in allx) and len(rows) == 1:
                if allx[0].t.base == "cell":
                    t0 = allx[0].t
                    for x in allx[1:]:
                        t0 = self.join_t(t0, x.t)
                    return Ex(self.nest("cell_cat", [x.code for x in allx]), t0)
                t0 = self.canon(allx[0].t)
                for x in allx[1:]:
                    t0 = self.join_t(t0, x.t)
                return Ex(f"[{', '.join(x.code for x in allx)}]", T("struct", 1, "row", t0.target))
            raise TranslateError("concatenation of structs or cells with other values")
        bases = {x.t.base for x in allx}
        base = ("complex" if "complex" in bases else "real" if "real" in bases
                else "int" if "int" in bases else "bool")
        allx_conv = {id(x): self.to_base(x, base) if x.t.base != base else x for x in allx}
        rows = [[allx_conv[id(x)] for x in row] for row in rows]
        if len(rows) == 1 and len(rows[0]) == 1:
            return rows[0][0]
        # one row
        if len(rows) == 1:
            row = rows[0]
            if all(x.t.rank == 0 or (x.t.rank == 1 and x.t.orient == "row") for x in row):
                return Ex(f"[{', '.join(x.code for x in row)}]", vec(base, "row"))
            if all(x.t.rank == 1 and x.t.orient == "col" for x in row) and len(row) > 1 or True:
                mats = [self.as_matrix(x) for x in row]
                return Ex(self.nest("hcat", mats), mat(base))
        # one column
        if all(len(r) == 1 for r in rows):
            col = [r[0] for r in rows]
            if all(x.t.rank == 0 or (x.t.rank == 1 and x.t.orient == "col") for x in col):
                return Ex(f"[{', '.join(x.code for x in col)}]", vec(base, "col"))
        # all scalars, rectangular
        ncols = {len(r) for r in rows}
        if all(x.t.rank == 0 for r in rows for x in r) and len(ncols) == 1:
            nc = ncols.pop()
            vals = ", ".join(x.code for r in rows for x in r)
            return Ex(f"reshape([{vals}], [{len(rows)}, {nc}], order=[2, 1])", mat(base))
        row_mats = []
        for r in rows:
            if all(x.t.rank == 0 or (x.t.rank == 1 and x.t.orient == "row") for x in r):
                row_mats.append(f"row_mat([{', '.join(x.code for x in r)}])")
            else:
                row_mats.append(self.nest("hcat", [self.as_matrix(x) for x in r]))
        return Ex(self.nest("vcat", row_mats), mat(base))

    def as_matrix(self, x: Ex) -> str:
        if x.t.rank == 2:
            return x.code
        if x.t.rank == 1:
            return f"{'col' if x.t.orient == 'col' else 'row'}_mat({x.code})"
        return f"reshape([{x.code}], [1, 1])"

    def nest(self, fn: str, items: list[str]) -> str:
        if len(items) == 1:
            return items[0]
        code = f"{fn}({items[0]}, {items[1]})"
        for it in items[2:]:
            code = f"{fn}({code}, {it})"
        return code

    # ------------------------------------------------------------ indexing and calls
    def expr_index(self, e: A.Index) -> Ex:
        base = e.base
        if isinstance(base, A.Id):
            name = base.name
            sc, t = self.lookup_var(name)
            if sc is not None:
                if t.base == "func":
                    return self.call_handle(t.target, e.args, name, sc)
                if t == FORMULA:
                    return self.call_formula(Ex(sc.fname(name), t), e.args)
                if len(e.args) > 2:
                    e = A.Index(base=e.base, args=trailing_ones_dropped(e.args), line=e.line)
                if self.canon(t).base == "sparse":
                    # a(i, j) of a sparse matrix; any other subscript: a full matrix
                    if len(e.args) == 2 and not any(isinstance(n, (A.Colon, A.Range, A.End))
                                                    for n in walk_nodes(e.args)):
                        i, j = (self.expr(a) for a in e.args)
                        if i.t.known and j.t.known and i.t.rank == 0 and j.t.rank == 0 \
                                and i.t.base in ("int", "real", "bool") and j.t.base in ("int", "real", "bool"):
                            return Ex(f"sp_get({sc.fname(name)}, {self.to_int(i).code}, "
                                      f"{self.to_int(j).code})", REAL)
                    self.deny_sparse(sc, name)
                    return unknown()
                if not t.known:
                    for a in e.args:
                        if not isinstance(a, (A.Colon, A.End)):
                            self.end_ctx.append(("?", UNKNOWN, 0, len(e.args)))
                            try:
                                self.expr(a)
                            except TranslateError:
                                pass
                            finally:
                                self.end_ctx.pop()
                    return unknown()
                return self.index_value(Ex(sc.fname(name), t), e.args)
            if name in self.SPARSE_QUERIES and e.args and name not in self.functions \
                    and self.is_sparse_node(e.args[0]):
                q, x = self.sparse_query(name, e.args)
                if q is not None:
                    return q
                e = A.Index(base=e.base, args=[A.Pre(x, e.line)] + list(e.args[1:]), line=e.line)
            self._call_node = e
            return self.call_function(name, e.args, e)
        if isinstance(base, A.CellIndex):
            # c{k}(i): index the cell element's value like any other array
            cx = self.expr(base)
            if not cx.t.known:
                return unknown()
            if cx.t.base in ("func", "struct", "cell"):
                raise TranslateError("indexing this kind of cell element is not supported")
            if not cx.code.replace("_", "").replace("%", "").isalnum():
                tmp = self.temp_for(cx.t)
                self.pre.append(f"{tmp} = {cx.code}")
                cx = Ex(tmp, cx.t)
            return self.index_value(cx, e.args)
        if isinstance(base, A.Field):
            # s.f(i): index the field's value like any other array
            fx = self.expr(base)
            if not fx.t.known:
                return unknown()
            if fx.t.base in ("func", "struct", "cell"):
                raise TranslateError("indexing this kind of struct field is not supported")
            if len(e.args) > 2:
                e = A.Index(base=e.base, args=trailing_ones_dropped(e.args), line=e.line)
            return self.index_value(fx, e.args)
        if isinstance(base, (A.AnonFunc, A.FuncHandle)):
            raise TranslateError("calling an anonymous function where it is written is not supported")
        # f(x)(i), [1 2; 3 4](:), (a + b)(k): Octave indexes the value of any expression
        bx = self.expr(base)
        if not bx.t.known:
            return unknown()
        if bx.t.base in ("func", "struct", "cell"):
            raise TranslateError("indexing the result of this expression is not supported")
        if not bx.code.replace("%", "").replace("_", "").isalnum():
            # (a function call looks like an array element: always a temporary)
            tmp = self.temp_for(bx.t)
            self.pre.append(f"{tmp} = {bx.code}")
            bx = Ex(tmp, bx.t)
        if len(e.args) > 2:
            e = A.Index(base=e.base, args=trailing_ones_dropped(e.args), line=e.line)
        return self.index_value(bx, e.args)

    def subs3(self, v: str, t: T, args: list):
        subs, kinds = [], []
        for d, a in enumerate(args):
            self.end_ctx.append((v, t, d, len(args)))
            try:
                code, kind = self.subscript(a)
            finally:
                self.end_ctx.pop()
            if kind == "mask":
                mt = getattr(self, "last_mask_type", None)
                if mt is not None and (mt.rank == 1 or len(args) == 2 and d == 1):
                    # a logical vector (or, last of two subscripts, a logical matrix
                    # over the folded dimensions): the positions of its true elements
                    code, kind = (f"find({code})" if mt.rank == 1 else
                                  f"find(reshape({code}, [size({code})]))"), "vector"
                else:
                    raise TranslateError("logical subscripts of a 3-D array are not supported")
            subs.append(code)
            kinds.append(kind)
        return subs, kinds

    def index3(self, v: str, t: T, args: list) -> Ex:
        """a(i, j, k), a(:, :, k), a(:) and a(k) of a 3-D array."""
        nd = len(args)
        if nd == 1:
            if isinstance(args[0], A.Colon):
                return Ex(f"reshape({v}, [size({v})])", T(t.base, 1, "col"))
            subs, kinds = self.subs3(v, t, args)
            if kinds[0] == "scalar":
                return Ex(f"get_linear3({v}, {subs[0]})", T(t.base))
            if kinds[0] == "vector" and t.base == "real":
                return Ex(f"get_linear3({v}, {subs[0]})", T("real", 1, "col"))
            raise TranslateError("vector linear indexing of a 3-D array is not supported")
        if nd == 2:
            # a(i, j) of a 3-D array: the first page (a trailing 1 was dropped)
            args = list(args) + [A.Num("1")]
            nd = 3
        if nd != 3:
            raise TranslateError("a 3-D array needs one or three subscripts")
        subs, kinds = self.subs3(v, t, args)
        free = [d for d, k in enumerate(kinds) if k != "scalar"]
        code = f"{v}({', '.join(subs)})"
        if not free:
            return Ex(code, T(t.base))
        if len(free) == 1:
            return Ex(code, T(t.base, 1, "row" if free[0] == 1 else "col"))
        if len(free) == 2:
            # a(:, :, k) is a matrix; a(i, :, :) and a(:, j, :) are taken as squeezed
            return Ex(code, T(t.base, 2))
        return Ex(code, T(t.base, 3))

    def assign3(self, scope, name: str, tgt: A.Index, rhs, line: int):
        """a(i, j, k) = v and section assignments of a 3-D array."""
        ex = self.expr(rhs)
        if not ex.t.known:
            return
        if ex.t.base not in ("int", "real", "bool"):
            raise TranslateError("3-D arrays of this kind are not supported")
        old = scope.vars.get(name, UNKNOWN)
        base = ex.t.base if not old.known or old.base == "empty" else old.base
        if base == "int":
            base = "real"       # 3-D arrays of numbers are real (they can grow)
        if old.known and old.base not in ("empty",) and old.rank != 3 \
                and old.base not in ("int", "real", "bool"):
            raise TranslateError(f"'{name}' is used both as a 3-D array and otherwise")
        # a matrix given a further page (a(:, :, 2) = B) becomes a 3-D array
        self.set_var(scope, name, T(base, 3), line)
        t = self.canon(scope.vars[name])
        v = scope.fname(name)
        subs, kinds = self.subs3(v, t, tgt.args)
        lines = []
        page = tgt.args[2]
        if name not in scope.grow_vars and t.base == "real" \
                and not isinstance(page, A.Colon) and isinstance(tgt.args[0], A.Colon) \
                and isinstance(tgt.args[1], A.Colon):
            # a(:, :, k) = B may add pages
            kk = self.to_int(self.expr(page)).code if not isinstance(page, A.Range) else None
            if kk is not None:
                if not kk.isdigit():
                    # the page number may depend on the size: fix it before growing
                    tmp = self.temp_for(INT)
                    lines.append(f"{tmp} = {kk}")
                    kk = tmp
                    subs[2] = tmp
                lines.append(f"if (allocated({v})) call ensure_size({v}, size({v}, 1), "
                             f"size({v}, 2), {kk})")
        if all(k in ("colon", "scalar", "range") for k in kinds) and t.base == "real" \
                and ex.t.rank <= 2:
            # a(i, j, :) = B (any mix of indices, ranges and ':') when a does not exist
            # yet: its extent from the subscripts, and from B for each ':'
            if ex.t.rank >= 1 and not re.fullmatch(r"\w+", ex.code):
                tmp = self.temp_for(ex.t)
                self.flush_pre()
                self.emit(f"{tmp} = {ex.code}")
                ex = Ex(tmp, ex.t)
            free = [d for d, k in enumerate(kinds) if k != "scalar"]
            dims = []
            for d, (a, code, k) in enumerate(zip(tgt.args, subs, kinds)):
                if k == "scalar":
                    dims.append(code)
                elif k == "range":
                    dims.append(split_top(code)[1] if a.step is None else None)
                elif ex.t.rank == 0:
                    dims.append("1")
                elif ex.t.rank == 1:
                    dims.append(f"size({ex.code})")
                else:
                    dims.append(f"size({ex.code}, {min(free.index(d), 1) + 1})")
            if None not in dims:
                lines.append(f"if (.not. allocated({v})) allocate({v}({', '.join(dims)}), "
                             f"source=0.0_dp)")
            if name in scope.grow_vars and kinds == ["colon", "colon", "scalar"]:
                lines.append(f"call ensure_size({v}, size({v}, 1), size({v}, 2), {subs[2]})")
        if name in scope.grow_vars:
            bounds = []
            for a, code, k in zip(tgt.args, subs, kinds):
                if k == "scalar":
                    bounds.append(code)
                elif k == "range" and a.step is None:
                    bounds.append(self.to_int(self.range_bound(self.expr(a.stop))).code)
                elif k == "vector":
                    bounds.append(f"maxval({code})")
                else:
                    bounds = None
                    break
            if bounds is not None:
                lines.append(f"call ensure_size({v}, {', '.join(bounds)})")
        val = ex if ex.t.base == t.base else self.to_base(ex, t.base)
        code = f"{v}({', '.join(subs)})"
        rs = sum(1 for k in kinds if k != "scalar")
        vc = val.code
        if val.t.rank not in (0, rs):
            vc = f"reshape({vc}, shape({code}))"
        if self.mode == "emit":
            self.flush_pre()
            for ln in lines + [f"{code} = {vc}"]:
                self.emit(ln)

    def call_formula(self, f: Ex, args: list) -> Ex:
        """f(x, ...) for a formula made by str2func at run time."""
        exs = [self.to_real(self.to_num(self.expr(a))) for a in args]
        if any(not x.t.known for x in exs):
            return unknown()
        if not 1 <= len(exs) <= 3:
            raise TranslateError("a formula is called with 1 to 3 arguments")
        if any(x.t.rank == 2 for x in exs):
            raise TranslateError("a formula of a matrix is not supported")
        vecs = [x for x in exs if x.t.rank == 1]
        if not vecs:
            return Ex(f"formula_s({f.code}, {', '.join(x.code for x in exs)})", REAL)
        codes = [x.code if x.t.rank == 1 else f"[{x.code}]" for x in exs]
        return Ex(f"formula_v({f.code}, {', '.join(codes)})", T("real", 1, vecs[0].t.orient))

    def index_value(self, b: Ex, args: list) -> Ex:
        if b.t.base == "empty" and args and self.mode == "infer":
            # x = [] later grown into a matrix: index it as one (so that x(:, j)
            # is a column, as it will be once x holds values); x(:, :, k) as 3-D
            b = Ex(b.code, T("real", 3) if len(args) == 3 else mat("real"))
        t = b.t
        v = b.code
        nd = len(args)
        if nd == 0:
            return b
        if t.rank == 3:
            return self.index3(v, t, args)
        if nd > 2 and t.rank == 0 and t.base in ("int", "real", "bool", "complex"):
            # x(1, 1, 1) of a scalar
            return b
        if nd == 3 and t.rank in (1, 2) and t.base in ("int", "real", "bool", "complex") \
                and not isinstance(args[2], A.Range):
            # x(i, j, k) of a 2-D array: page k must be 1 (Octave's error otherwise)
            k3 = args[2]
            if not isinstance(k3, A.Colon):
                kx = self.expr(k3)
                if kx.t.rank == 0:
                    self.pre.append(f"if ({self.to_int(kx).code} /= 1) call error_stop("
                                    f"\"index (_,_,{'{'}k{'}'}): out of bound; value out of bound 1\")")
            return self.index_value(b, args[:2])
        if nd > 2:
            raise TranslateError("arrays with more than two dimensions are not supported")
        if t.base == "cell" and t.rank == 2:
            return self.cell2_index(v, t, args)
        if t.base == "char" and t.rank == 2:
            return self.charmat_index(v, t, args)
        if t.base == "char":
            if nd == 2:
                # s(1, :) on a string
                a = args[1]
            else:
                a = args[0]
            self.end_ctx.append((v, t, 0, 1))
            try:
                if isinstance(a, A.Colon):
                    return b
                if not isinstance(a, A.Range) or a.step is not None:
                    # an index vector (or a strided range such as end:-1:1)
                    ex = self.expr(a)
                    if ex.t.rank > 0:
                        return Ex(f"char_elems({v}, {self.to_int(ex).code})", CHAR)
                sub = self.char_subscript(v, a)
            finally:
                self.end_ctx.pop()
            one = not isinstance(a, A.Range)
            return Ex(f"{v}({sub})", CHAR1 if one else CHAR)
        subs = []
        kinds = []
        for d, a in enumerate(args):
            self.end_ctx.append((v, t, d, nd))
            try:
                code, kind = self.subscript(a)
            finally:
                self.end_ctx.pop()
            subs.append(code)
            kinds.append(kind)
        if t.rank == 0 and nd == 1 and kinds[0] == "vector" and t.base in ("int", "real", "bool"):
            # x(idx) of a scalar: as many copies as idx has elements (none for idx = [])
            return Ex(f"spread({v}, 1, size({subs[0]}))", vec(t.base, "row"))
        if t.rank == 0 and nd == 1 and kinds[0] == "mask" and t.base in ("int", "real", "bool"):
            return Ex(f"pack([{v}], {subs[0]})", vec(t.base, "row"))
        if t.rank == 0:
            return b
        if t.rank == 1:
            if nd == 2 and t.base in ("int", "real", "bool", "complex"):
                # v(:, ones(1, n)) of a column (v(ones(n, 1), :) of a row): copies of v
                single = 1 if t.orient != "row" else 0
                if kinds[single] == "vector":
                    other = 1 - single
                    if kinds[other] == "colon":
                        part = v
                    elif kinds[other] == "scalar":
                        part = f"[{v}({subs[other]})]"
                    else:
                        part = f"{v}({range_to_vector(subs[other], kinds[other])})"
                    n = f"size({subs[single]})"
                    dim = 2 if single == 1 else 1
                    return Ex(f"spread({part}, {dim}, {n})", T(t.base, 2))
            if nd == 2:
                sub = self.vector_2d_sub(t, subs, kinds, args)
                d_used = 1 if t.orient == "row" else 0
                kind = kinds[d_used] if subs[d_used] == sub else kinds[1 - d_used]
                subs, kinds = [sub], [kind]
            k = kinds[0]
            if k == "scalar" and t.base == "cell":
                return Ex(f"{v}({subs[0]}:{subs[0]})", t)
            if k == "scalar":
                return Ex(f"{v}({subs[0]})", t.elem())
            if k == "colon":
                # v(:) is a column; v(1, :) of a row (v(:, 1) of a column) is v itself
                return Ex(v, T(t.base, 1, "col" if nd == 1 else t.orient))
            if k == "mask":
                mt = getattr(self, "last_mask_type", None)
                if mt is not None and mt.rank == 2:
                    # a logical matrix (one row or column at run time) picks elements
                    # of a vector: its elements in column order
                    return Ex(f"pack({v}, reshape({subs[0]}, [size({subs[0]})]))", t)
                return Ex(f"pack({v}, {subs[0]})", t)
            m = _matrix_subscript(subs[0]) if k == "vector" and nd == 1 else None
            if m is not None and t.base in ("int", "real", "bool", "complex"):
                # indexed by a matrix: the result has the index's shape
                return Ex(f"reshape({v}({subs[0]}), shape({m}))", T(t.base, 2))
            return Ex(f"{v}({subs[0]})", t)
        # rank 2
        if nd == 1:
            k = kinds[0]
            if k == "colon":
                return Ex(f"reshape({v}, [size({v})])", T(t.base, 1, "col"))
            if k == "mask":
                mt = getattr(self, "last_mask_type", None)
                if mt is not None and mt.rank == 1 and t.base in ("int", "real", "bool", "complex"):
                    # a logical vector picks among the first elements in column order
                    tmp = self.temp_for(T(t.base, 1, "col"))
                    self.pre.append(f"{tmp} = reshape({v}, [size({v})])")
                    return Ex(f"pack({tmp}(1:size({subs[0]})), {subs[0]})", T(t.base, 1, "col"))
                return Ex(f"pack({v}, {subs[0]})", T(t.base, 1, "col"))
            if k == "scalar":
                return Ex(f"get_linear({v}, {subs[0]})", t.elem())
            m = _matrix_subscript(subs[0]) if k == "vector" else None
            if m is not None and t.base in ("int", "real", "bool", "complex"):
                return Ex(f"reshape(get_linear({v}, {subs[0]}), shape({m}))", T(t.base, 2))
            # a matrix indexed by a vector takes the shape of the index
            orient = "row" if k == "range" else self.index_orient(args[0])
            return Ex(f"get_linear({v}, {range_to_vector(subs[0], k)})", T(t.base, 1, orient),
                      flex=True)
        subs = [f"find({s})" if k == "mask" else s for s, k in zip(subs, kinds)]
        code = f"{v}({', '.join(subs)})"
        s0, s1 = kinds[0] == "scalar", kinds[1] == "scalar"
        if s0 and s1:
            return Ex(code, t.elem())
        if s0:
            return Ex(code, T(t.base, 1, "row"))
        if s1:
            return Ex(code, T(t.base, 1, "col"))
        return Ex(code, t)

    # ------------------------------------------------------------ function handles
    def register_handle(self, node) -> int:
        """Return the uid of the anonymous function represented by ``node``."""
        if isinstance(node, A.AnonFunc):
            if node.uid not in self.anon_nodes:
                self.anon_nodes[node.uid] = (node, self.scope)
                return node.uid
            if self.anon_nodes[node.uid][1] is self.scope:
                return node.uid
            # the same anonymous function in another specialization of its host
            key = ("anon", node.uid, id(self.scope))
            uid = self.anon_clones.get(key)
            if uid is None:
                self.anon_uid += 1
                uid = self.anon_clones[key] = self.anon_uid
                self.anon_nodes[uid] = (node, self.scope)
            return uid
        key = (node.name, id(self.scope))
        if key not in self.handle_cache:
            name = node.name
            if name in self.functions:
                params = [p for p in self.functions[name].params if p != "varargin"]
            else:
                params = ["x"]
            self.anon_uid += 1
            body = A.Index(base=A.Id(name=name, line=node.line),
                           args=[A.Id(name=p, line=node.line) for p in params], line=node.line)
            anon = A.AnonFunc(params=params, body=body, line=node.line, uid=self.anon_uid)
            anon.handle_name = name
            self.handle_cache[key] = anon
        anon = self.handle_cache[key]
        if anon.uid not in self.anon_nodes:
            self.anon_nodes[anon.uid] = (anon, self.scope)
        return anon.uid

    def inline_anon(self, uid: int, args: list):
        """The body of an anonymous function that uses no variables of its host,
        with the arguments put in place of its parameters (None if not possible)."""
        import copy
        node, host = self.anon_nodes[uid]
        params = list(node.params)
        if len(params) != len(args):
            return None
        for n in walk_nodes(node.body):
            if isinstance(n, A.Id) and n.name not in params and n.name in host.vars:
                return None
            if isinstance(n, A.AnonFunc):
                return None
        body = copy.deepcopy(node.body)
        sub = dict(zip(params, args))

        def put(n):
            if isinstance(n, A.Id) and n.name in sub:
                return A.Matrix(rows=[[sub[n.name]]], line=n.line)   # keeps precedence
            return None
        from .rewrite import _transform
        body = _transform(body, put)
        return self.expr(body)

    def handle_with_arity(self, name: str, n: int, line: int) -> int:
        key = (name, id(self.scope), n)
        if key not in self.handle_cache:
            params = [f"x{k}" for k in range(1, n + 1)]
            self.anon_uid += 1
            body = A.Index(base=A.Id(name=name, line=line),
                           args=[A.Id(name=p, line=line) for p in params], line=line)
            anon = A.AnonFunc(params=params, body=body, line=line, uid=self.anon_uid)
            anon.handle_name = name
            self.handle_cache[key] = anon
        anon = self.handle_cache[key]
        if anon.uid not in self.anon_nodes:
            self.anon_nodes[anon.uid] = (anon, self.scope)
        return anon.uid

    def anon_spec(self, uid: int, argtypes: tuple) -> AnonSpec:
        node, host = self.anon_nodes[uid]
        key = (uid, argtypes)
        spec = self.anon_specs.get(key)
        if spec is None:
            spec = AnonSpec(uid=uid, node=node, argtypes=argtypes, host=host)
            self.anon_specs[key] = spec
            host.anons.append(spec)
            self.mark_changed()
        if self.mode == "infer" and spec.last_pass != self.pass_no and not spec.in_progress:
            self.analyze_anon(spec)
        return spec

    def analyze_anon(self, spec: AnonSpec):
        spec.last_pass = self.pass_no
        spec.in_progress = True
        try:
            if spec.scope is None:
                sc = Scope("anon", f"anon{spec.uid}", host=spec.host)
                sc.params = list(spec.node.params)
                for p, t in zip(sc.params, spec.argtypes):
                    sc.vars[p] = t
                    sc.param_types[p] = t
                spec.scope = sc
            sc = spec.scope
            saved = (self.scope, self.end_ctx, getattr(self, "in_dead", 0))
            self.scope = sc
            self.end_ctx = []
            self.in_dead = 0        # anonymous functions are emitted wherever defined
            try:
                ex = self.expr(spec.node.body)
            finally:
                self.scope, self.end_ctx, self.in_dead = saved
            if ex.t.known:
                res = normalize_result(ex.t)
                if res.base == "func":
                    raise TranslateError("anonymous functions returning function handles are not supported")
                new = join(spec.result, res) if spec.result.known else res
                if new != spec.result:
                    spec.result = new
                    self.mark_changed()
        finally:
            spec.in_progress = False

    def handle_code(self, uid: int, argtypes: tuple, name_in_scope: Optional[str], sc) -> tuple[str, AnonSpec]:
        """Fortran procedure name used to call/pass handle ``uid``."""
        spec = self.anon_spec(uid, argtypes)
        # a dummy procedure argument of the current function
        if name_in_scope is not None and sc is self.scope and name_in_scope in sc.params \
                and sc.kind == "func":
            old = sc.handle_bindings.get(name_in_scope)
            if old is not None and old is not spec and self.mode == "infer":
                # while the types are inferred, an argument may still change (a real
                # value that becomes complex later): the last call decides; a real
                # conflict is reported when the code is emitted
                sc.handle_bindings[name_in_scope] = spec
                return sc.fname(name_in_scope), spec
            if old is not None and old is not spec:
                raise TranslateError(f"function handle argument '{name_in_scope}' is called "
                                     "with different argument types")
            if old is None:
                sc.handle_bindings[name_in_scope] = spec
                self.mark_changed()
            return sc.fname(name_in_scope), spec
        if name_in_scope is not None and sc is not None and sc.kind == "func" and name_in_scope in sc.params \
                and sc is not self.scope:
            # captured dummy procedure used inside an anonymous function
            old = sc.handle_bindings.get(name_in_scope)
            if old is None:
                sc.handle_bindings[name_in_scope] = spec
                self.mark_changed()
            return sc.fname(name_in_scope), spec
        return spec.fname or "anon", spec

    def call_handle(self, uid: int, args: list, name: Optional[str], sc) -> Ex:
        node, _ = self.anon_nodes[uid]
        args = self.expand_args(args)          # f(x, varargin{:})
        exs = [self.expr(a) for a in args]
        if any(not x.t.known for x in exs):
            return unknown()
        hname = getattr(node, "handle_name", None)
        if len(exs) != len(node.params) and hname is not None and (
                hname not in self.functions or "varargin" in self.functions[hname].params):
            # @name of a library function (or of one with varargin): any number of arguments
            uid = self.handle_with_arity(hname, len(exs), node.line)
            node, _ = self.anon_nodes[uid]
        if len(exs) != len(node.params) and not (
                hname is not None and hname in self.functions and len(exs) < len(node.params)):
            # (a handle to a program function may be called with fewer arguments: the
            # function then sees a smaller nargin)
            raise TranslateError(f"function handle called with {len(exs)} arguments, "
                                 f"expects {len(node.params)}")
        argtypes = tuple(normalize_arg(x.t) for x in exs)
        if hname is None and name is not None and sc is self.scope and sc.kind == "func" \
                and name in sc.params:
            old = sc.handle_bindings.get(name)
            if old is not None and old.argtypes != argtypes:
                inlined = self.inline_anon(uid, args)
                if inlined is not None:
                    return inlined
        if hname is not None:
            # a handle to a named function: call the function itself (each call
            # specializes it for its own argument types)
            call = A.Index(base=A.Id(name=hname, line=node.line), args=args, line=node.line)
            self._call_node = call
            return self.call_function(hname, args, call)
        code, spec = self.handle_code(uid, argtypes, name, sc)
        if not spec.result.known:
            return unknown()
        actual = [self.actual_arg(x, t) for x, t in zip(exs, argtypes)]
        return Ex(f"{code}({', '.join(actual)})", spec.result)

    def handle_arg(self, e, argtypes: tuple, result_rank=0) -> str:
        """Code naming a procedure for a function-handle argument of a builtin."""
        if isinstance(e, (A.AnonFunc, A.FuncHandle)):
            uid = self.register_handle(e)
            name, sc = None, None
        elif isinstance(e, A.Id):
            sc, t = self.lookup_var(e.name)
            if sc is None:
                if e.name in self.functions:
                    uid = self.register_handle(A.FuncHandle(name=e.name, line=e.line))
                    name, sc = None, None
                else:
                    raise TranslateError(f"'{e.name}' is not a function handle")
            else:
                if t == FORMULA:
                    params = [f"x{k}" for k in range(1, len(argtypes) + 1)]
                    anon = A.AnonFunc(params=params, body=A.Index(
                        base=A.Id(name=e.name, line=e.line),
                        args=[A.Id(name=p, line=e.line) for p in params], line=e.line),
                        line=e.line, uid=0)
                    key = ("formula", e.name, id(self.scope), len(params))
                    if key not in self.handle_cache:
                        self.anon_uid += 1
                        anon.uid = self.anon_uid
                        self.handle_cache[key] = anon
                    return self.handle_arg(self.handle_cache[key], argtypes, result_rank)
                if t.base != "func":
                    if not t.known:
                        return "?"
                    raise TranslateError(f"'{e.name}' is not a function handle")
                uid, name = t.target, e.name
        elif isinstance(e, A.Str):
            from .rewrite import string_function_node
            key = ("strfn", e.value, id(self.scope))
            fnode = self.handle_cache.get(key)
            if fnode is None:
                fnode = self.handle_cache[key] = string_function_node(e.value, getattr(e, "line", 0))
            if isinstance(fnode, A.AnonFunc):
                return self.handle_arg(fnode, argtypes, result_rank)
            uid = self.register_handle(fnode)
            name, sc = None, None
        else:
            raise TranslateError("expected a function handle")
        code, spec = self.handle_code(uid, argtypes, name, sc)
        self.last_handle_result = spec.result
        if isinstance(e, A.Str) and re.fullmatch(r"[A-Za-z]\w*", e.value.strip()) \
                and (result_rank == 0 and spec.result.known and spec.result.rank in (1, 2)
                     or result_rank == 1 and spec.result.known and spec.result.rank == 2):
            # a function named by a string: as its handle
            fh = self.handle_cache.setdefault(("strname", e.value, id(self.scope)),
                                              A.FuncHandle(name=e.value.strip(), line=getattr(e, "line", 0)))
            return self.handle_arg(fh, argtypes, result_rank)
        if result_rank == 0 and spec.result.known and spec.result.rank in (1, 2) and argtypes \
                and spec.result.base in ("real", "int") \
                and isinstance(e, (A.FuncHandle, A.Id)):
            # f returns a one-element array where a scalar is needed
            line = e.line
            key = ("scalar", id(e), id(self.scope), len(argtypes))
            if key not in self.handle_cache:
                params = [f"x{k}" for k in range(1, len(argtypes) + 1)]
                call = A.Index(A.Id(e.name, line), [A.Id(p_, line) for p_ in params], line)
                body = A.Index(A.Id("o2f_scalar_of", line), [call], line)
                self.anon_uid += 1
                self.handle_cache[key] = A.AnonFunc(params=params, body=body, line=line,
                                                    uid=self.anon_uid)
            return self.handle_arg(self.handle_cache[key], argtypes, result_rank)
        if result_rank == 1 and spec.result.known and spec.result.rank == 2 and argtypes \
                and isinstance(e, (A.FuncHandle, A.Id)) and not getattr(e, "_flattened", False):
            # f returns a matrix (one column, built as dydx(1,:) = ...) where a vector
            # is needed: call it through @(x1, ..) reshape(f(x1, ..), numel(xn), 1)
            line = e.line
            key = ("flatten", id(e), id(self.scope), len(argtypes))
            if key not in self.handle_cache:
                params = [f"x{k}" for k in range(1, len(argtypes) + 1)]
                call = A.Index(A.Id(e.name, line), [A.Id(p_, line) for p_ in params], line)
                body = A.Index(A.Id("reshape", line),
                               [call, A.Index(A.Id("numel", line), [A.Id(params[-1], line)], line),
                                A.Num("1", line)], line)
                self.anon_uid += 1
                self.handle_cache[key] = A.AnonFunc(params=params, body=body, line=line,
                                                    uid=self.anon_uid)
            return self.handle_arg(self.handle_cache[key], argtypes, result_rank)
        if result_rank is not None and spec.result.known and spec.result.rank != result_rank:
            if self.mode == "infer":
                return code      # the result's type may still change in a later pass
            raise TranslateError("function handle returns a value of the wrong shape")
        return code

    def actual_arg(self, x: Ex, t: T) -> str:
        """Actual argument code matching a specialized dummy of type ``t``."""
        if t.base == "empty":
            return "[real(dp) ::]"          # [] whatever its declared shape
        if t.base == "real" and x.t.base != "real":
            return self.to_real(x).code
        if t.base == "bool" and x.t.base != "bool":
            return self.to_bool(x).code
        return x.code

    # ------------------------------------------------------------ user functions
    def option_params(self, f) -> set:
        """Parameters never assigned that are compared with integer constants in
        conditions (an 'option' argument): a call with literal values for them gets
        its own specialization, so that dead branches can be dropped."""
        cache = getattr(self, "_option_params", None)
        if cache is None:
            cache = self._option_params = {}
        if f.name in cache:
            return cache[f.name]
        assigned = set()
        collect_assigned(f.body, assigned)
        compared = set()
        copies = {}
        for n in walk_nodes(f.body):
            if isinstance(n, A.If):
                for c, _ in n.clauses:
                    for m in walk_nodes(c):
                        if isinstance(m, A.BinOp) and m.op in ("==", "~=") and \
                                isinstance(m.left, A.Id) and isinstance(m.right, A.Num) \
                                and m.right.is_int:
                            compared.add(m.left.name)
            elif isinstance(n, A.Assign) and len(n.targets) == 1 \
                    and isinstance(n.targets[0], A.Id) and isinstance(n.expr, A.Id) \
                    and n.expr.name in f.params:
                copies.setdefault(n.expr.name, set()).add(n.targets[0].name)
        found = {p for p in f.params
                 if p in compared or copies.get(p, set()) & compared}
        res = cache[f.name] = found - assigned
        return res

    def spec_lits(self, name: str, exs: list):
        f = self.functions.get(name)
        if f is None:
            return None
        opts = self.option_params(f)
        if not opts:
            return None
        lits = []
        for p, x in zip(f.params, exs):
            if p in opts and x.lit is not None and x.t.base in ("int", "real") and x.t.rank == 0:
                try:
                    v = float(x.lit.replace("_dp", "").replace("d", "e"))
                except ValueError:
                    continue
                if v == int(v):
                    lits.append((p, int(v)))
        return tuple(lits) or None

    def get_spec(self, name: str, argtypes: tuple, nargout: int, lits=None) -> FuncSpec:
        f = self.functions[name]
        uses_nargout = any(isinstance(n, A.Id) and n.name == "nargout" for n in walk_nodes(f.body)) \
            or bool(unset_at_returns(f))      # a return before an output is set fails for its caller
        key = (name, argtypes, nargout if uses_nargout else None)
        if lits:
            key = key + (lits,)
        spec = self.specs.get(key)
        if spec is None:
            if len(argtypes) > len(f.params) and not (f.params and f.params[-1] == "varargin"):
                raise TooManyInputs(name)
            f = self.pruned_for_args(f, argtypes, dict(lits or ()))
            spec = FuncSpec(func=f, argtypes=argtypes, nargout=nargout if uses_nargout else None)
            spec.is_function = len(f.outputs) == 1
            self.specs[key] = spec
            self.mark_changed()
        # calls from code the program gets to (not after a stop): the specializations
        # emitted are those such calls reach from the main program
        live = not getattr(self, "in_dead", 0)
        if self.scope is not None and self.scope.spec is not None:
            self.scope.spec.callees.add(key)
            if live:
                self.scope.spec.live_callees.add(key)
        elif self.scope is not None and self.scope.kind == "anon":
            s = self.scope
            while s is not None and s.kind == "anon":
                s = s.host
            if s is not None and s.spec is not None:
                s.spec.callees.add(key)
                if live:
                    s.spec.live_callees.add(key)
            elif live:
                spec.root = True
        elif live:
            spec.root = True
        if self.mode == "infer" and spec.last_pass != self.pass_no and not spec.in_progress:
            self.analyze_spec(spec, nargout)
        return spec

    def pruned_for_args(self, f, argtypes, lits=None):
        """A copy of function f without the branches that cannot run for these
        argument types (if nargin < k ... elseif ischar(p) ...), its variables split
        again; f itself when nothing changes."""
        nargin = len(argtypes)
        # (with varargin, nargin is still the number of arguments; only the named
        # parameters have their own types)
        ptypes = {p: t for p, t in zip(f.params, argtypes) if p != "varargin"}
        lits = lits or {}

        def static(c, assigned):
            if isinstance(c, A.UnOp) and c.op == "!":
                v = static(c.operand, assigned)
                return None if v is None else not v
            if isinstance(c, A.BinOp) and c.op in ("||", "&&", "|", "&"):
                a, b = static(c.left, assigned), static(c.right, assigned)
                if c.op in ("||", "|"):
                    if a is True or b is True:
                        return True
                    return False if a is False and b is False else None
                if a is False or b is False:
                    return False
                return True if a is True and b is True else None
            if isinstance(c, A.BinOp) and c.op in ("<", "<=", ">", ">=", "==", "~="):
                vals = []
                for sd in (c.left, c.right):
                    if isinstance(sd, A.Num) and sd.is_int:
                        vals.append(int(sd.text))
                    elif isinstance(sd, A.Id) and sd.name == "nargin":
                        vals.append(nargin)
                    elif isinstance(sd, A.Id) and sd.name in lits:
                        vals.append(lits[sd.name])
                    else:
                        return None
                a, b = vals
                return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b, "==": a == b,
                        "~=": a != b}[c.op]
            if isinstance(c, A.Index) and isinstance(c.base, A.Id) \
                    and c.base.name in self.TYPE_TESTS and len(c.args) == 1 \
                    and isinstance(c.args[0], A.Id) and c.args[0].name in ptypes \
                    and c.args[0].name not in assigned:
                t = ptypes[c.args[0].name]
                if t is not None and t.known:
                    return bool(self.TYPE_TESTS[c.base.name](t))
            return None

        if not any(isinstance(n, A.If) and any(static(c, set()) is not None for c, _ in n.clauses)
                   for n in walk_nodes(f.body)):
            return f
        changed = False
        assign_count = {}
        for n in walk_nodes(f.body):
            if isinstance(n, A.Assign):
                for t in n.targets:
                    if isinstance(t, A.Id):
                        assign_count[t.name] = assign_count.get(t.name, 0) + 1

        def prune(stmts, assigned):
            nonlocal changed
            out = []
            for st in stmts:
                known = None
                if isinstance(st, A.Assign) and len(st.targets) == 1 and st.op == "=" \
                        and isinstance(st.targets[0], A.Id) \
                        and st.targets[0].name not in f.params:
                    e_ = st.expr
                    v_ = st.targets[0].name
                    if isinstance(e_, A.Id) and e_.name in lits:
                        known = lits[e_.name]          # v = p, p a literal argument
                    elif isinstance(e_, A.Num) and e_.is_int:
                        known = int(e_.text)           # v = 3
                    elif isinstance(e_, A.BinOp) and e_.op in ("+", "-") \
                            and isinstance(e_.left, A.Id) and e_.left.name == v_ \
                            and v_ in lits and isinstance(e_.right, A.Num) and e_.right.is_int:
                        d_ = int(e_.right.text)        # v = v + 1
                        known = lits[v_] + (d_ if e_.op == "+" else -d_)
                if isinstance(st, A.If):
                    clauses, els = [], st.else_body
                    for c, b in st.clauses:
                        v = static(c, assigned)
                        if v is False:
                            changed = True
                            continue
                        if v is True:
                            changed = True
                            if not clauses:
                                clauses = None
                                els = b
                            else:
                                els = b
                            break
                        clauses.append((c, b))
                    if clauses is None or (not clauses):
                        out.extend(prune(list(els or []), assigned))
                        continue
                    st = A.If(clauses=[(c, prune(b, set(assigned))) for c, b in clauses],
                              else_body=prune(list(els), set(assigned)) if els else els,
                              line=st.line)
                is_copy = known is not None
                for n in walk_nodes(st):
                    if isinstance(n, A.For) and n.var in lits and n.var not in f.params:
                        del lits[n.var]
                    if isinstance(n, A.Assign):
                        for t in n.targets:
                            r = t
                            while isinstance(r, (A.Index, A.Field, A.CellIndex)):
                                r = r.base
                            if isinstance(r, A.Id):
                                assigned.add(r.name)
                                if not is_copy and r.name in lits and r.name not in f.params:
                                    del lits[r.name]      # reassigned: no longer known
                if known is not None:
                    lits[st.targets[0].name] = known
                out.append(st)
            return out

        import copy as _copy
        g = _copy.deepcopy(f)
        g.body = prune(g.body, set())
        if not changed:
            return f
        from . import rewrite as _rw
        _rw.split_reorientations(g.body, g.params, g.outputs, protected={"varargin"})
        aliases = getattr(self.program, "aliases", None)
        if aliases is not None:
            aliases.update(_rw.ALIASES)
        return g

    def analyze_spec(self, spec: FuncSpec, nargout: int):
        # a function's body is reachable code even when the call is not (which
        # decides only whether its specialization is emitted)
        saved_dead = getattr(self, "in_dead", 0)
        self.in_dead = 0
        try:
            return self._analyze_spec(spec, nargout)
        finally:
            self.in_dead = saved_dead

    def _analyze_spec(self, spec: FuncSpec, nargout: int):
        spec.last_pass = self.pass_no
        spec.in_progress = True
        f = spec.func
        try:
            if spec.scope is None:
                sc = Scope("func", f.name)
                sc.spec = spec
                for fn in self.functions:
                    sc.reserve(fn)
                sc.reserve(self.prog_name + "_funcs")
                names = self.spec_param_names(spec)
                sc.params = [p for p in names if p != "~"]
                sc.varargin_count = sum(1 for p in names if p.startswith("varargin_"))
                sc.outputs = list(f.outputs)
                sc.nargin = len(spec.argtypes)
                sc.nargout = spec.nargout if spec.nargout is not None else max(1, len(f.outputs))
                collect_assigned(f.body, sc.assigned)
                for p, t in zip(names, spec.argtypes):
                    if p == "~":
                        continue
                    sc.param_types[p] = t
                    if t.base == "empty" and wholly_assigned(f.body, p):
                        # [] passed for a parameter only ever replaced whole (often an
                        # output too): its type comes from the assignments
                        sc.empty_params.add(p)
                        continue
                    sc.vars[p] = t
                    if t.rank == 1 and t.orient == "row" and reshapes_to_column(f.body, p):
                        sc.vars[p] = T(t.base, 1, "col", t.target, t.item)
                for o in f.outputs:
                    sc.assigned.add(o)
                find_grow_vars(f.body, sc)
                find_doubling_vars(f.body, sc)
                # a parameter passed as [] grows like a variable that starts empty
                sc.grow_vars |= {p for p, t in zip(names, spec.argtypes)
                                 if p != "~" and t.base == "empty" and p not in sc.empty_params}
                # params not passed are ordinary locals
                spec.scope = sc
            self.run_scope_body(spec.scope, f.body)
            outs = []
            for o in f.outputs:
                t = spec.scope.vars.get(o, UNKNOWN)
                outs.append(normalize_result(t) if t.known else UNKNOWN)
            if outs != spec.out_types:
                spec.out_types = outs
                self.mark_changed()
        finally:
            spec.in_progress = False

    def spec_param_names(self, spec: FuncSpec) -> list[str]:
        """Dummy names: the declared parameters, with varargin expanded."""
        params = list(spec.func.params)
        n = len(spec.argtypes)
        if params and params[-1] == "varargin":
            fixed = params[:-1]
            return (fixed + [f"varargin_{k}" for k in range(1, n - len(fixed) + 1)])[:n]
        return params[:n]

    def expand_args(self, args: list) -> list:
        """Expand varargin{:} into the individual arguments."""
        out = []
        for a in args:
            c = self.cs_list(a)
            if c is not None and isinstance(c, A.Id) and c.name == "varargin" \
                    and self.scope.kind == "func":
                out.extend(A.Id(name=f"varargin_{k}", line=getattr(a, "line", 0))
                           for k in range(1, self.scope.varargin_count + 1))
            else:
                out.append(a)
        return out

    def varargin_item(self, e):
        sc = self.scope
        if len(e.args) != 1 or not isinstance(e.args[0], A.Num):
            # a variable index: the extra arguments are packed into a cell array
            from .aggregates import item_component
            from .types import MIXED, cell_item
            item = UNKNOWN
            for k in range(1, sc.varargin_count + 1):
                item = self.join_item(item, cell_item(sc.param_types[f"varargin_{k}"]))
            if item == MIXED:
                raise TranslateError("varargin{k} with a variable k needs extra arguments of "
                                     "one kind (all numeric or all strings)")
            if sc.varargin_count == 0:
                # no extra arguments: Octave fails only if this is evaluated
                self.end_ctx.append(("?", UNKNOWN, 0, 1))
                try:
                    self.expr(e.args[0])
                finally:
                    self.end_ctx.pop()
                return Ex('error_text("index (_): out of bound; value _ out of bound 0")', CHAR)
            sc.varargin_cell = item
            v = sc.fname("varargin")
            cell_t = T("cell", 1, "row", None, item)
            sub = self.cell_subscript(Ex(v, cell_t), e.args, e.line)
            return Ex(f"{v}({sub})%{item_component(item)}", item)
        k = int(e.args[0].text)
        if k > self.scope.varargin_count:
            raise TranslateError(f"varargin{{{k}}}: only {self.scope.varargin_count} extra "
                                 "arguments were passed")
        return self.var_ex(f"varargin_{k}")

    def user_args(self, name: str, args: list):
        exs = []
        args = self.expand_args(args)
        f = self.functions.get(name)
        if f is not None and (not f.params or f.params[-1] != "varargin") \
                and len(args) > len(f.params) \
                and name not in getattr(self.program, "ambiguous_names", ()):
            # Octave 6 ignores the arguments beyond the parameters
            self.warn(f"'{name}' called with {len(args)} arguments, {len(f.params)} used")
            args = args[:len(f.params)]
        for a in args:
            if isinstance(a, (A.AnonFunc, A.FuncHandle)):
                uid = self.register_handle(a)
                exs.append(Ex(f"<handle {uid}>", T("func", target=uid), lit=None))
                exs[-1].node = a
            else:
                self.sparse_ok(a)
                exs.append(self.expr(a))
                exs[-1].node = a
        return exs

    def actual_args(self, spec: FuncSpec, exs: list) -> list[str]:
        codes = []
        params = [p for p in spec.func.params if p != "~"]
        names = self.spec_param_names(spec)
        for k, (x, t) in enumerate(zip(exs, spec.argtypes)):
            if k < len(names) and names[k] == "~":
                continue            # an ignored parameter (~) is not passed
            if t.base == "func":
                p = names[k]
                bound = spec.scope.handle_bindings.get(p) if spec.scope else None
                if bound is None:
                    # a handle the function never calls is not passed
                    if self.mode != "emit":
                        codes.append("?")
                    continue
                node = getattr(x, "node", None)
                if isinstance(node, A.Id):
                    sc, _ = self.lookup_var(node.name)
                    code, _s = self.handle_code(t.target, bound.argtypes, node.name, sc)
                else:
                    code, _s = self.handle_code(t.target, bound.argtypes, None, None)
                codes.append(code)
            else:
                codes.append(self.actual_arg(x, t))
        return codes

    def call_user(self, name: str, args: list, nargout: int, statement: bool = False):
        try:
            return self._call_user(name, args, nargout, statement)
        except TooManyInputs as exc:
            self.warn(str(exc) + ": the program stops if the call is made")
            return f'call error_stop("{exc.name}: function called with too many inputs")'

    def _call_user(self, name: str, args: list, nargout: int, statement: bool = False):
        exs = self.user_args(name, args)
        if any(not x.t.known for x in exs):
            return "! ?"
        argtypes = tuple(normalize_arg(x.t) for x in exs)
        spec = self.get_spec(name, argtypes, nargout, self.spec_lits(name, exs))
        codes = self.actual_args(spec, exs)
        fname = spec.fname or name
        if spec.is_function and statement:
            # result discarded
            t = spec.out_types[0] if spec.out_types else UNKNOWN
            if not t.known and output_never_set(spec.func):
                # an output never set: the call is made for what it does (as Octave,
                # which does not ask for the value of a call used as a statement)
                t = REAL
            if t.known:
                if not self.ans_is_read():
                    # 'ans' is never read: the value goes to a temporary of its own type
                    # ('ans' may hold values of other shapes elsewhere)
                    tmp = self.temp_for(t)
                    return f"{tmp} = {fname}({', '.join(codes)})"
                self.set_var(self.scope, "ans", t)
                self.scope.uses_ans = True
                return f"{self.scope.fname('ans')} = {fname}({', '.join(codes)})"
            return "! ?"
        if not spec.is_function:
            outs = [self.temp_for(t if t.known else REAL) for t in spec.out_types]
            return f"call {fname}({', '.join(codes + outs)})"
        return f"{fname}({', '.join(codes)})"

    def user_multi(self, name: str, args: list, nout: int):
        if nout > len(self.functions[name].outputs):
            # Octave fails when the call is made
            self.warn(f"'{name}' returns {len(self.functions[name].outputs)} values, {nout} "
                      "requested: the program stops if the call is made")
            return ("exprs", [Ex(f'error_value("{name}: function called with too '
                                 f'many outputs")', REAL)] * nout)
        try:
            return self._user_multi(name, args, nout)
        except TooManyInputs as exc:
            self.warn(str(exc) + ": the program stops if the call is made")
            return ("exprs", [Ex(f'error_value("{exc.name}: function called with too '
                                 f'many inputs")', REAL)] * nout)

    def _user_multi(self, name: str, args: list, nout: int):
        f = self.functions[name]
        if nout > len(f.outputs):
            raise TranslateError(f"'{name}' returns {len(f.outputs)} values, {nout} requested")
        exs = self.user_args(name, args)
        if any(not x.t.known for x in exs):
            return ("exprs", [unknown()] * nout)
        argtypes = tuple(normalize_arg(x.t) for x in exs)
        spec = self.get_spec(name, argtypes, nout, self.spec_lits(name, exs))
        codes = self.actual_args(spec, exs)
        fname = spec.fname or name
        if spec.is_function:
            t = spec.out_types[0] if spec.out_types else UNKNOWN
            return ("exprs", [Ex(f"{fname}({', '.join(codes)})", t)])
        return ("call", fname, codes, list(spec.out_types))

    def call_function(self, name: str, args: list, node) -> Ex:
        try:
            return self._call_function(name, args, node)
        except TooManyInputs as exc:
            self.warn(str(exc) + ": the program stops if the call is made")
            return Ex(f'error_value("{exc.name}: function called with too many inputs")',
                      REAL)

    def _call_function(self, name: str, args: list, node) -> Ex:
        """A call used as a value: user function or builtin."""
        if name in self.functions:
            f = self.functions[name]
            if not f.outputs:
                # Octave fails when the call is made
                self.warn(f"function '{name}' does not return a value: the program stops "
                          "if the call is made")
                return Ex(f'error_value("{name}: function called with too many '
                          f'outputs")', REAL)
            exs = self.user_args(name, args)
            if any(not x.t.known for x in exs):
                return unknown()
            argtypes = tuple(normalize_arg(x.t) for x in exs)
            spec = self.get_spec(name, argtypes, 1, self.spec_lits(name, exs))
            codes = self.actual_args(spec, exs)
            fname = spec.fname or name
            t = spec.out_types[0] if spec.out_types else UNKNOWN
            if not t.known:
                return unknown()
            if spec.is_function:
                return Ex(f"{fname}({', '.join(codes)})", t)
            # first output of a subroutine: hoist the call
            outs = []
            for k, ot in enumerate(spec.out_types):
                outs.append(self.temp_for(ot if ot.known else REAL))
            self.pre.append(f"call {fname}({', '.join(codes + outs)})")
            return Ex(outs[0], t)
        return self.builtin(name, args)

    # ================================================================ naming and emission
    def assign_names(self):
        # (a specialization asked for only by code after a stop is not needed)
        cands = {k: s for k, s in self.specs.items() if s.last_pass == self.final_pass}
        reach = set()
        stack = [k for k, s in cands.items() if s.root]
        while stack:
            k = stack.pop()
            if k in reach or k not in cands:
                continue
            reach.add(k)
            stack.extend(cands[k].live_callees)
        live = [s for k, s in cands.items() if k in reach]
        self.live_specs = live
        by_name: dict[str, list] = {}
        for s in live:
            by_name.setdefault(s.func.name, []).append(s)
        used = {self.prog_name.lower(), (self.prog_name + "_funcs").lower()}
        for name, lst in by_name.items():
            base = name if name.lower() not in FORTRAN_RESERVED else name + "_"
            if len(lst) == 1:
                lst[0].fname = base
            else:
                for k, s in enumerate(lst, 1):
                    s.fname = f"{base}_{k}"
            for s in lst:
                # names differing only in case (F and f) are one name in Fortran
                while s.fname.lower() in used:
                    s.fname += "_"
                used.add(s.fname.lower())
        self.used_proc_names = used
        live_anons = [a for a in self.anon_specs.values() if a.last_pass == self.final_pass]
        self.live_anons = live_anons
        counter = 0
        for a in live_anons:
            # name after the handle variable when there is exactly one
            counter += 1
            hn = getattr(a.node, "handle_name", None)
            cands = [n for n, t in a.host.vars.items() if t.base == "func" and t.target == a.uid]
            nspecs = sum(1 for b in live_anons if b.uid == a.uid)
            if len(cands) == 1 and nspecs == 1:
                nm = cands[0]
                # the handle variable is not a Fortran variable, so reuse its name
                fn = a.host.fname(nm)
                a.fname = fn
            else:
                base = f"{hn}_fn" if hn else "anon"
                k = 1
                while f"{base}{k}".lower() in a.host.taken or f"{base}{k}".lower() in used:
                    k += 1
                a.fname = f"{base}{k}"
                a.host.reserve(a.fname)
            used.add(a.fname.lower())
        taken = set(used)
        for sc in [self.main, self.gscope] + [x.scope for x in live if x.scope]:
            taken |= sc.taken
        self.assign_struct_names(taken)

    def emit_program(self) -> str:
        out: list[str] = []
        mod = f"{self.prog_name}_funcs"
        tmod = f"{self.prog_name}_types"
        gmod = f"{self.prog_name}_globals"
        live = self.live_specs
        # emit the bodies first: they create temporaries and fix all names
        spec_lines = [self.emit_spec(spec) for spec in live]
        body = self.run_scope_body(self.main, self.program.body)
        anons = self.emit_anons(self.main)
        has_types = bool(self.struct_type_names)
        use_types = [f"use {tmod}"] if has_types else []
        if has_types:
            out.extend(self.emit_types_module(tmod))
        if self.gscope.vars:
            out.append(f"module {gmod}")
            out.append("use octave_rt")
            out.extend(use_types)
            out.append("implicit none")
            out.extend(self.declarations(self.gscope, indent=""))
            out.append(f"end module {gmod}")
            out.append("")
        if live:
            out.append(f"module {mod}")
            out.append("use octave_rt")
            out.extend(use_types)
            out.append("implicit none")
            for decl in self.persist_decls.values():
                out.extend(decl)
            out.append("contains")
            for lines in spec_lines:
                out.append("")
                out.extend(lines)
            out.append("")
            out.append(f"end module {mod}")
            out.append("")
        # main program
        out.append(f"program {self.prog_name}")
        out.append("use octave_rt")
        out.extend(use_types)
        if live:
            out.append(f"use {mod}")
        out.extend(self.use_globals(self.main, ""))
        out.append("implicit none")
        out.extend(self.declarations(self.main, indent="   "))
        out.extend(body)
        if anons:
            out.append("contains")
            for a in anons:
                out.append("")
                out.extend(a)
        out.append(f"end program {self.prog_name}")
        return "\n".join(out) + "\n"

    def emit_anons(self, host: Scope) -> list[list[str]]:
        res = []
        done = set()
        for spec in host.anons:
            if spec.last_pass != self.final_pass or id(spec) in done:
                continue
            done.add(id(spec))
            res.append(self.emit_anon(spec))
        return res

    def emit_anon(self, spec: AnonSpec) -> list[str]:
        sc = spec.scope
        saved = (self.scope, self.end_ctx, self.pre)
        self.scope = sc
        self.end_ctx = []
        self.pre = []
        try:
            ex = self.expr(spec.node.body)
            pre = self.pre
        finally:
            self.scope, self.end_ctx, self.pre = saved
        params = [p for p in sc.params]
        res = "res"
        while res in params or res.lower() in sc.taken:
            res += "_"
        pnames = [sc.fname(p) for p in params]
        lines = [f"function {spec.fname}({', '.join(pnames)}) result({res})"]
        for p, pn in zip(params, pnames):
            lines.append("   " + self.decl(sc.param_types[p], pn, intent="in"))
        lines.append("   " + self.decl(spec.result, res, result=True))
        for nm, t in sc.temps.items():
            lines.append("   " + self.decl(t, nm))
        for ln in pre:
            lines.append("   " + ln)
        lines.append(f"   {res} = {self.convert(ex, spec.result)}")
        lines.append(f"end function {spec.fname}")
        return lines

    def emit_spec(self, spec: FuncSpec) -> list[str]:
        sc = spec.scope
        f = spec.func
        # an output that is also a global: the result gets its own name and is
        # copied from the global before each return
        sc.global_outputs = {}
        for o in f.outputs:
            if o in sc.globals:
                rn = sc.fname(o) + "_res"
                while rn.lower() in sc.taken:
                    rn += "_"
                sc.taken.add(rn.lower())
                sc.global_outputs[o] = rn
        body = self.run_scope_body(sc, f.body)
        for o, rn in sc.global_outputs.items():
            body.append(f"   {rn} = {sc.fname(o)}")
        anons = self.emit_anons(sc)
        dummies = []
        decls = []
        copies = []
        for p in sc.params:
            t = sc.param_types[p]
            if t.base == "func":
                bound = sc.handle_bindings.get(p)
                pn = sc.fname(p)
                if bound is None:
                    continue        # never called: the specialization knows its target
                dummies.append(pn)
                decls.extend("   " + ln for ln in self.proc_interface(pn, bound))
                continue
            if p in sc.modified_params or p in f.outputs:
                pn = sc.fname(p)
                din = sc.fname(p + "_in")
                dummies.append(din)
                decls.append("   " + self.decl(t, din, intent="in"))
                vt = sc.vars.get(p, t)
                if t.base == "empty" and p in sc.empty_params and vt.known and vt.rank == 0:
                    pass            # set before it is used (Octave's [] is replaced whole)
                elif t.base == "empty" and vt.known:
                    # [] was passed: start from an empty value of the local's type
                    copies.append(f"   {pn} = {self.empty_value(vt if vt.base != 'empty' else T('real', 2))}")
                elif t.known and vt.known and (t.base != vt.base or t.rank != vt.rank):
                    # the local copy has another type (a character code, say)
                    copies.append(f"   {pn} = {self.convert(Ex(din, t), vt)}")
                else:
                    copies.append(f"   {pn} = {din}")
            else:
                dummies.append(sc.fname(p))
                decls.append("   " + self.decl(t, sc.fname(p), intent="in"))
        recursive = self.is_recursive(spec)
        prefix = "recursive " if recursive else ""
        out_names = [sc.global_outputs.get(o, sc.fname(o)) for o in f.outputs]
        lines = []
        if spec.is_function:
            res = out_names[0]
            lines.append(f"{prefix}function {spec.fname}({', '.join(dummies)}) result({res})")
            lines.extend(self.use_globals(sc, "   "))
            lines.extend(decls)
            lines.append("   " + self.decl(spec.out_types[0] if spec.out_types[0].known else REAL, res,
                                           result=True))
        else:
            lines.append(f"{prefix}subroutine {spec.fname}({', '.join(dummies + out_names)})")
            lines.extend(self.use_globals(sc, "   "))
            lines.extend(decls)
            for o, on, ot in zip(f.outputs, out_names, spec.out_types):
                lines.append("   " + self.decl(ot if ot.known else REAL, on, intent="out"))
        skip = set(sc.params) | set(f.outputs)
        lines.extend(self.declarations(sc, indent="   ", skip=skip,
                                       extra=[p for p in sc.params
                                              if p in sc.modified_params and p not in f.outputs]))
        if sc.varargin_cell is not None:
            from .aggregates import cell_list_code
            v = sc.fname("varargin")
            lines.append(f"   type(cell_t), allocatable :: {v}(:)")
            items = [Ex(sc.fname(f"varargin_{k}"), sc.param_types[f"varargin_{k}"])
                     for k in range(1, sc.varargin_count + 1)]
            copies.append(f"   {v} = {cell_list_code(self.cell_values(items, sc.varargin_cell))}")
        lines.extend(copies)
        # a persistent array starts as [] in Octave
        for pname in sc.persistents:
            pt = self.canon(sc.vars.get(pname, UNKNOWN))
            pf = sc.fname(pname)
            if pt.base == "char" and pt.rank == 0:
                lines.append(f'   if (.not. allocated({pf})) {pf} = ""')
            elif pt.known and pt.rank in (1, 2, 3) and pt.base in ("int", "real", "bool", "complex"):
                shape = ", ".join(["0"] * pt.rank)
                lines.append(f"   if (.not. allocated({pf})) allocate({pf}({shape}))")
        lines.extend(body)
        if anons:
            lines.append("contains")
            for a in anons:
                lines.append("")
                lines.extend(a)
        lines.append(f"end {'function' if spec.is_function else 'subroutine'} {spec.fname}")
        return lines

    def is_recursive(self, spec: FuncSpec) -> bool:
        start = None
        for k, s in self.specs.items():
            if s is spec:
                start = k
        seen = set()
        stack = list(spec.callees)
        while stack:
            k = stack.pop()
            if k == start:
                return True
            if k in seen or k not in self.specs:
                continue
            seen.add(k)
            stack.extend(self.specs[k].callees)
        return False

    def proc_interface(self, pn: str, bound: AnonSpec) -> list[str]:
        lines = ["interface"]
        names = [f"x{k + 1}" for k in range(len(bound.argtypes))]
        lines.append(f"   function {pn}({', '.join(names)}) result(res)")
        lines.append("      import :: dp")
        for nm, t in zip(names, bound.argtypes):
            lines.append("      " + self.decl(t, nm, intent="in"))
        lines.append("      " + self.decl(bound.result, "res", result=True))
        lines.append(f"   end function {pn}")
        lines.append("end interface")
        return lines

    def decl(self, t: T, name: str, intent: str = "", result: bool = False) -> str:
        t = self.canon(t)
        if t.base == "sparse":
            return f"type(sparse_t){', intent(' + intent + ')' if intent else ''} :: {name}"
        if t.base in ("struct", "cell"):
            tn = self.type_name(t.target) if t.base == "struct" else "cell_t"
            dims = "(:,:)" if t.base == "cell" and t.rank == 2 else \
                "(:)" if t.rank == 1 or t.base == "cell" else ""
            attrs = ", allocatable" if dims and intent != "in" else ""
            if intent:
                attrs += f", intent({intent})"
            return f"type({tn}){attrs} :: {name}{dims}"
        base = t.base
        if base in ("unknown", "empty"):
            base = "real"
        if base == "char":
            dims = "(:)" if t.rank == 2 else ""
            if intent == "in":
                return f"character(len=*), intent(in) :: {name}{dims}"
            s = "character(len=:), allocatable"
            if intent:
                s += f", intent({intent})"
            return f"{s} :: {name}{dims}"
        ft = {"int": "integer", "real": "real(dp)", "bool": "logical", "complex": "complex(dp)"}[base]
        dims = {0: "", 1: "(:)", 2: "(:,:)", 3: "(:,:,:)"}[t.rank if t.base != "empty" else
                                                           (1 if intent == "in" else 2)]
        attrs = ""
        if t.rank > 0 or t.base == "empty":
            if intent == "in":
                attrs = ""
            else:
                attrs = ", allocatable"
        if intent:
            attrs += f", intent({intent})"
        return f"{ft}{attrs} :: {name}{dims}"

    def declarations(self, sc: Scope, indent: str, skip=(), extra=()) -> list[str]:
        groups: dict[str, list[str]] = {}
        order: list[str] = []
        items = []
        for name, t in sc.vars.items():
            if name in skip and name not in extra:
                continue
            if t.base == "func" or name in sc.globals:
                continue
            if name in sc.persistents:
                continue
            items.append((sc.fname(name), t))
        for name, t in sc.temps.items():
            items.append((name, t))
        for nm, t in items:
            d = self.decl(t if t.known else REAL, "@")
            prefix, rest = d.split(" :: ")
            dims = rest[1:]
            key = prefix
            if key not in groups:
                groups[key] = []
                order.append(key)
            groups[key].append(nm + dims)
        lines = []
        for key in order:
            names = groups[key]
            for k in range(0, len(names), 8):
                lines.append(f"{indent}{key} :: {', '.join(names[k:k + 8])}")
        # persistent variables keep their values between calls; they are module
        # variables, shared by all specializations of their function
        for name, init in sc.persistents.items():
            t = sc.vars.get(name, UNKNOWN)
            fn = sc.fname(name)
            if fn.lower() in self.persist_decls:
                continue
            prefix, rest = self.decl(t if t.known else REAL, fn).split(" :: ")
            if init is not None:
                ex = self.expr(init)
                decl = [f"{prefix}, save :: {rest} = {self.convert(ex, t)}",
                        f"logical, save :: {fn.rstrip('_')}_set = .true."]
            else:
                decl = [f"{prefix}, save :: {rest}",
                        f"logical, save :: {fn.rstrip('_')}_set = .false."]
            self.persist_decls[fn.lower()] = decl
        return lines

    def use_globals(self, sc: Scope, indent: str) -> list[str]:
        names = sorted(self.gscope.fname(n) for n in sc.globals)
        if not names:
            return []
        return [f"{indent}use {self.prog_name}_globals, only: {', '.join(names)}"]

    # builtins are provided by the mixin in builtins.py
    from .builtins import (builtin, builtin_multi, is_statement_builtin,  # noqa: E402
                           statement_builtin)
    # structs and cell arrays: aggregates.py
    from .aggregates import (aggregate_builtin, assign_path, assign_struct_names,  # noqa: E402
                             canon, cell_subscript, cell_values, cellfun, component_decl,
                             cs_list, designator, emit_types_module, expr_cell_literal,
                             expr_cellindex, expr_field, field_type, indexed_numeric_type,
                             init_aggregates, join_item, join_t, live_struct_ids, new_struct,
                             path_code, path_type, sdef, set_field, sfind, type_name, unify,
                             comp_name)
