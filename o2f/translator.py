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
from dataclasses import dataclass, field
from typing import Optional

from . import ast as A
from .types import (BOOL, CHAR, CHAR1, COMPLEX, EMPTY, INT, REAL, UNKNOWN, T, TypeConflict,
                    join, mat, normalize_arg, normalize_result, vec)

MAX_PASSES = 40

# Fortran operator precedence levels used for parenthesization
P_ATOM, P_POW, P_MUL, P_ADD, P_CAT, P_REL, P_NOT, P_AND, P_OR = 10, 9, 8, 6, 5, 4, 3, 2, 1


class TranslateError(Exception):
    def __init__(self, msg: str, line: int = 0):
        super().__init__(f"line {line}: {msg}" if line else msg)
        self.line = line


@dataclass
class Ex:
    code: str
    t: T
    prec: int = P_ATOM
    neg: bool = False         # code starts with a unary minus
    lit: Optional[str] = None  # numeric literal text, if a literal
    as_real: Optional[str] = None  # real-valued code for an integer result (floor of a real)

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
        self.modified_params: set[str] = set()
        self.fnames: dict[str, str] = {}
        self.taken: set[str] = set()
        self.temps: dict[str, T] = {}
        self.int_temps: set[str] = set()
        self.anons: list[AnonSpec] = []
        self.handle_bindings: dict[str, AnonSpec] = {}
        self.grow_vars: set[str] = set()
        self.range_vars: set[str] = set()
        self.globals: set[str] = set()
        self.persistents: dict[str, object] = {}   # name -> initial literal (or None)
        self.varargin_count = 0
        self.varargin_cell = None     # element type when varargin is packed into a cell
        self.line_vars: dict[str, str] = {}   # fgetl/fgets variable -> its "line was read" flag
        self.nargin: int = 0
        self.nargout: int = 0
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
    # variables that only ever hold an unmodified range (displayed as a range)
    rng: dict[str, bool] = {}
    for st in walk_nodes(stmts):
        if isinstance(st, A.Assign):
            for tg in st.targets:
                if isinstance(tg, A.Id) and len(st.targets) == 1 and st.op == "=":
                    rng[tg.name] = rng.get(tg.name, True) and isinstance(st.expr, A.Range)
                else:
                    b = tg
                    while isinstance(b, (A.Index, A.CellIndex, A.Field)):
                        b = b.base
                    if isinstance(b, A.Id):
                        rng[b.name] = False
        elif isinstance(st, A.For):
            rng[st.var] = False
    scope.range_vars = {n for n, v in rng.items() if v and n not in scope.params}


def real_literal(text: str) -> str:
    t = text.lower().replace("d", "e")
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


NOOP_FUNCS = {
    "figure", "plot", "hold", "xlabel", "ylabel", "zlabel", "title", "legend", "grid", "axis",
    "subplot", "close", "clf", "drawnow", "print", "semilogx", "semilogy", "loglog", "bar",
    "hist", "histogram", "scatter", "surf", "mesh", "contour", "colorbar", "colormap", "text",
    "pause", "more", "clc", "clear", "clearvars", "pkg", "warning", "set", "line", "fill",
    "area", "stairs", "stem", "errorbar", "plot3", "graphics_toolkit", "beep", "page_screen_output",
    "page_output_immediately", "format", "addpath", "rmpath", "diary", "echo", "fflush",
    "box", "xlim", "ylim", "zlim", "saveas", "polar", "pie", "rand_seed_noop", "close_all",
    "input_noop", "keyboard", "dbstop", "profile", "rethrow", "lasterr",
}


class Translator:
    def __init__(self, program: A.Program, name: str = "main", script_functions=None):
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
        self.anon_uid = 100000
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
        if t.base == "int" and scope.kind == "func" and name in scope.outputs:
            # results are returned as reals: build them as reals
            t = T("real", t.rank, t.orient)
        old = self.canon(scope.vars.get(name, UNKNOWN))
        # a variable holding one character or a number keeps the character code
        if old == CHAR1 and t.rank == 0 and t.base in ("bool", "int", "real"):
            old = INT
        elif t == CHAR1 and old.rank == 0 and old.base in ("bool", "int", "real"):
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
                return s, self.canon(s.vars.get(name, UNKNOWN))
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
        for st in body:
            self.stmt(st)

    def stmt(self, st):
        self.current_line = getattr(st, "line", 0)
        self.pre = []
        try:
            if isinstance(st, A.Assign):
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
                self.emit("stop" if self.scope.kind == "main" else "return")
            elif isinstance(st, A.Command):
                self.stmt_command(st)
            elif isinstance(st, A.Global):
                self.stmt_global(st)
            elif isinstance(st, A.TryCatch):
                self.warn("try/catch: only the try block is translated")
                self.emit("! try")
                self.stmts(st.body)
                self.emit("! end try")
            else:
                raise TranslateError(f"unsupported statement {type(st).__name__}", st.line)
        except TranslateError as exc:
            if not exc.line and self.current_line:
                raise TranslateError(str(exc), self.current_line) from None
            raise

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
            sc.reserve(self.persistent_flag(n))

    def load_statement(self, fname: str, st):
        if fname.lower().endswith(".mat"):
            raise TranslateError("loading .mat files is not supported (use a text file)")
        var = load_target(st)
        self.assign_whole(var, A.Index(base=A.Id(name="load"), args=[A.Str(value=fname)]),
                          st.line)

    def save_statement(self, words: list):
        opts = [x for x in words if x.startswith("-")]
        rest = [x for x in words if not x.startswith("-")]
        if "-ascii" not in opts:
            raise TranslateError("only 'save -ascii FILE VAR' is supported")
        if len(rest) != 2:
            raise TranslateError("save -ascii is supported with one file and one variable")
        fname, var = rest
        x = self.var_ex(var)
        if not x.t.known:
            return
        x = self.to_real(self.to_num(x))
        code = f"col_mat({x.code})" if x.t.rank == 1 and x.t.orient == "col" else x.code
        self.emit(f"call save_ascii({fortran_string(fname)}, {code})")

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
            arg = w[1].lower() if len(w) > 1 else "short"
            if arg in ("long", "short"):
                self.emit(f"call format_{arg}()")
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
        self.emit(f"! {' '.join(w)}")

    # ------------------------------------------------------------ expression statements
    def stmt_expr(self, st: A.ExprStmt):
        e = st.expr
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
                if not f.outputs or not st.printed:
                    if not f.outputs:
                        code = self.call_user(name, args, nargout=0, statement=True)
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
        if not self.ans_is_read() and not self.has_user_call(e):
            # the value is only displayed: no need for an 'ans' variable
            if st.printed:
                self.flush_pre()
                self.emit_show("ans", ex, is_range=isinstance(e, A.Range))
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
        if not ex.t.known or ex.t.base == "func":
            return
        if name in self.scope.line_vars and ex.t.base == "char":
            self.emit(f'call show_line("{name}", {ex.code}, {self.scope.line_vars[name]})')
            return
        col = ", col=.true." if ex.t.rank == 1 and ex.t.orient == "col" else ""
        if (is_range or name in self.scope.range_vars) and ex.t.base == "real" and ex.t.rank == 1:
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
        if self.scope.kind == "anon" and sc is not self.scope:
            return Ex(sc.fname(name), t)
        return Ex(sc.fname(name), t)

    def assign_whole(self, name: str, rhs, line: int):
        scope = self.owner_scope(name)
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
            if self.mode == "emit":
                self.emit(f"{scope.fname(name)} = {self.empty_value(t)}")
            return
        ex = self.expr(rhs)
        if not ex.t.known:
            return
        if ex.t.base == "func":
            self.set_var(scope, name, ex.t, line)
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
        self.flush_pre()
        self.emit(f"{scope.fname(name)} = {self.convert(ex, t)}")
        if name in self.scope.persistents:
            self.emit(f"{self.persistent_flag(name)} = .true.")

    def empty_value(self, t: T) -> str:
        if t.base == "char":
            return '""'
        if t.base == "cell":
            return "[cell_t ::]"
        if t.base == "struct":
            raise TranslateError("assigning [] to a struct")
        ft = self.ftype_scalar(t.base if t.base != "empty" else "real")
        if t.rank == 2 or t.base == "empty":
            return f"reshape([{ft} ::], [0, 0])"
        return f"[{ft} ::]"

    def ftype_scalar(self, base: str) -> str:
        return {"int": "integer", "real": "real(dp)", "bool": "logical",
                "complex": "complex(dp)"}.get(base, "real(dp)")

    # ------------------------------------------------------------ conversions
    def convert(self, ex: Ex, target: T) -> str:
        """Code for ``ex`` converted so it can be assigned to a ``target`` variable."""
        t = ex.t
        code = ex.code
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
            if t.orient == "col":
                return f"col_mat({code})"
            return f"row_mat({code})"
        if target.rank == 1 and t.rank == 2:
            return f"reshape({code}, [size({code})])"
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

    def cond(self, e) -> str:
        ex = self.expr(e)
        if not ex.t.known:
            return ".true."
        if ex.t.base == "char":
            return f"len({ex.code}) > 0"
        b = self.to_bool(ex)
        if ex.t.rank == 0:
            return b.code
        return f"all({b.code})"

    # ------------------------------------------------------------ indexed assignment
    def assign_indexed(self, tgt: A.Index, rhs, line: int):
        scope = self.owner_scope(tgt.base.name)
        name = tgt.base.name
        if name in scope.params:
            scope.modified_params.add(name)
        if self.lookup_var(name)[0] is None:
            raise TranslateError(f"'{name}' is not a variable")
        if scope.kind == "anon":
            raise TranslateError("assignment inside an anonymous function")
        nargs = len(tgt.args)
        if nargs > 2:
            raise TranslateError("arrays with more than two dimensions are not supported", line)
        old = scope.vars.get(name, UNKNOWN)
        # a(:) = [] or a(idx) = [] deletes elements
        if isinstance(rhs, A.Matrix) and not rhs.rows:
            self.delete_elements(name, tgt, line)
            return
        saved_pre = list(self.pre)
        if old.known and old.rank == 1 and nargs == 1:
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
        raise TranslateError("unsupported element deletion", line)

    def is_end_plus(self, e, k: int = 1) -> bool:
        return (isinstance(e, A.BinOp) and e.op == "+" and isinstance(e.left, A.End)
                and isinstance(e.right, A.Num) and e.right.text == str(k))

    def index_target_code(self, v: str, t: T, args: list, rhs: Ex, grow: bool = False) -> list[str]:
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
        lines = []
        if grow and all(k in ("scalar", "range", "vector") for k in kinds):
            # the largest subscript in each dimension
            bounds = []
            for a, code, k in zip(args, subs, kinds):
                if k == "scalar":
                    bounds.append(code)
                elif k == "range" and a.step is None:
                    bounds.append(self.to_int(self.expr(a.stop)).code)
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
            if rhs.t.rank == 0:
                return lines + [f"where ({mask}) {v} = {val.code}"]
            return lines + [f"{v} = unpack({val.code}, {mask}, {v})"]
        if t.rank == 2 and nd == 1:
            if kinds[0] == "colon":
                return lines + [f"{v} = {val.code}" if rhs.t.rank == 0 else
                                f"{v} = reshape({val.code}, shape({v}))"]
            if kinds[0] == "scalar":
                return lines + [f"call set_linear({v}, {subs[0]}, {val.code})"]
            if t.base not in ("real", "int"):
                raise TranslateError("vector linear indexing of a matrix on the left of '='")
            code = val.code
            if rhs.t.rank == 2:
                code = f"reshape({code}, [size({code})])"
            return lines + [f"call set_linear({v}, {range_to_vector(subs[0], kinds[0])}, {code})"]
        if t.rank == 1 and nd == 2:
            # x(1, j) on a vector
            sub = self.vector_2d_sub(t, subs, kinds, args)
            return lines + [f"{v}({sub}) = {val.code}"]
        if nd == 2 and kinds[0] == "mask" or nd == 2 and kinds[1] == "mask":
            subs = [f"find({s})" if k == "mask" else s for s, k in zip(subs, kinds)]
        code = f"{v}({', '.join(subs)})"
        if rhs.t.rank == 2 and kinds.count("scalar") == 1 and nd == 2:
            val = Ex(f"reshape({val.code}, [size({val.code})])", vec(val.t.base))
        return lines + [f"{code} = {val.code}"]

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
            lo = self.to_int(self.expr(a.start))
            hi = self.to_int(self.expr(a.stop))
            if a.step is None:
                return f"{lo.code}:{hi.code}", "range"
            st = self.to_int(self.expr(a.step))
            return f"{lo.code}:{hi.code}:{st.code}", "range"
        ex = self.expr(a)
        if not ex.t.known:
            return "?", "scalar"
        if ex.t.base == "bool":
            if ex.t.rank == 0:
                return f"merge(1, 0, {ex.code})", "scalar"
            return ex.code, "mask"
        if ex.t.base == "empty":
            return "[integer ::]", "vector"
        if ex.t.base == "char":
            raise TranslateError("character subscripts are not supported")
        ie = self.to_int(ex)
        if ex.t.rank == 0:
            return ie.code, "scalar"
        if ex.t.rank == 2:
            return f"reshape({ie.code}, [size({ie.code})])", "vector"
        return ie.code, "vector"

    # ------------------------------------------------------------ multiple assignment
    def stmt_multi_assign(self, st: A.Assign):
        rhs = st.expr
        if isinstance(rhs, A.Id):
            name, args = rhs.name, []
        elif isinstance(rhs, A.Index) and isinstance(rhs.base, A.Id):
            name, args = rhs.base.name, rhs.args
        else:
            raise TranslateError("the right side of a multiple assignment must be a function call")
        if self.lookup_var(name)[0] is not None:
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
                if tg is not None and isinstance(tg, A.Id) and ot.known:
                    if tg.name in scope.params:
                        scope.modified_params.add(tg.name)
                    self.set_var(scope, tg.name, ot, st.line)
                    vt = scope.vars[tg.name]
                    fn = scope.fname(tg.name)
                    # an output that is also passed as an input must not alias it
                    aliased = any(re.search(rf"(?<![\w%]){re.escape(fn)}\b", c, re.I)
                                  for c in argcodes)
                    if (vt == ot or (vt.base == ot.base and vt.rank == ot.rank)) and not aliased:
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
                    vt = scope.vars[tg.name]
                    self.emit(f"{scope.fname(tg.name)} = {self.convert(ex, vt)}")
                else:
                    self.assign_from_ex(tg, ex, st.line)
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
        e = st.expr
        if var in scope.params:
            scope.modified_params.add(var)
        if isinstance(e, A.Range):
            start = self.expr(e.start)
            stop = self.expr(e.stop)
            step = self.expr(e.step) if e.step is not None else None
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
                if vt.base == "int" and not self.body_assigns(st.body, var) \
                        and not self.loop_var_read_outside(var):
                    self.flush_pre()
                    self.emit(f"do {v} = {rng}")
                    self.loop_body(st.body)
                    return
                ctr = self.loop_counter()
                self.flush_pre()
                self.emit(f"do {ctr} = {rng}")
                self.indent += 1
                self.emit(f"{v} = {ctr}")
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
    def expr(self, e) -> Ex:
        if isinstance(e, A.Num):
            if e.is_imag:
                return Ex(complex_literal("0", e.text[:-1]), COMPLEX)
            if e.is_int:
                return Ex(e.text, INT, P_ATOM, lit=e.text)
            return Ex(real_literal(e.text), REAL)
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
            x = self.expr(e.operand)
            if not x.t.known:
                return x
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
            return Ex(sc.fname(name), t)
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
            return self._expr_binop(e)
        finally:
            self._cur_binop = prev

    def _expr_binop(self, e: A.BinOp) -> Ex:
        op = e.op
        if op in ("&&", "||"):
            l = self.cond_ex(e.left)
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
            return self.compare(op, l, r)
        if l.t.base == "char" or r.t.base == "char":
            if op in ("&&", "||", "&", "|"):
                raise TranslateError(f"operator '{op}' on character data is not supported")
            # arithmetic uses the character codes
            l, r = (self.to_num(x) if x.t.base == "char" else x for x in (l, r))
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
            code = f"{paren(l, P_MUL)} * {paren(r, P_MUL, right=True)}"
            return Ex(code, self.shape_of(st, base), P_MUL)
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
            raise TranslateError("unsupported operand shapes for '/'")
        if op == "\\":
            l, r = self.lin_pair(l, r)
            if l.t.rank == 2:
                b = l.t.base
                t = vec(b, "col") if r.t.rank == 1 else mat(b)
                return Ex(f"solve({l.code}, {r.code})", t)
            raise TranslateError("unsupported operand shapes for '\\'")
        if op == ".^" or (op == "^" and l.t.rank == 0 and r.t.rank == 0):
            return self.power(l, r, op)
        if op == "^":
            if l.t.rank == 2 and r.t.rank == 0:
                l = self.to_num(l)
                if l.t.base != "complex":
                    l = self.to_real(l)
                return Ex(f"mpower({l.code}, {self.to_int(r).code})", mat(l.t.base))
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
        int_exp_ok = r.t.base == "int" and r.lit is not None
        if l.t.base == "int" and not int_exp_ok:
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
        code = f"{paren(l2, P_POW + 1)}**{paren(r2, P_POW + 1, right=True)}"
        return Ex(code, self.shape_of(st, base), P_POW)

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
            return Ex(f"matmul({l.code}, {r.code})", mat(base))
        if lt.rank == 2 and rt.rank == 1:
            if rt.orient == "row":
                return Ex(f"matmul({l.code}, row_mat({r.code}))", mat(base))
            return Ex(f"matmul({l.code}, {r.code})", vec(base, "col"))
        if lt.rank == 1 and rt.rank == 2:
            if lt.orient == "col":
                return Ex(f"matmul(col_mat({l.code}), {r.code})", mat(base))
            return Ex(f"matmul({l.code}, {r.code})", vec(base, "row"))
        if lt.rank == 1 and rt.rank == 1:
            if lt.orient == "row" and rt.orient == "col":
                if base == "complex":
                    # dot_product would conjugate its first argument
                    return Ex(f"sum({paren(l, P_MUL)} * {paren(r, P_MUL)})", T(base))
                return Ex(f"dot_product({l.code}, {r.code})", T(base))
            if lt.orient == "col" and rt.orient == "row":
                return Ex(f"outer({l.code}, {r.code})", mat(base))
            if base in ("real", "int"):
                # legal in Octave only when the vectors have one element each
                return Ex(f"scalar_product({self.to_real(l).code}, {self.to_real(r).code})",
                          REAL)
            raise TranslateError("matrix product of two complex vectors with the same "
                                 "orientation")
        raise TranslateError("unsupported operands for '*'")

    def compare(self, op: str, l: Ex, r: Ex) -> Ex:
        fop = {"==": "==", "~=": "/=", "<": "<", "<=": "<=", ">": ">", ">=": ">="}[op]
        if l.t.base == "char" and r.t.base == "char" and op not in ("==", "~="):
            # compare character codes, element by element
            return self.compare(op, self.to_num(l), self.to_num(r))
        if l.t.base == "char" and r.t.base == "char":
            # Octave compares element-wise; for whole strings this is the common intent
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
            return Ex(code, x.t, P_ADD, neg=True, lit=lit)
        return x

    # ------------------------------------------------------------ ranges and matrices
    def expr_range(self, e: A.Range) -> Ex:
        start = self.expr(e.start)
        stop = self.expr(e.stop)
        step = self.expr(e.step) if e.step is not None else None
        if not (start.t.known and stop.t.known and (step is None or step.t.known)):
            return unknown()
        ints = start.t.base in ("int", "bool") and stop.t.base in ("int", "bool") and (
            step is None or step.t.base in ("int", "bool"))
        if ints:
            args = [self.to_num(start).code, self.to_num(stop).code]
            if step is not None:
                args.insert(1, self.to_num(step).code)
            return Ex(f"colon({', '.join(args)})", vec("int"))
        args = [self.to_real(start).code, self.to_real(stop).code]
        if step is not None:
            args.insert(1, self.to_real(step).code)
        return Ex(f"colon({', '.join(args)})", vec("real"))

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
        if any(x.t.base == "char" for x in allx):
            if len(rows) > 1:
                raise TranslateError("character matrices are not supported")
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
            self._call_node = e
            return self.call_function(name, e.args, e)
        if isinstance(base, A.Index):
            raise TranslateError("chained indexing such as f(x)(i) is not supported")
        # (expr)(args) is not valid Octave; anonymous call @(x)..(3) is rare
        raise TranslateError("unsupported indexing expression")

    def index_value(self, b: Ex, args: list) -> Ex:
        t = b.t
        v = b.code
        nd = len(args)
        if nd == 0:
            return b
        if nd > 2:
            raise TranslateError("arrays with more than two dimensions are not supported")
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
                if not isinstance(a, A.Range):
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
        if t.rank == 0:
            return b
        if t.rank == 1:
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
                return Ex(v, T(t.base, 1, "col"))
            if k == "mask":
                return Ex(f"pack({v}, {subs[0]})", t)
            return Ex(f"{v}({subs[0]})", t)
        # rank 2
        if nd == 1:
            k = kinds[0]
            if k == "colon":
                return Ex(f"reshape({v}, [size({v})])", T(t.base, 1, "col"))
            if k == "mask":
                return Ex(f"pack({v}, {subs[0]})", T(t.base, 1, "col"))
            if k == "scalar":
                return Ex(f"get_linear({v}, {subs[0]})", t.elem())
            # a matrix indexed by a vector takes the shape of the index
            orient = "row" if k == "range" else self.index_orient(args[0])
            return Ex(f"get_linear({v}, {range_to_vector(subs[0], k)})", T(t.base, 1, orient))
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
        key = (node.name, id(self.scope))
        if key not in self.handle_cache:
            name = node.name
            if name in self.functions:
                params = [p for p in self.functions[name].params if p != "varargin"] or ["x"]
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
            saved = (self.scope, self.end_ctx)
            self.scope = sc
            self.end_ctx = []
            try:
                ex = self.expr(spec.node.body)
            finally:
                self.scope, self.end_ctx = saved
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
        exs = [self.expr(a) for a in args]
        if any(not x.t.known for x in exs):
            return unknown()
        if len(exs) != len(node.params):
            raise TranslateError(f"function handle called with {len(exs)} arguments, "
                                 f"expects {len(node.params)}")
        argtypes = tuple(normalize_arg(x.t) for x in exs)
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
                if t.base != "func":
                    if not t.known:
                        return "?"
                    raise TranslateError(f"'{e.name}' is not a function handle")
                uid, name = t.target, e.name
        elif isinstance(e, A.Str):
            uid = self.register_handle(A.FuncHandle(name=e.value, line=getattr(e, "line", 0)))
            name, sc = None, None
        else:
            raise TranslateError("expected a function handle")
        code, spec = self.handle_code(uid, argtypes, name, sc)
        if result_rank is not None and spec.result.known and spec.result.rank != result_rank:
            raise TranslateError("function handle returns a value of the wrong shape")
        return code

    def actual_arg(self, x: Ex, t: T) -> str:
        """Actual argument code matching a specialized dummy of type ``t``."""
        if t.base == "real" and x.t.base != "real":
            return self.to_real(x).code
        if t.base == "bool" and x.t.base != "bool":
            return self.to_bool(x).code
        return x.code

    # ------------------------------------------------------------ user functions
    def get_spec(self, name: str, argtypes: tuple, nargout: int) -> FuncSpec:
        f = self.functions[name]
        uses_nargout = any(isinstance(n, A.Id) and n.name == "nargout" for n in walk_nodes(f.body))
        key = (name, argtypes, nargout if uses_nargout else None)
        spec = self.specs.get(key)
        if spec is None:
            if len(argtypes) > len(f.params) and not (f.params and f.params[-1] == "varargin"):
                raise TranslateError(f"too many arguments in call to '{name}'")
            spec = FuncSpec(func=f, argtypes=argtypes, nargout=nargout if uses_nargout else None)
            spec.is_function = len(f.outputs) == 1
            self.specs[key] = spec
            self.mark_changed()
        if self.scope is not None and self.scope.spec is not None:
            self.scope.spec.callees.add(key)
        elif self.scope is not None and self.scope.kind == "anon":
            s = self.scope
            while s is not None and s.kind == "anon":
                s = s.host
            if s is not None and s.spec is not None:
                s.spec.callees.add(key)
        if self.mode == "infer" and spec.last_pass != self.pass_no and not spec.in_progress:
            self.analyze_spec(spec, nargout)
        return spec

    def analyze_spec(self, spec: FuncSpec, nargout: int):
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
                    sc.vars[p] = t
                    sc.param_types[p] = t
                    if t.rank == 1 and t.orient == "row" and reshapes_to_column(f.body, p):
                        sc.vars[p] = T(t.base, 1, "col", t.target, t.item)
                for o in f.outputs:
                    sc.assigned.add(o)
                find_grow_vars(f.body, sc)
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
                raise TranslateError("varargin{k}: no extra arguments were passed")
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
        for a in args:
            if isinstance(a, (A.AnonFunc, A.FuncHandle)):
                uid = self.register_handle(a)
                exs.append(Ex(f"<handle {uid}>", T("func", target=uid), lit=None))
                exs[-1].node = a
            else:
                exs.append(self.expr(a))
                exs[-1].node = a
        return exs

    def actual_args(self, spec: FuncSpec, exs: list) -> list[str]:
        codes = []
        params = [p for p in spec.func.params if p != "~"]
        names = self.spec_param_names(spec)
        for k, (x, t) in enumerate(zip(exs, spec.argtypes)):
            if t.base == "func":
                p = names[k]
                bound = spec.scope.handle_bindings.get(p) if spec.scope else None
                if bound is None:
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
        exs = self.user_args(name, args)
        if any(not x.t.known for x in exs):
            return "! ?"
        argtypes = tuple(normalize_arg(x.t) for x in exs)
        spec = self.get_spec(name, argtypes, nargout)
        codes = self.actual_args(spec, exs)
        fname = spec.fname or name
        if spec.is_function and statement:
            # result discarded
            t = spec.out_types[0] if spec.out_types else UNKNOWN
            if t.known:
                self.set_var(self.scope, "ans", t)
                self.scope.uses_ans = True
                return f"{self.scope.fname('ans')} = {fname}({', '.join(codes)})"
            return "! ?"
        if not spec.is_function:
            outs = [self.temp_for(t if t.known else REAL) for t in spec.out_types]
            return f"call {fname}({', '.join(codes + outs)})"
        return f"{fname}({', '.join(codes)})"

    def user_multi(self, name: str, args: list, nout: int):
        f = self.functions[name]
        if nout > len(f.outputs):
            raise TranslateError(f"'{name}' returns {len(f.outputs)} values, {nout} requested")
        exs = self.user_args(name, args)
        if any(not x.t.known for x in exs):
            return ("exprs", [unknown()] * nout)
        argtypes = tuple(normalize_arg(x.t) for x in exs)
        spec = self.get_spec(name, argtypes, nout)
        codes = self.actual_args(spec, exs)
        fname = spec.fname or name
        if spec.is_function:
            t = spec.out_types[0] if spec.out_types else UNKNOWN
            return ("exprs", [Ex(f"{fname}({', '.join(codes)})", t)])
        return ("call", fname, codes, list(spec.out_types))

    def call_function(self, name: str, args: list, node) -> Ex:
        """A call used as a value: user function or builtin."""
        if name in self.functions:
            f = self.functions[name]
            if not f.outputs:
                raise TranslateError(f"function '{name}' does not return a value")
            exs = self.user_args(name, args)
            if any(not x.t.known for x in exs):
                return unknown()
            argtypes = tuple(normalize_arg(x.t) for x in exs)
            spec = self.get_spec(name, argtypes, 1)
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
        live = [s for s in self.specs.values() if s.last_pass == self.final_pass]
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
        body = self.run_scope_body(sc, f.body)
        anons = self.emit_anons(sc)
        dummies = []
        decls = []
        copies = []
        for p in sc.params:
            t = sc.param_types[p]
            if t.base == "func":
                bound = sc.handle_bindings.get(p)
                pn = sc.fname(p)
                dummies.append(pn)
                if bound is None:
                    raise TranslateError(f"function handle argument '{p}' of '{f.name}' is never called")
                decls.extend("   " + ln for ln in self.proc_interface(pn, bound))
                continue
            if p in sc.modified_params or p in f.outputs:
                pn = sc.fname(p)
                din = sc.fname(p + "_in")
                dummies.append(din)
                decls.append("   " + self.decl(t, din, intent="in"))
                copies.append(f"   {pn} = {din}")
            else:
                dummies.append(sc.fname(p))
                decls.append("   " + self.decl(t, sc.fname(p), intent="in"))
        recursive = self.is_recursive(spec)
        prefix = "recursive " if recursive else ""
        out_names = [sc.fname(o) for o in f.outputs]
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
        if t.base in ("struct", "cell"):
            tn = self.type_name(t.target) if t.base == "struct" else "cell_t"
            dims = "(:)" if t.rank == 1 or t.base == "cell" else ""
            attrs = ", allocatable" if dims and intent != "in" else ""
            if intent:
                attrs += f", intent({intent})"
            return f"type({tn}){attrs} :: {name}{dims}"
        base = t.base
        if base in ("unknown", "empty"):
            base = "real"
        if base == "char":
            if intent == "in":
                return f"character(len=*), intent(in) :: {name}"
            s = "character(len=:), allocatable"
            if intent:
                s += f", intent({intent})"
            return f"{s} :: {name}"
        ft = {"int": "integer", "real": "real(dp)", "bool": "logical", "complex": "complex(dp)"}[base]
        dims = {0: "", 1: "(:)", 2: "(:,:)"}[t.rank if t.base != "empty" else 2]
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
        # persistent variables keep their values between calls
        for name, init in sc.persistents.items():
            t = sc.vars.get(name, UNKNOWN)
            fn = sc.fname(name)
            prefix, rest = self.decl(t if t.known else REAL, fn).split(" :: ")
            if init is not None:
                ex = self.expr(init)
                lines.append(f"{indent}{prefix}, save :: {rest} = {self.convert(ex, t)}")
                lines.append(f"{indent}logical, save :: {fn.rstrip('_')}_set = .true.")
            else:
                lines.append(f"{indent}{prefix}, save :: {rest}")
                lines.append(f"{indent}logical, save :: {fn.rstrip('_')}_set = .false.")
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
