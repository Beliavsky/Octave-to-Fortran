"""AST rewrites applied before translation.

They give a variable a separate name where Octave code reuses it for values that
one Fortran variable cannot hold:

* a function-handle variable reassigned to other functions (``f = @f_01; ...
  f = @f_02;``): the uses after the k-th assignment refer to ``f_hk``;
* ``x = x'``, ``x = x(:)`` and conversions such as ``x = char(x)``: the
  earlier x is renamed, so each variable has one orientation and class;
* ``x = []`` that only declares a for-loop variable is dropped.

Renamed variables keep their Octave names for display (``ALIASES``).
"""

from __future__ import annotations

import re

from . import ast as A

_COMPOUND = (A.If, A.For, A.While, A.DoUntil, A.Switch, A.TryCatch)


def _walk(node):
    if isinstance(node, (list, tuple)):
        for x in node:
            yield from _walk(x)
        return
    if not isinstance(node, A.Node):
        return
    yield node
    for v in vars(node).values():
        if isinstance(v, (A.Node, list, tuple)):
            yield from _walk(v)


def _is_handle(e) -> bool:
    return isinstance(e, (A.FuncHandle, A.AnonFunc))


def _assigned_names(node) -> set:
    out = set()
    for n in _walk(node):
        if isinstance(n, A.Assign):
            for t in n.targets:
                while isinstance(t, (A.Index, A.CellIndex, A.Field)):
                    t = t.base
                if isinstance(t, A.Id):
                    out.add(t.name)
        elif isinstance(n, A.For):
            out.add(n.var)
    return out


ALIASES: dict = {}     # new variable name -> Octave name (for display)


def split_handle_vars(body: list, protected=()) -> None:
    # a handle assigned whole at its first mention inside a loop body, and not used
    # after the loop: the loop gets its own variable
    used0 = {n.name for n in _walk(body) if isinstance(n, A.Id)}
    for k, st in enumerate(body):
        if not isinstance(st, (A.For, A.While)):
            continue
        names = {s2.targets[0].name for s2 in _walk(st.body) if isinstance(s2, A.Assign)
                 and len(s2.targets) == 1 and isinstance(s2.targets[0], A.Id) and _is_handle(s2.expr)}
        for name in names:
            if name in protected or not _first_use_is_whole_assign(st.body, name):
                continue
            if any(isinstance(n, A.Id) and n.name == name for n in _walk(body[k + 1:])):
                continue
            if not any(isinstance(n, A.Id) and n.name == name for n in _walk(body[:k])):
                continue          # only the loop uses it: nothing to keep apart
            new = f"{name}_loop"
            while new in used0:
                new += "_"
            used0.add(new)
            ALIASES[new] = name
            _rename(st.body, name, new)
    top = {}
    for st in body:
        if isinstance(st, A.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], A.Id) \
                and _is_handle(st.expr):
            top.setdefault(st.targets[0].name, []).append(st)
    used = {n.name for n in _walk(body) if isinstance(n, A.Id)}
    for name, assigns in top.items():
        if len(assigns) < 2 or name in protected:
            continue
        # every other assignment of the name must be absent
        others = [st for st in body if st not in assigns and name in _assigned_names(st)]
        if others:
            continue
        k = 0
        current = name
        for st in body:
            if st in assigns:
                k += 1
                if k > 1:
                    current = f"{name}_h{k}"
                    while current in used:
                        current += "_"
                    used.add(current)
                    ALIASES[current] = name
                    for n in _walk(st.expr):
                        if isinstance(n, A.Id) and n.name == name:
                            n.name = prev
                    st.targets[0].name = current
                prev = current
                continue
            if k > 1:
                for n in _walk(st):
                    if isinstance(n, A.Id) and n.name == name:
                        n.name = current




def _refs_outside_loops(node, name) -> bool:
    """True if ``name`` is referenced other than inside a for loop over it."""
    if isinstance(node, (list, tuple)):
        return any(_refs_outside_loops(x, name) for x in node)
    if not isinstance(node, A.Node):
        return False
    if isinstance(node, A.For) and node.var == name:
        return _refs_outside_loops(node.expr, name)
    if isinstance(node, A.Id) and node.name == name:
        return True
    return any(_refs_outside_loops(v, name) for v in vars(node).values()
               if isinstance(v, (A.Node, list, tuple)))


def drop_loop_var_inits(body: list, protected=()) -> None:
    """Remove ``x = []`` declarations of a variable used only as a for-loop
    variable, so that it can be a scalar."""
    loop_vars = {n.var for n in _walk(body) if isinstance(n, A.For)}
    for name in loop_vars - set(protected):
        inits = [st for st in body if isinstance(st, A.Assign) and len(st.targets) == 1
                 and isinstance(st.targets[0], A.Id) and st.targets[0].name == name
                 and isinstance(st.expr, A.Matrix) and not st.expr.rows]
        if not inits:
            continue
        rest = [st for st in body if st not in inits]
        if _refs_outside_loops(rest, name):
            continue
        body[:] = rest


def spline_pp_rewrite(body: list) -> None:
    """pp = spline(x, y) ... ppval(pp, z): the second becomes spline(x, y, z), and the
    first is dropped when pp has no other use."""
    import copy
    for k, st in enumerate(list(body)):
        if not (isinstance(st, A.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], A.Id)
                and isinstance(st.expr, A.Index) and isinstance(st.expr.base, A.Id)
                and st.expr.base.name == "spline" and len(st.expr.args) == 2):
            continue
        name = st.targets[0].name
        rest = body[body.index(st) + 1:]
        other = False
        for n in _walk(rest):
            if isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.base.name == "ppval" \
                    and len(n.args) == 2 and isinstance(n.args[0], A.Id) and n.args[0].name == name:
                n.base = A.Id("spline", n.line)
                n.args = [copy.deepcopy(st.expr.args[0]), copy.deepcopy(st.expr.args[1]), n.args[1]]
            if isinstance(n, A.Assign) and isinstance(n.expr, A.Index) \
                    and isinstance(n.expr.base, A.Id) and n.expr.base.name == "unmkpp" \
                    and len(n.expr.args) == 1 and isinstance(n.expr.args[0], A.Id) \
                    and n.expr.args[0].name == name:
                # [breaks, coefs, pieces, order] = unmkpp(pp)
                n.expr = A.Index(A.Id("o2f_spline_unmkpp", n.line),
                                 [copy.deepcopy(st.expr.args[0]), copy.deepcopy(st.expr.args[1])], n.line)
        for n in _walk(rest):
            if isinstance(n, A.Id) and n.name == name:
                other = True
        if not other:
            body.remove(st)


EXPENSIVE_FOR_PLOTS = {"delaunay", "treelayout", "delaunayn", "convhull", "convhulln", "voronoi", "hsv2rgb", "interp1",
                       "lsode"}


_IMPURE_CALLS = {"fprintf", "printf", "disp", "display", "error", "warning", "fopen",
                 "fclose", "fwrite", "fputs", "puts", "save", "input", "keyboard",
                 "dlmwrite", "csvwrite", "print", "rand", "randn", "randi", "randperm",
                 "rng", "tic", "toc", "eval", "assignin", "evalin", "exit", "quit"}


def pure_functions(prog) -> set:
    """User functions with no visible effect (no output, files, errors, globals,
    persistent state or random numbers), transitively: a call whose results are
    never used for anything shown can be left out."""
    funcs = prog.functions
    impure = set()
    calls = {}
    bodies = [prog.body] + [f.body for f in funcs.values()]
    handle_targets = {n.name for n in _walk(bodies)
                      if isinstance(n, A.FuncHandle) and n.name in funcs}
    # parameters that receive a function handle somewhere (directly, or through a
    # variable assigned one)
    handle_vars = {t.name for n in _walk(bodies) if isinstance(n, A.Assign)
                   and isinstance(n.expr, (A.FuncHandle, A.AnonFunc))
                   for t in n.targets if isinstance(t, A.Id)}
    handle_params = set()
    for n in _walk(bodies):
        if isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.base.name in funcs:
            for k, a in enumerate(n.args):
                if isinstance(a, (A.FuncHandle, A.AnonFunc)) or \
                        isinstance(a, A.Id) and a.name in handle_vars:
                    params = funcs[n.base.name].params
                    if k < len(params):
                        handle_params.add((n.base.name, params[k]))
    for name, f in funcs.items():
        cs = set()
        for n in _walk(f.body):
            if isinstance(n, A.Global):           # global or persistent state
                impure.add(name)
            if isinstance(n, (A.Assign, A.ExprStmt)) and getattr(n, "printed", False):
                impure.add(name)
            if isinstance(n, A.Command):
                impure.add(name)
            if isinstance(n, A.Id):
                if n.name in _IMPURE_CALLS:
                    impure.add(name)
                elif n.name in funcs:
                    cs.add(n.name)
                elif n.name in f.params and (name, n.name) in handle_params:
                    cs.add("<handle>")     # a function passed in
        calls[name] = cs
    changed = True
    while changed:
        changed = False
        handles_impure = bool(handle_targets & impure)
        for name, cs in calls.items():
            if name in impure:
                continue
            if cs & impure or ("<handle>" in cs and handles_impure):
                impure.add(name)
                changed = True
    return set(funcs) - impure


def drop_plot_only_values(body: list, pure=frozenset(), protected=frozenset(), top=True) -> None:
    """x = delaunay(...) (and the like), or [a, b] = f(...) of a function with no
    visible effect, whose results are used only as arguments of graphics calls
    (which are not translated): drop the computation."""
    from .translator import NOOP_FUNCS
    _drop_graphics_only_loops(body, NOOP_FUNCS)
    removed = True
    while removed:
        removed = _drop_plot_only_pass(body, pure, NOOP_FUNCS, protected, top)
    for st in body:
        for v in vars(st).values():
            if isinstance(v, list) and v and all(isinstance(x, A.Node) for x in v):
                drop_plot_only_values(v, pure, protected, False)
            elif isinstance(v, list):
                for x in v:
                    if isinstance(x, tuple) and len(x) == 2 and isinstance(x[1], list):
                        drop_plot_only_values(x[1], pure, protected, False)


def drop_unused_triangulations(body: list) -> None:
    """t = delaunay(...) / delaunayn(...) whose t is used only as the second
    argument of dsearchn(x, t, xi), which Octave ignores: drop it (dsearchn gets [])."""
    for st in list(body):
        if not (isinstance(st, A.Assign) and len(st.targets) == 1
                and isinstance(st.targets[0], A.Id) and isinstance(st.expr, A.Index)
                and isinstance(st.expr.base, A.Id)
                and st.expr.base.name in ("delaunay", "delaunayn") and not st.printed):
            continue
        name = st.targets[0].name
        tri_args = []
        for n in _walk(body):
            if isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.base.name == "dsearchn" \
                    and len(n.args) == 3 and isinstance(n.args[1], A.Id) and n.args[1].name == name:
                tri_args.append(n)
        uses = [n for n in _walk(body) if isinstance(n, A.Id) and n.name == name
                and n is not st.targets[0]]
        assigns = [n for n in _walk(body) if isinstance(n, A.Assign) and n is not st
                   and any(isinstance(t, A.Id) and t.name == name for t in n.targets)]
        if tri_args and len(uses) == len(tri_args) and not assigns:
            for call in tri_args:
                call.args[1] = A.Matrix(rows=[], line=call.line)
            body.remove(st)
    for st in body:
        for v in vars(st).values():
            if isinstance(v, list) and v and all(isinstance(x, A.Node) for x in v):
                drop_unused_triangulations(v)
            elif isinstance(v, list):
                for x in v:
                    if isinstance(x, tuple) and len(x) == 2 and isinstance(x[1], list):
                        drop_unused_triangulations(x[1])


def _graphics_only(stmts, NOOP_FUNCS) -> bool:
    """Statements that only draw (calls of graphics functions, which are not
    translated), possibly inside if and for."""
    for st in stmts:
        if isinstance(st, A.Comment):
            continue
        if isinstance(st, A.ExprStmt) and isinstance(st.expr, A.Index) \
                and isinstance(st.expr.base, A.Id) and st.expr.base.name in NOOP_FUNCS:
            continue
        if isinstance(st, A.ExprStmt) and isinstance(st.expr, A.Id) and st.expr.name in NOOP_FUNCS:
            continue
        if isinstance(st, A.Command) and st.words and st.words[0] in NOOP_FUNCS:
            continue
        if isinstance(st, A.For) and _graphics_only(st.body, NOOP_FUNCS):
            continue
        if isinstance(st, A.If) and all(_graphics_only(b, NOOP_FUNCS) for _, b in st.clauses) \
                and _graphics_only(st.else_body or [], NOOP_FUNCS):
            continue
        return False
    return True


def _drop_graphics_only_loops(body: list, NOOP_FUNCS) -> None:
    """for loops whose bodies only draw: dropped (with them, the uses of the values
    they would plot)."""
    k = 0
    while k < len(body):
        st = body[k]
        if isinstance(st, A.For) and st.body and _graphics_only(st.body, NOOP_FUNCS):
            del body[k]
            continue
        for v in vars(st).values():
            if isinstance(v, list) and v and all(isinstance(x, A.Node) for x in v):
                _drop_graphics_only_loops(v, NOOP_FUNCS)
            elif isinstance(v, list):
                for x in v:
                    if isinstance(x, tuple) and len(x) == 2 and isinstance(x[1], list):
                        _drop_graphics_only_loops(x[1], NOOP_FUNCS)
        k += 1


def _drop_plot_only_pass(body: list, pure, NOOP_FUNCS, protected=frozenset(), top=True) -> bool:
    """One pass of drop_plot_only_values over body; True if a statement was dropped."""
    removed_any = False
    for st in list(body):
        if not (isinstance(st, A.Assign) and st.targets
                and all(isinstance(t, (A.Id, A.Tilde)) for t in st.targets)
                and isinstance(st.expr, A.Index) and isinstance(st.expr.base, A.Id)
                and (st.expr.base.name in EXPENSIVE_FOR_PLOTS
                     or st.expr.base.name in pure)
                and not st.printed):
            continue
        names = {t.name for t in st.targets if isinstance(t, A.Id)}
        if names & set(protected):
            continue        # a function's result (or a global): used by its caller
        ok, used = True, False
        graphics_ids = set()
        for n in _walk(body):
            if isinstance(n, (A.Index, A.ExprStmt)):
                call = n.expr if isinstance(n, A.ExprStmt) else n
                if isinstance(call, A.Index) and isinstance(call.base, A.Id) \
                        and call.base.name in NOOP_FUNCS:
                    for m in _walk(call.args):
                        if isinstance(m, A.Id) and m.name in names:
                            graphics_ids.add(id(m))
                            used = True
        def droppable(a):
            # another assignment of the names that is itself a plot-only value
            return isinstance(a, A.Assign) and a.targets \
                and all(isinstance(t, (A.Id, A.Tilde)) for t in a.targets) \
                and isinstance(a.expr, A.Index) and isinstance(a.expr.base, A.Id) \
                and (a.expr.base.name in EXPENSIVE_FOR_PLOTS or a.expr.base.name in pure) \
                and not a.printed \
                and {t.name for t in a.targets if isinstance(t, A.Id)} == names
        others = []
        for n in _walk(body):
            if isinstance(n, A.Assign) and n is not st and any(
                    isinstance(t, A.Id) and t.name in names for t in n.targets):
                if not droppable(n):
                    ok = False
                    break
                others.append(n)
                continue
            if isinstance(n, A.Id) and n.name in names and id(n) not in graphics_ids \
                    and not any(n is t for t in st.targets) \
                    and not any(n is t for a in others for t in a.targets) \
                    and not any(n is t for a in _walk(body) if droppable(a) for t in a.targets):
                ok = False
                break
        if ok and (used or top):
            # used only by graphics calls (or, seen over the whole body, not at all):
            # the computation goes
            body.remove(st)
            removed_any = True
    return removed_any


def complex_eig_rewrite(body: list) -> None:
    """eig(A) in a function that also takes imag(...), or whose result is only
    displayed: eigenvalues as complex values (a nonsymmetric A may have complex ones;
    a complex vector with zero imaginary parts displays as a real one)."""
    for n in _walk(body):
        if isinstance(n, A.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], A.Id) \
                and isinstance(n.expr, A.Index) and isinstance(n.expr.base, A.Id) \
                and n.expr.base.name == "eig" and len(n.expr.args) == 1:
            name = n.targets[0].name
            uses = [m for m in _walk(body) if isinstance(m, A.Id) and m.name == name
                    and m is not n.targets[0]]
            shown = {id(m) for st in _walk(body) if isinstance(st, A.ExprStmt)
                     and isinstance(st.expr, A.Index) and isinstance(st.expr.base, A.Id)
                     and st.expr.base.name in ("disp", "display") and len(st.expr.args) == 1
                     and isinstance(st.expr.args[0], A.Id) for m in [st.expr.args[0]]}
            assigns = [m for m in _walk(body) if isinstance(m, A.Assign) and any(
                isinstance(t, A.Id) and t.name == name for t in m.targets)]
            if uses and len(assigns) == 1 and all(id(m) in shown for m in uses):
                n.expr.base.name = "o2f_eig_c"
    if not any(isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.base.name == "imag"
               for n in _walk(body)):
        return
    for n in _walk(body):
        if isinstance(n, A.Assign) and len(n.targets) == 1 and isinstance(n.expr, A.Index) \
                and isinstance(n.expr.base, A.Id) and n.expr.base.name == "eig" \
                and len(n.expr.args) == 1:
            n.expr.base.name = "o2f_eig_c"


def fminbnd_output_rewrite(body: list) -> None:
    """[x, fx, flag, output] = fminbnd(...) whose output is used only as
    output.iterations: a plain variable holding the iteration count."""
    for st in _walk(body):
        if isinstance(st, A.Assign) and len(st.targets) == 4 and isinstance(st.expr, A.Index) \
                and isinstance(st.expr.base, A.Id) and st.expr.base.name == "fminbnd" \
                and isinstance(st.targets[3], A.Id):
            name = st.targets[3].name
            fields = [n for n in _walk(body) if isinstance(n, A.Field)
                      and isinstance(n.base, A.Id) and n.base.name == name]
            ids = [n for n in _walk(body) if isinstance(n, A.Id) and n.name == name]
            if fields and all(f.name == "iterations" for f in fields) \
                    and len(ids) == len(fields) + 1:
                new = f"{name}_iterations"
                st.targets[3] = A.Id(new, st.line)
                for n in _walk(body):
                    for k, v in vars(n).items():
                        if isinstance(v, A.Field) and isinstance(v.base, A.Id) \
                                and v.base.name == name:
                            setattr(n, k, A.Id(new, v.line))
                        elif isinstance(v, list):
                            for i, x in enumerate(v):
                                if isinstance(x, A.Field) and isinstance(x.base, A.Id) \
                                        and x.base.name == name:
                                    v[i] = A.Id(new, x.line)


INT_RANGES = {"int8": (-128, 127), "uint8": (0, 255), "int16": (-32768, 32767),
              "uint16": (0, 65535), "int32": (-2147483648, 2147483647)}
_SAT_OPS = ("+", "-", "*", "/", ".*", "./")


def _int_class(e, var_cls: dict):
    """The integer class (int8, uint8, ...) of an expression, as far as it is known."""
    if isinstance(e, A.Id):
        return var_cls.get(e.name)
    if isinstance(e, A.Index) and isinstance(e.base, A.Id):
        name = e.base.name
        if name in INT_RANGES and len(e.args) == 1 and name not in var_cls:
            return name
        if name == "o2f_sat" and len(e.args) == 3:
            return e.args[0].cls if hasattr(e.args[0], "cls") else _sat_class(e)
        if name in ("mod", "rem", "abs", "min", "max") and e.args:
            for a in e.args:
                c = _int_class(a, var_cls)
                if c:
                    return c
        return None
    if isinstance(e, A.BinOp) and e.op in _SAT_OPS:
        return _int_class(e.left, var_cls) or _int_class(e.right, var_cls)
    if isinstance(e, A.UnOp) and e.op in ("-", "+"):
        return _int_class(e.operand, var_cls)
    return None


def _sat_class(e):
    lo, hi = (float(a.text) if isinstance(a, A.Num) else -float(a.operand.text)
              for a in e.args[1:])
    for k, (l, h) in INT_RANGES.items():
        if (l, h) == (lo, hi):
            return k
    return None


def _num(v: int, line: int):
    return A.Num(str(v), line) if v >= 0 else A.UnOp("-", A.Num(str(-v), line), line)


def integer_class_rewrite(body: list, params=()) -> None:
    """Arithmetic on integer-class values (x = uint8(...)) rounds and saturates in
    Octave: wrap each such operation in o2f_sat(value, lo, hi). Variables count as
    one class when every assignment to them gives that class."""
    if not any(isinstance(n, A.Index) and isinstance(n.base, A.Id)
               and n.base.name in INT_RANGES for n in _walk(body)):
        return
    assigns, banned = {}, set(params)
    for n in _walk(body):
        if isinstance(n, A.Assign):
            for t in n.targets:
                if isinstance(t, A.Id) and len(n.targets) == 1 and n.op == "=":
                    assigns.setdefault(t.name, []).append(n.expr)
                else:
                    root = t
                    while isinstance(root, (A.Index, A.Field, A.CellIndex)):
                        root = root.base
                    if isinstance(root, A.Id):
                        banned.add(root.name)
        elif isinstance(n, A.For):
            banned.add(n.var)
        elif isinstance(n, (A.Global,)):
            banned.update(n.names)
    var_cls = {}
    has_inline = any(isinstance(n, A.BinOp) and n.op in _SAT_OPS and _int_class(n, {})
                     for n in _walk(body))
    changed = True
    while changed:
        changed = False
        for v, exprs in assigns.items():
            if v in banned or v in var_cls:
                continue
            cs = {_int_class(e, var_cls) for e in exprs}
            if len(cs) == 1 and None not in cs:
                var_cls[v] = cs.pop()
                changed = True
    if not var_cls and not has_inline:
        return

    def tr(node):
        if isinstance(node, list):
            return [tr(x) for x in node]
        if isinstance(node, tuple):
            return tuple(tr(x) for x in node)
        if not isinstance(node, A.Node):
            return node
        for k, v in vars(node).items():
            if isinstance(v, (A.Node, list, tuple)):
                setattr(node, k, tr(v))
        if isinstance(node, A.BinOp) and node.op in _SAT_OPS or \
                isinstance(node, A.UnOp) and node.op == "-":
            c = _int_class(node, var_cls)
            if c:
                lo, hi = INT_RANGES[c]
                line = getattr(node, "line", 0)
                # computed in double (no 32-bit overflow), then rounded and saturated
                if isinstance(node, A.BinOp):
                    node.left = A.Index(A.Id("o2f_dbl", line), [node.left], line)
                    node.right = A.Index(A.Id("o2f_dbl", line), [node.right], line)
                else:
                    node.operand = A.Index(A.Id("o2f_dbl", line), [node.operand], line)
                return A.Index(A.Id("o2f_sat", line), [node, _num(lo, line), _num(hi, line)],
                               line)
        return node
    body[:] = tr(body)


def inline_struct_query_rewrite(node) -> None:
    """isfield / fieldnames / numfields of an inline struct('a', ..., 'b', ...) with
    literal field names: the answer is known (the struct is never stored)."""
    def ctor_fields(e):
        if isinstance(e, A.Index) and isinstance(e.base, A.Id) and e.base.name == "struct" \
                and len(e.args) % 2 == 0 and all(isinstance(a, A.Str) for a in e.args[0::2]):
            return [a.value for a in e.args[0::2]]
        return None

    def repl(n):
        if isinstance(n, list):
            return [repl(x) for x in n]
        if isinstance(n, tuple):
            return tuple(repl(x) for x in n)
        if not isinstance(n, A.Node):
            return n
        for k, v in vars(n).items():
            if isinstance(v, (A.Node, list, tuple)):
                setattr(n, k, repl(v))
        if isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.args:
            fields = ctor_fields(n.args[0])
            line = getattr(n, "line", 0)
            if fields is not None:
                if n.base.name == "isfield" and len(n.args) == 2 and isinstance(n.args[1], A.Str):
                    return A.Id("true" if n.args[1].value in fields else "false", line)
                if n.base.name == "numfields" and len(n.args) == 1:
                    return A.Num(str(len(fields)), line)
                if n.base.name == "fieldnames" and len(n.args) == 1:
                    return A.Cell(rows=[[A.Str(f, line)] for f in fields], line=line)
        return n
    repl(node)


def _is_literal_value(e) -> bool:
    if isinstance(e, (A.Num, A.Str)):
        return True
    if isinstance(e, A.UnOp) and e.op in ("-", "+"):
        return _is_literal_value(e.operand)
    if isinstance(e, A.Matrix):
        return all(_is_literal_value(x) for r in e.rows for x in r)
    return False


def _literal_span(e, n):
    """(a, b) of a literal range a:b within 1..n, else None."""
    if isinstance(e, A.Range) and getattr(e, "step", None) is None \
            and isinstance(e.start, A.Num) and e.start.is_int \
            and isinstance(e.stop, A.Num) and e.stop.is_int:
        a, b = int(e.start.text), int(e.stop.text)
        if 1 <= a <= b <= n:
            return a, b
    return None


def literal_cell_rewrite(body: list) -> None:
    """c = {lit1, lit2, ...} with literal elements (of different kinds), assigned once
    and never changed, read only as c{k} with a literal k or as c{:} in an argument
    list: the literals themselves (the element types are then known)."""
    assigns = {}
    for n in _walk(body):
        if isinstance(n, A.Assign):
            for t in n.targets:
                r = t
                while isinstance(r, (A.Index, A.Field, A.CellIndex)):
                    r = r.base
                if isinstance(r, A.Id):
                    assigns.setdefault(r.name, []).append((n, t))
        elif isinstance(n, A.For):
            assigns.setdefault(n.var, []).append((n, None))
    for name, lst in assigns.items():
        if len(lst) != 1:
            continue
        st, tgt = lst[0]
        if not (isinstance(st, A.Assign) and isinstance(tgt, A.Id) and len(st.targets) == 1
                and isinstance(st.expr, A.Cell)):
            continue
        rows = [r for r in st.expr.rows if r]
        if len(rows) > 1 and any(len(r) != 1 for r in rows):
            continue
        items = [x for r in rows for x in r]
        if not items or not all(_is_literal_value(x) for x in items):
            continue
        kinds = {isinstance(x, A.Str) for x in items}
        if len(kinds) < 2:
            continue            # one kind: the cell array works as it is
        uses, ok = [], True
        parents = {}
        for n in _walk(body):
            for v in vars(n).values():
                for c in (v if isinstance(v, list) else [v]):
                    if isinstance(c, A.Node):
                        parents[id(c)] = n
        for n in _walk(body):
            if isinstance(n, A.Id) and n.name == name and n is not tgt:
                par = parents.get(id(n))
                if isinstance(par, A.CellIndex) and par.base is n and len(par.args) == 1 and (
                        isinstance(par.args[0], A.Num) and par.args[0].is_int
                        and 1 <= int(par.args[0].text) <= len(items)
                        or isinstance(par.args[0], A.Colon)
                        or _literal_span(par.args[0], len(items)) is not None):
                    uses.append(par)
                elif isinstance(par, A.Index) and isinstance(par.base, A.Id) and n is not par.base \
                        and par.base.name in ("numel", "length", "size", "iscell", "isempty",
                                              "columns", "rows"):
                    continue
                else:
                    ok = False
                    break
        if not ok or not uses:
            continue
        import copy as _copy
        spans = {}
        for u in uses:
            if isinstance(u.args[0], A.Colon):
                spans[id(u)] = (1, len(items))
            elif _literal_span(u.args[0], len(items)) is not None:
                spans[id(u)] = _literal_span(u.args[0], len(items))
        colon_ids = set(spans)

        def repl(node):
            if isinstance(node, list):
                out = []
                for x in node:
                    if isinstance(x, A.CellIndex) and id(x) in colon_ids:
                        lo, hi = spans[id(x)]
                        out.extend(_copy.deepcopy(items[lo - 1:hi]))   # c{:}, c{a:b}
                    else:
                        out.append(repl(x))
                return out
            if isinstance(node, tuple):
                return tuple(repl(x) for x in node)
            if not isinstance(node, A.Node):
                return node
            if isinstance(node, A.CellIndex) and any(node is u for u in uses) \
                    and id(node) not in colon_ids:
                return _copy.deepcopy(items[int(node.args[0].text) - 1])
            for k, v in vars(node).items():
                if isinstance(v, (A.Node, list, tuple)):
                    setattr(node, k, repl(v))
            return node
        body[:] = repl(body)


def struct_array_ctor_rewrite(body: list) -> None:
    """s = struct('a', {v1, v2, ...}, 'b', w, ...) with literal cell values, as the
    first mention of s: one assignment per element and field (s(k).a = vk, with a
    non-cell value repeated); with empty cells ({}), nothing (s(end+1).a = ...
    then builds the array)."""
    for k, st in enumerate(list(body)):
        if not (isinstance(st, A.Assign) and len(st.targets) == 1 and st.op == "="
                and isinstance(st.targets[0], A.Id) and isinstance(st.expr, A.Index)
                and isinstance(st.expr.base, A.Id) and st.expr.base.name == "struct"
                and st.expr.args and len(st.expr.args) % 2 == 0 and not st.printed):
            continue
        args = st.expr.args
        names, vals = args[0::2], args[1::2]
        if not all(isinstance(n, A.Str) for n in names) \
                or not any(isinstance(v, A.Cell) for v in vals):
            continue
        cells = {}
        ok = True
        for n, v in zip(names, vals):
            if isinstance(v, A.Cell):
                rows = [r for r in v.rows if r]
                if len(rows) > 1 and any(len(r) != 1 for r in rows):
                    ok = False          # a 2-D cell
                    break
                items = [x for r in rows for x in r]
                cells[n.value] = items
        lens = {len(v) for v in cells.values()}
        if not ok or len(lens) != 1:
            continue
        count = lens.pop()
        name = st.targets[0].name
        i = body.index(st)
        if any(isinstance(m, A.Id) and m.name == name for m in _walk(body[:i])):
            continue            # s held something before: not handled here
        line = st.line
        new = []
        for e in range(1, count + 1):
            for n, v in zip(names, vals):
                val = cells[n.value][e - 1] if n.value in cells else v
                tgt = A.Field(base=A.Index(A.Id(name, line), [A.Num(str(e), line)], line),
                              name=n.value, line=line)
                new.append(A.Assign([tgt], val, False, line=line))
        body[i:i + 1] = new


def _const_truth(e):
    """True or False for a condition that is a constant (true, false, 1, 0), else None."""
    if isinstance(e, A.Id) and e.name in ("true", "false"):
        return e.name == "true"
    if isinstance(e, A.Num) and not e.is_imag:
        try:
            return float(e.text) != 0.0
        except ValueError:
            return None
    if isinstance(e, A.Index) and isinstance(e.base, A.Id) and e.base.name in ("true", "false") \
            and not e.args:
        return e.base.name == "true"
    return None


def constant_if_rewrite(body: list) -> None:
    """if true ... else ... end (a switch left in the source): the branch taken, in
    place of the if (the other branch never runs)."""
    k = 0
    while k < len(body):
        st = body[k]
        if isinstance(st, A.If) and st.clauses:
            truth = _const_truth(st.clauses[0][0])
            if truth is True:
                body[k:k + 1] = st.clauses[0][1]
                continue
            if truth is False:
                if len(st.clauses) > 1:
                    st.clauses = st.clauses[1:]
                    continue
                body[k:k + 1] = st.else_body or []
                continue
        for v in vars(st).values():
            if isinstance(v, list) and v and all(isinstance(x, A.Node) for x in v):
                constant_if_rewrite(v)
            elif isinstance(v, list):
                for x in v:
                    if isinstance(x, tuple) and len(x) == 2 and isinstance(x[1], list):
                        constant_if_rewrite(x[1])
        k += 1


_DISPATCH_COUNT = [0]


def _handle_arity(prog, e):
    """Number of arguments of a handle expression (None if not known)."""
    if isinstance(e, A.AnonFunc):
        return len(e.params)
    if isinstance(e, A.FuncHandle):
        f = prog.functions.get(e.name)
        if f is not None:
            return len([q for q in f.params if q != "varargin"])
    return None


def dispatch_handle_vars(prog, body: list, host_params=(), protected=()) -> None:
    """v = @f1 in one place and v = @f2 (or another anonymous function) in another,
    the function chosen at run time: each assignment records which one (v_sel = k),
    and v is one anonymous function that calls o2f_dispatch_N(v_sel, args), which
    calls function k.  Members must take the same number of arguments; anonymous
    ones must use no variables of their host (they become named functions)."""
    from .parser import parse
    assigns = {}
    other = set()
    for n in _walk(body):
        if isinstance(n, A.Assign):
            for t in n.targets:
                r = t
                while isinstance(r, (A.Index, A.Field, A.CellIndex)):
                    r = r.base
                if not isinstance(r, A.Id):
                    continue
                if len(n.targets) == 1 and isinstance(t, A.Id) and n.op == "=" \
                        and isinstance(n.expr, (A.FuncHandle, A.AnonFunc)):
                    assigns.setdefault(t.name, []).append(n)
                else:
                    other.add(r.name)
        elif isinstance(n, A.For):
            other.add(n.var)
    host_vars = {t.name for n in _walk(body) if isinstance(n, A.Assign)
                 for t in n.targets if isinstance(t, A.Id)} | set(host_params)
    for name, sts in assigns.items():
        if name in other or name in protected or name in host_params or len(sts) < 2:
            continue
        keys = []
        for st in sts:
            e = st.expr
            keys.append(("f", e.name) if isinstance(e, A.FuncHandle) else ("a", e.uid))
        if len(set(keys)) < 2:
            continue
        arities = {_handle_arity(prog, st.expr) for st in sts}
        if len(arities) != 1 or None in arities:
            continue
        nargs = arities.pop()
        members, index_of, member_caps, caps_of = [], {}, [], {}
        for st, key in zip(sts, keys):
            e = st.expr
            if key in index_of:
                continue
            if isinstance(e, A.AnonFunc):
                # variables of its host it uses: passed as extra arguments, their values
                # saved where the handle is made (as the anonymous function captures them)
                free = {n.name for n in _walk(e.body) if isinstance(n, A.Id)} - set(e.params)
                caps = sorted(free & host_vars)
                _DISPATCH_COUNT[0] += 1
                fname = f"o2f_lifted_{_DISPATCH_COUNT[0]}"
                f = A.Function(name=fname, params=list(e.params) + caps, outputs=["o2f_r"],
                               body=[A.Assign([A.Id("o2f_r", e.line)], e.body, False, line=e.line)],
                               line=e.line)
                f.src_lines = []
                prog.functions[fname] = f
                members.append(fname)
            else:
                caps = []
                members.append(e.name)
            member_caps.append(caps)
            index_of[key] = len(members)
            caps_of[key] = caps
        all_caps = sorted({c for cs in member_caps for c in cs})
        _DISPATCH_COUNT[0] += 1
        k = _DISPATCH_COUNT[0]
        dname = f"o2f_dispatch_{k}"
        params = [f"o2f_a{i}" for i in range(1, nargs + 1)]
        plist = ", ".join(params)
        cparams = [f"o2f_c_{c}" for c in all_caps]
        dlist = ", ".join(["o2f_sel"] + params + cparams)
        lines = [f"function o2f_r = {dname}({dlist})"]
        for i, m in enumerate(members, 1):
            kw = "if" if i == 1 else "elseif"
            lines.append(f"  {kw} (o2f_sel == {i})")
            margs = ", ".join(params + [f"o2f_c_{c}" for c in member_caps[i - 1]])
            lines.append(f"    o2f_r = {m}({margs});")
        lines.append("  else")
        lines.append(f"    error('function handle not set');")
        lines.append("  end")
        lines.append("end")
        sub = parse("\n".join(lines) + "\n")
        for fn in sub.functions.values():
            fn.src_lines = lines
        prog.functions.update(sub.functions)
        sel = f"{name}_sel"
        clist = ", ".join([sel] + params + [f"{name}_cap_{c}" for c in all_caps])
        shared = parse(f"o2f_tmp = @({plist}) {dname}({clist});\n").body[0].expr
        for st, key in zip(sts, keys):
            st.expr = shared
            st.o2f_dispatch_sel = (sel, index_of[key], [(f"{name}_cap_{c}", c) for c in caps_of[key]])
        _insert_sel_assigns(body, {id(st) for st in sts})


def _insert_sel_assigns(stmts: list, ids: set) -> None:
    """Before each rewritten handle assignment, the assignment of its selector."""
    k = 0
    while k < len(stmts):
        st = stmts[k]
        if id(st) in ids:
            sel, i, caps = st.o2f_dispatch_sel
            new = [A.Assign([A.Id(sel, st.line)], A.Num(str(i), st.line), False, line=st.line)]
            new += [A.Assign([A.Id(cv, st.line)], A.Id(c, st.line), False, line=st.line) for cv, c in caps]
            stmts[k:k] = new
            k += len(new) + 1
            continue
        for v in vars(st).values():
            if isinstance(v, list) and v and all(isinstance(x, A.Node) for x in v):
                _insert_sel_assigns(v, ids)
            elif isinstance(v, list):
                for x in v:
                    if isinstance(x, tuple) and len(x) == 2 and isinstance(x[1], list):
                        _insert_sel_assigns(x[1], ids)
        k += 1


def imag_sqrt_rewrite(body: list) -> None:
    """v = sqrt(e) where the code takes imag(v): v is meant to be complex when e is
    negative (Octave decides that at run time), so the sqrt is taken of complex(e)."""
    imag_of = set()
    for n in _walk(body):
        if isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.base.name == "imag" \
                and len(n.args) == 1 and isinstance(n.args[0], A.Id):
            imag_of.add(n.args[0].name)
    if not imag_of:
        return
    for n in _walk(body):
        if isinstance(n, A.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], A.Id) \
                and n.targets[0].name in imag_of and isinstance(n.expr, A.Index) \
                and isinstance(n.expr.base, A.Id) and n.expr.base.name == "sqrt" and len(n.expr.args) == 1:
            a = n.expr.args[0]
            if not (isinstance(a, A.Index) and isinstance(a.base, A.Id) and a.base.name == "complex"):
                n.expr.args[0] = A.Index(base=A.Id("complex", n.line), args=[a], line=n.line)


def imag_sqrt_program(prog) -> None:
    """[r1, r2] = f(...) where the caller takes imag(r1): in f, the sqrt(e) that the
    output r1 is computed from is taken of complex(e) (Octave makes it complex when e
    is negative)."""
    wanted = {}
    for body in [prog.body] + [f.body for f in prog.functions.values()]:
        imag_of = {n.args[0].name for n in _walk(body)
                   if isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.base.name == "imag"
                   and len(n.args) == 1 and isinstance(n.args[0], A.Id)}
        if not imag_of:
            continue
        for n in _walk(body):
            if isinstance(n, A.Assign) and isinstance(n.expr, A.Index) \
                    and isinstance(n.expr.base, A.Id) and n.expr.base.name in prog.functions:
                for k, t in enumerate(n.targets):
                    if isinstance(t, A.Id) and t.name in imag_of:
                        wanted.setdefault(n.expr.base.name, set()).add(k)
    for fname, ks in wanted.items():
        f = prog.functions[fname]
        need = {f.outputs[k] for k in ks if k < len(f.outputs)}
        assigns = [n for n in _walk(f.body) if isinstance(n, A.Assign)]
        changed = True
        while changed:
            changed = False
            for n in assigns:
                if any(isinstance(t, A.Id) and t.name in need for t in n.targets):
                    for m in _walk(n.expr):
                        if isinstance(m, A.Id) and m.name not in need:
                            need.add(m.name)
                            changed = True
        chain = [n for n in assigns if any(isinstance(t, A.Id) and t.name in need for t in n.targets)]
        sqrts = [(n, m) for n in chain for m in _walk(n.expr)
                 if isinstance(m, A.Index) and isinstance(m.base, A.Id) and m.base.name == "sqrt"
                 and len(m.args) == 1 and not isinstance(m.args[0], A.Num)
                 and not (isinstance(m.args[0], A.Index) and isinstance(m.args[0].base, A.Id)
                          and m.args[0].base.name == "complex")]
        if not sqrts:
            continue
        for n, m in sqrts:
            m.args[0] = A.Index(base=A.Id("complex", n.line), args=[m.args[0]], line=n.line)
        for n in chain:
            if len(n.targets) == 1 and isinstance(n.targets[0], A.Id) \
                    and not (isinstance(n.expr, A.Index) and isinstance(n.expr.base, A.Id)
                             and n.expr.base.name == "o2f_narrow"):
                # Octave keeps a complex value whose imaginary part is zero as a real
                n.expr = A.Index(base=A.Id("o2f_narrow", n.line), args=[n.expr], line=n.line)


def eye_display_rewrite(body: list) -> None:
    """A = eye(...) shown (no semicolon): Octave's eye is a diagonal matrix, shown
    with a 'Diagonal Matrix' header."""
    from .parser import parse
    def visit(stmts):
        k = 0
        while k < len(stmts):
            st = stmts[k]
            if isinstance(st, A.Assign) and st.printed and st.op == "=" and len(st.targets) == 1 \
                    and isinstance(st.targets[0], A.Id) and isinstance(st.expr, A.Index) \
                    and isinstance(st.expr.base, A.Id) and st.expr.base.name == "eye" \
                    and 1 <= len(st.expr.args) <= 2 \
                    and not any(isinstance(a, A.Str) for a in st.expr.args):
                nm = st.targets[0].name
                st.printed = False
                extra = parse(f"if (numel({nm}) > 1)\n fprintf('{nm} =\\n\\nDiagonal Matrix\\n\\n'); "
                              f"disp({nm}); fprintf('\\n');\nelse\n {nm}\nend\n").body
                for x in extra:
                    x.line = st.line
                stmts[k + 1:k + 1] = extra
                k += 1 + len(extra)
                continue
            for v in vars(st).values():
                if isinstance(v, list) and v and all(isinstance(x, A.Node) for x in v):
                    visit(v)
                elif isinstance(v, list):
                    for x in v:
                        if isinstance(x, tuple) and len(x) == 2 and isinstance(x[1], list):
                            visit(x[1])
            k += 1
    visit(body)


def functions_name_rewrite(body: list) -> None:
    """p = functions(h) with h always @name, read only as p.function: the name."""
    assigns: dict = {}
    for n in _walk(body):
        if isinstance(n, A.Assign):
            for t in n.targets:
                r = _root_of(t)
                if r is not None:
                    assigns.setdefault(r, []).append(n)
    for name, nodes in list(assigns.items()):
        if len(nodes) != 1:
            continue
        st = nodes[0]
        if not (len(st.targets) == 1 and isinstance(st.targets[0], A.Id)
                and _is_call(st.expr, "functions", 1) and isinstance(st.expr.args[0], A.Id)):
            continue
        h = st.expr.args[0].name
        hs = assigns.get(h, [])
        if not hs or not all(len(x.targets) == 1 and isinstance(x.targets[0], A.Id)
                             and isinstance(x.expr, A.FuncHandle) for x in hs):
            continue
        fnames = {x.expr.name for x in hs}
        if len(fnames) != 1:
            continue
        fname = fnames.pop()
        uses = [n for n in _walk(body) if isinstance(n, A.Id) and n.name == name]
        fields = [n for n in _walk(body) if isinstance(n, A.Field) and isinstance(n.base, A.Id)
                  and n.base.name == name]
        if len(uses) != len(fields) + 1 or any(f.name != "function" for f in fields):
            continue        # p is used otherwise
        def put(n):
            if isinstance(n, A.Field) and isinstance(n.base, A.Id) and n.base.name == name:
                return A.Str(fname, n.line)
            return None
        for i, x in enumerate(body):
            body[i] = _transform(x, put)
        st.expr = A.Str(fname, st.line)      # p itself is no longer read


def empty_column_growth_rewrite(body: list) -> None:
    """x = zeros(0, 1) grown only by x(i) = ...: Octave makes it a row (an empty
    array grown by a linear index becomes a row), so start it as zeros(1, 0)."""
    inits, others = {}, {}
    for n in _walk(body):
        if not isinstance(n, A.Assign):
            continue
        for t in n.targets:
            r = _root_of(t)
            if r is None:
                continue
            if len(n.targets) == 1 and isinstance(t, A.Id) and _is_call(n.expr, "zeros", 2) \
                    and all(isinstance(a, A.Num) for a in n.expr.args) \
                    and [float(a.text) for a in n.expr.args] == [0.0, 1.0]:
                inits.setdefault(r, []).append(n)
            elif isinstance(t, A.Index) and isinstance(t.base, A.Id) and len(t.args) == 1 \
                    and not isinstance(t.args[0], A.Colon):
                others.setdefault(r, set()).add("linear")
            else:
                others.setdefault(r, set()).add("other")
    for name, nodes in inits.items():
        if others.get(name) != {"linear"}:
            continue
        # x must not be stacked under or over other values ([x; y])
        if any(isinstance(m, A.Matrix) and len(m.rows) > 1
               and any(isinstance(x, A.Id) and x.name == name for row in m.rows for x in row)
               for m in _walk(body)):
            continue
        for n in nodes:
            n.expr.args = [A.Num("1"), A.Num("0")]


def _root_of(t):
    while isinstance(t, (A.Index, A.CellIndex, A.Field)):
        t = t.base
    return t.name if isinstance(t, A.Id) else None


def eig_display_rewrite(body: list) -> None:
    """[V, D] = eig(A): Octave's D is a diagonal matrix, shown by disp(D) or D with a
    'Diagonal Matrix' header (until D is assigned again)."""
    from .parser import parse

    def assigns(st, nm):
        return any(isinstance(n, A.Assign) and any(_root_of(t) == nm for t in n.targets)
                   for n in _walk(st))

    def visit(stmts):
        k = 0
        while k < len(stmts):
            st = stmts[k]
            if isinstance(st, A.Assign) and len(st.targets) == 2 and isinstance(st.targets[1], A.Id) \
                    and _is_call(st.expr, "eig", 1):
                nm = st.targets[1].name
                j = k + 1
                while j < len(stmts):
                    s2 = stmts[j]
                    if isinstance(s2, A.ExprStmt) and _is_call(s2.expr, "disp", 1) \
                            and isinstance(s2.expr.args[0], A.Id) and s2.expr.args[0].name == nm:
                        new = parse(f"if (numel({nm}) > 1)\n fprintf('Diagonal Matrix\\n\\n');\nend\n"
                                    f"disp({nm});\n").body
                    elif isinstance(s2, A.ExprStmt) and isinstance(s2.expr, A.Id) \
                            and s2.expr.name == nm and getattr(s2, "printed", False):
                        new = parse(f"if (numel({nm}) > 1)\n fprintf('{nm} =\\n\\nDiagonal Matrix\\n\\n'); "
                                    f"disp({nm}); fprintf('\\n');\nelse\n {nm}\nend\n").body
                    else:
                        e2 = s2.expr if isinstance(s2, A.Assign) else None
                        if isinstance(s2, A.Assign) and len(s2.targets) == 1 \
                                and isinstance(s2.targets[0], A.Id) and s2.targets[0].name == nm \
                                and isinstance(e2, A.BinOp) and e2.op in ("*", ".*", "/", "./") \
                                and (isinstance(e2.left, A.Id) and e2.left.name == nm
                                     and isinstance(e2.right, A.Num)
                                     or e2.op in ("*", ".*") and isinstance(e2.left, A.Num)
                                     and isinstance(e2.right, A.Id) and e2.right.name == nm):
                            if s2.printed:
                                break
                            j += 1          # a multiple of a diagonal matrix is one
                            continue
                        if assigns(s2, nm):
                            break
                        j += 1
                        continue
                    for x in new:
                        for n in _walk(x):
                            if hasattr(n, "line"):
                                n.line = s2.line
                    stmts[j:j + 1] = new
                    j += len(new)
            for v in vars(st).values():
                if isinstance(v, list) and v and all(isinstance(x, A.Node) for x in v):
                    visit(v)
                elif isinstance(v, list):
                    for x in v:
                        if isinstance(x, tuple) and len(x) == 2 and isinstance(x[1], list):
                            visit(x[1])
            k += 1
    visit(body)


def _is_call(e, name, nargs=None):
    return isinstance(e, A.Index) and isinstance(e.base, A.Id) and e.base.name == name \
        and (nargs is None or len(e.args) == nargs)


def _permute_of(e, perm):
    """X if e is permute(X, perm) (perm a literal row), else None."""
    if not _is_call(e, "permute", 2) or not isinstance(e.args[1], A.Matrix):
        return None
    rows = e.args[1].rows
    if len(rows) != 1 or len(rows[0]) != len(perm):
        return None
    if not all(isinstance(x, A.Num) and float(x.text) == q for x, q in zip(rows[0], perm)):
        return None
    return e.args[0]


def _sum_sq3(e, name):
    """e is sum(name.^2, 3)."""
    if not (_is_call(e, "sum", 2) and isinstance(e.args[1], A.Num) and float(e.args[1].text) == 3):
        return False
    x = e.args[0]
    return isinstance(x, A.BinOp) and x.op == ".^" and isinstance(x.left, A.Id) and x.left.name == name \
        and isinstance(x.right, A.Num) and float(x.right.text) == 2


def _pair(e1, e2):
    """(A, B) for permute(A,[1 3 2]) and permute(B,[3 1 2]) in either order."""
    a, b = _permute_of(e1, [1, 3, 2]), _permute_of(e2, [3, 1, 2])
    if a is None or b is None:
        a, b = _permute_of(e2, [1, 3, 2]), _permute_of(e1, [3, 1, 2])
    return (a, b) if a is not None and b is not None else None


def sqdist_rewrite(body: list) -> None:
    """D = bsxfun(@minus, permute(A,[1 3 2]), permute(B,[3 1 2])); D = [sqrt(]sum(D.^2,3)[)]
    (also with the permutes assigned to variables first): the 3-D array of differences
    is never built; D = o2f_sqdist(A, B) gives the sums of squares ((a-b)^2 = (b-a)^2)."""
    def names(e):
        return {n.name for n in _walk(e) if isinstance(n, A.Id)}

    def visit(stmts):
        k = 0
        while k < len(stmts):
            st = stmts[k]
            if isinstance(st, A.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], A.Id) \
                    and _is_call(st.expr, "bsxfun", 3) and isinstance(st.expr.args[0], A.FuncHandle) \
                    and st.expr.args[0].name == "minus" and k + 1 < len(stmts):
                nm = st.targets[0].name
                e1, e2 = st.expr.args[1], st.expr.args[2]
                ab = _pair(e1, e2)
                pre = []
                if ab is None and isinstance(e1, A.Id) and isinstance(e2, A.Id):
                    defs = {}
                    for j in range(max(0, k - 2), k):
                        q = stmts[j]
                        if isinstance(q, A.Assign) and len(q.targets) == 1 and isinstance(q.targets[0], A.Id):
                            defs[q.targets[0].name] = j
                    if e1.name in defs and e2.name in defs:
                        ab = _pair(stmts[defs[e1.name]].expr, stmts[defs[e2.name]].expr)
                        pre = [defs[e1.name], defs[e2.name]]
                nx = stmts[k + 1]
                if ab is not None and isinstance(nx, A.Assign) and len(nx.targets) == 1 \
                        and isinstance(nx.targets[0], A.Id) and nx.targets[0].name == nm:
                    root = _is_call(nx.expr, "sqrt", 1)
                    inner = nx.expr.args[0] if root else nx.expr
                    if _sum_sq3(inner, nm):
                        st.expr = A.Index(base=A.Id("o2f_sqdist", st.line), args=list(ab), line=st.line)
                        if root:
                            nx.expr = A.Index(base=A.Id("sqrt", nx.line), args=[A.Id(nm, nx.line)],
                                              line=nx.line)
                            k += 2
                        else:
                            del stmts[k + 1]
                            k += 1
                        # permuted copies used nowhere else are dropped
                        for j in sorted(set(pre), reverse=True):
                            v = stmts[j].targets[0].name
                            if not any(v in names(x) for i2, x in enumerate(stmts) if i2 != j):
                                del stmts[j]
                                k -= 1
                        continue
            for v in vars(st).values():
                if isinstance(v, list) and v and all(isinstance(x, A.Node) for x in v):
                    visit(v)
                elif isinstance(v, list):
                    for x in v:
                        if isinstance(x, tuple) and len(x) == 2 and isinstance(x[1], list):
                            visit(x[1])
            k += 1
    visit(body)


def mat2cell_rows_rewrite(body: list) -> None:
    """X = mat2cell(M, r, c) (a top-level statement) when X is afterwards used only as
    X{i} (and numel(X) / length(X)) and not assigned again: the blocks are rows
    beg(i):fin(i) of a copy of M, so no cell array is built."""
    from .parser import parse
    for k, st in enumerate(body):
        if not (isinstance(st, A.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], A.Id)
                and _is_call(st.expr, "mat2cell", 3)):
            continue
        nm = st.targets[0].name
        rest = body[k + 1:]
        ok = True
        uses = []
        for n in _walk(rest):
            if isinstance(n, A.Assign):
                for t in n.targets:
                    r = t
                    while isinstance(r, (A.Index, A.Field, A.CellIndex)):
                        r = r.base
                    if isinstance(r, A.Id) and r.name == nm:
                        ok = False
            if isinstance(n, A.For) and n.var == nm:
                ok = False
        if not ok:
            continue
        allowed = set()
        for n in _walk(rest):
            if isinstance(n, A.CellIndex) and isinstance(n.base, A.Id) and n.base.name == nm \
                    and len(n.args) == 1:
                allowed.add(id(n.base))
                uses.append(n)
            elif (_is_call(n, "numel", 1) or _is_call(n, "length", 1)) and isinstance(n.args[0], A.Id) \
                    and n.args[0].name == nm:
                allowed.add(id(n.args[0]))
                uses.append(n)
        if any(isinstance(n, A.Id) and n.name == nm and id(n) not in allowed for n in _walk(rest)):
            continue
        mat, beg, fin = f"o2f_{nm}_mat", f"o2f_{nm}_beg", f"o2f_{nm}_fin"
        m_arg, r_arg = st.expr.args[0], st.expr.args[1]
        line = st.line
        new = [A.Assign([A.Id(mat, line)], m_arg, False, line=line),
               A.Assign([A.Id(fin, line)], A.Index(base=A.Id("cumsum", line), args=[r_arg], line=line),
                        False, line=line)]
        tail = parse(f"{beg} = [1, {fin}(1:end-1) + 1];\n").body
        for x in tail:
            x.line = line
        body[k:k + 1] = new + tail
        for n in uses:
            if isinstance(n, A.CellIndex):
                i = n.args[0]
                rng = A.Range(start=A.Index(base=A.Id(beg, line), args=[i], line=line), step=None,
                              stop=A.Index(base=A.Id(fin, line), args=[i], line=line), line=line)
                # turn the node into mat(beg(i):fin(i), :)
                n.__class__ = A.Index
                n.base = A.Id(mat, line)
                n.args = [rng, A.Colon(line=line)]
            else:
                n.args = [A.Id(fin, line)]
        return mat2cell_rows_rewrite(body)


def split_program(prog) -> None:
    ALIASES.clear()
    constant_if_rewrite(prog.body)
    for f in prog.functions.values():
        constant_if_rewrite(f.body)
    inline_struct_query_rewrite(prog.body)
    for f in prog.functions.values():
        inline_struct_query_rewrite(f.body)
    eye_display_rewrite(prog.body)
    eig_display_rewrite(prog.body)
    empty_column_growth_rewrite(prog.body)
    functions_name_rewrite(prog.body)
    sqdist_rewrite(prog.body)
    mat2cell_rows_rewrite(prog.body)
    literal_cell_rewrite(prog.body)
    for f in prog.functions.values():
        eye_display_rewrite(f.body)
        eig_display_rewrite(f.body)
        empty_column_growth_rewrite(f.body)
        functions_name_rewrite(f.body)
        sqdist_rewrite(f.body)
        mat2cell_rows_rewrite(f.body)
        literal_cell_rewrite(f.body)
    struct_array_ctor_rewrite(prog.body)
    for f in prog.functions.values():
        struct_array_ctor_rewrite(f.body)
    integer_class_rewrite(prog.body)
    for f in prog.functions.values():
        integer_class_rewrite(f.body, f.params)
    fminbnd_output_rewrite(prog.body)
    for f in prog.functions.values():
        fminbnd_output_rewrite(f.body)
    complex_eig_rewrite(prog.body)
    for f in prog.functions.values():
        complex_eig_rewrite(f.body)
    drop_unused_triangulations(prog.body)
    for f in prog.functions.values():
        drop_unused_triangulations(f.body)
    pure = pure_functions(prog)
    drop_plot_only_values(prog.body, pure, {n for st in _walk(prog.body) if isinstance(st, A.Global)
                                            for n in st.names})
    for f in prog.functions.values():
        glob = {n for st in _walk(f.body) if isinstance(st, A.Global) for n in st.names}
        drop_plot_only_values(f.body, pure, set(f.outputs) | glob)
    spline_pp_rewrite(prog.body)
    for f in prog.functions.values():
        spline_pp_rewrite(f.body)
    split_handle_vars(prog.body)
    drop_loop_var_inits(prog.body)
    split_reorientations(prog.body)
    split_loop_reorientations(prog.body)
    for f in list(prog.functions.values()):
        split_handle_vars(f.body, protected=set(f.params) | set(f.outputs))
        drop_loop_var_inits(f.body, protected=set(f.params) | set(f.outputs))
        glob = {n for st in _walk(f.body) if isinstance(st, A.Global) for n in st.names}
        # a global that this function overwrites before reading it can have its
        # earlier (local) shapes kept apart like any variable
        free_globals = {g for g in glob if _first_use_is_whole_assign(f.body, g)}
        row_to_col_rewrite(f.body)
        split_reorientations(f.body, f.params, f.outputs,
                             protected=(glob - free_globals) | {"varargin"})
        split_branch_reorientations(f.body, set(f.outputs) | glob | {"varargin"})
        split_loop_reorientations(f.body, set(f.params) | set(f.outputs) | glob | {"varargin"})
        split_block_temporaries(f.body, set(f.params) | set(f.outputs) | glob | {"varargin"})
        split_switch_recodes(f.body, f.params, set(f.outputs) | glob | {"varargin", "nargin"})
        product_accumulators_real(f.body)
    product_accumulators_real(prog.body)
    split_block_temporaries(prog.body, {n for st in _walk(prog.body) if isinstance(st, A.Global)
                                        for n in st.names})
    empty_then_struct_rewrite(prog.body)
    for f in prog.functions.values():
        empty_then_struct_rewrite(f.body)
    # handle variables whose function is chosen at run time (after the splitting,
    # which would otherwise split the selector variables)
    dispatch_handle_vars(prog, prog.body)
    for f in list(prog.functions.values()):
        dispatch_handle_vars(prog, f.body, f.params, set(f.outputs))
    imag_sqrt_rewrite(prog.body)
    for f in prog.functions.values():
        imag_sqrt_rewrite(f.body)
    imag_sqrt_program(prog)
    prog.aliases = dict(ALIASES)


# x = f(x) with these f changes the class of x
CONVERSIONS = {"o2f_row2col", "cell2mat", "num2cell", "cellstr", "char", "double", "num2str", "str2double", "str2num", "int2str", "logical", "sprintf", "mat2str", "eval",
               "int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64"}


# x = f(x, ...) with these f may change the number of dimensions of x
SHAPE_REDUCERS = {"sum", "prod", "any", "all", "max", "min"}


# functions whose results are numbers whatever their arguments held
NUMERIC_OF = {"mod", "rem", "real"}


def _reorient_target(st, params=()):
    """Name x if ``st`` is x = x', x = x.', x = x(:) or x = x(:)', or reassigns a
    parameter x without using its value (x may then hold another kind of value)."""
    if not (isinstance(st, A.Assign) and st.op == "=" and len(st.targets) == 1
            and isinstance(st.targets[0], A.Id)):
        return None
    name = st.targets[0].name
    e = st.expr
    if name in params and not any(isinstance(n, A.Id) and n.name == name for n in _walk(e)):
        return name
    if isinstance(e, A.Str):
        # x = 'text' replaces whatever x held (often a number before)
        return name
    if isinstance(e, A.Index) and isinstance(e.base, A.Id) and e.base.name == "complex":
        # x = complex(..., x...) makes x complex from here on
        return name
    if isinstance(e, A.Index) and isinstance(e.base, A.Id) and e.base.name in NUMERIC_OF \
            and any(isinstance(n, A.Id) and n.name == name for n in _walk(e.args)):
        # x = mod(real(x - 32), p) and the like give numbers (x may have been text)
        return name
    if isinstance(e, A.Index) and isinstance(e.base, A.Id) \
            and e.base.name in ("sprintf", "num2str", "mat2str", "int2str", "eval") \
            and any(isinstance(n, A.Id) and n.name == name for n in _walk(e.args)):
        # x = sprintf('%d/%d', x, y) and the like: text from here on (eval: a number)
        return name
    if isinstance(e, A.Index) and isinstance(e.base, A.Id) and e.base.name in CONVERSIONS \
            and len(e.args) == 1:
        # x = char(x + 32) and the like: x holds another kind of value from here on
        return name if any(isinstance(n, A.Id) and n.name == name
                           for n in _walk(e.args[0])) else None
    if isinstance(e, A.BinOp) and e.op in ("*", ".*"):
        # x = x * ones(size(y)) and the like: a scalar x becomes an array
        for a, b in ((e.left, e.right), (e.right, e.left)):
            if isinstance(a, A.Id) and a.name == name and isinstance(b, A.Index) \
                    and isinstance(b.base, A.Id) and b.base.name in ("ones", "zeros", "repmat") \
                    and not any(isinstance(n, A.Id) and n.name == name for n in _walk(b)):
                return name
    if isinstance(e, A.Index) and isinstance(e.base, A.Id) and e.base.name in SHAPE_REDUCERS \
            and e.args and isinstance(e.args[0], A.Id) and e.args[0].name == name \
            and not any(isinstance(n, A.Id) and n.name == name for n in _walk(e.args[1:])):
        # x = sum(x, 2) and the like: a matrix x becomes a vector
        return name
    if isinstance(e, A.Index) and isinstance(e.base, A.Id) \
            and e.base.name in ("reshape", "squeeze") and e.args:
        # x = reshape(x, ...) may change the number of dimensions
        e2 = e.args[0]
        if isinstance(e2, A.Id) and e2.name == name and not any(
                isinstance(n, A.Id) and n.name == name for n in _walk(e.args[1:])):
            return name
        return None
    if isinstance(e, A.Index) and isinstance(e.base, A.Id) and e.base.name == name \
            and len(e.args) == 2 and sum(isinstance(a, A.Colon) for a in e.args) == 1 \
            and not any(isinstance(n, A.Id) and n.name == name for n in _walk(e.args)):
        # x = x(:, k) or x = x(k, :) with k a scalar literal or variable: a matrix x
        # becomes a vector
        k = e.args[0] if isinstance(e.args[1], A.Colon) else e.args[1]
        if isinstance(k, A.Num) or isinstance(k, A.Id):
            return name
    if isinstance(e, A.Postfix):
        e = e.operand
    if isinstance(e, A.Index) and len(e.args) == 1 and isinstance(e.args[0], A.Colon):
        e = e.base
    if isinstance(e, A.Id) and e.name == name and e is not st.expr:
        return name
    return None


def _fresh_name(name: str, used: set) -> str:
    """name_0, name_1, ... (the first unused; within Fortran's 63 characters)."""
    base = ALIASES.get(name, name)[:50]
    k = 0
    while f"{base}_{k}" in used:
        k += 1
    return f"{base}_{k}"


def _walk_scoped(node, name):
    """_walk, without entering anonymous functions that have a parameter ``name``
    (inside them the name is that parameter)."""
    if isinstance(node, (list, tuple)):
        for x in node:
            yield from _walk_scoped(x, name)
        return
    if not isinstance(node, A.Node):
        return
    if isinstance(node, A.AnonFunc) and name in node.params:
        return
    yield node
    for v in vars(node).values():
        if isinstance(v, (A.Node, list, tuple)):
            yield from _walk_scoped(v, name)


def _rename(node, old, new):
    # the target of a copy inserted before a return writes the function's result:
    # it keeps the result's name
    keep = {id(t) for n in _walk_scoped(node, old)
            if isinstance(n, A.Assign) and getattr(n, "weak", False) for t in n.targets}
    for n in _walk_scoped(node, old):
        if isinstance(n, A.Id) and n.name == old and id(n) not in keep:
            n.name = new
        elif isinstance(n, A.For) and n.var == old:
            n.var = new


def _assigns_name(node, name: str) -> bool:
    for n in _walk(node):
        if isinstance(n, A.Assign) and not getattr(n, "weak", False):
            for t in n.targets:
                r = t
                while isinstance(r, (A.Index, A.Field, A.CellIndex)):
                    r = r.base
                if isinstance(r, A.Id) and r.name == name:
                    return True
        elif isinstance(n, A.For) and n.var == name:
            return True
    return False


def _insert_before_returns(stmts: list, make, name=None, state=None) -> None:
    """make() before each return; with name, only before the returns that come after
    an assignment of name (in a loop that assigns it, any return in the loop)."""
    if state is None:
        state = {"seen": name is None}
    i = 0
    while i < len(stmts):
        st = stmts[i]
        if isinstance(st, A.Return):
            if state["seen"]:
                stmts.insert(i, make())
                i += 2
            else:
                i += 1
            continue
        if name is not None and not state["seen"] and isinstance(st, (A.For, A.While)) \
                and _assigns_name(st, name):
            state["seen"] = True        # a later iteration returns after the assignment
        if isinstance(st, A.If):
            # each branch starts from the state before the if
            before = state["seen"]
            after = before
            for v in vars(st).values():
                if isinstance(v, list):
                    for x in v:
                        if isinstance(x, tuple) and len(x) == 2 and isinstance(x[1], list):
                            sub = {"seen": before}
                            _insert_before_returns(x[1], make, name, sub)
                            after = after or sub["seen"]
                    if v and all(isinstance(x, A.Node) for x in v):
                        sub = {"seen": before}
                        _insert_before_returns(v, make, name, sub)
                        after = after or sub["seen"]
            state["seen"] = after
            i += 1
            continue
        for v in vars(st).values():
            if isinstance(v, list):
                if v and all(isinstance(x, A.Node) for x in v):
                    _insert_before_returns(v, make, name, state)
                else:
                    for x in v:
                        if isinstance(x, tuple) and len(x) == 2 and isinstance(x[1], list):
                            _insert_before_returns(x[1], make, name, state)
        if name is not None and not state["seen"] and _assigns_name(st, name):
            state["seen"] = True
        i += 1


def _size_of(e, x: str) -> bool:
    """e is size(x) or size(x, ...)."""
    return isinstance(e, A.Index) and isinstance(e.base, A.Id) and e.base.name == "size" \
        and e.args and isinstance(e.args[0], A.Id) and e.args[0].name == x


def row_to_col_rewrite(body: list) -> None:
    """[m, n] = size(x); if (m == 1) x = x'; [m, n] = size(x); end -- the idiom that
    makes a vector a column -- becomes x = o2f_row2col(x) (and the size statements),
    so that the column x can have its own variable."""
    for k, st in enumerate(list(body)):
        if not (isinstance(st, A.If) and len(st.clauses) == 1 and not st.else_body):
            continue
        cond, b = st.clauses[0]
        if not (b and isinstance(b[0], A.Assign) and len(b[0].targets) == 1
                and isinstance(b[0].targets[0], A.Id) and isinstance(b[0].expr, A.Postfix)
                and b[0].expr.op in ("'", ".'") and isinstance(b[0].expr.operand, A.Id)
                and b[0].expr.operand.name == b[0].targets[0].name):
            continue
        x = b[0].targets[0].name
        if not all(isinstance(s2, A.Assign) and _size_of(s2.expr, x) for s2 in b[1:]):
            continue
        if not (isinstance(cond, A.BinOp) and cond.op == "=="):
            continue
        sides = [cond.left, cond.right]
        one = [isinstance(sd, A.Num) and sd.text == "1" for sd in sides]
        if not any(one):
            continue
        other = sides[1] if one[0] else sides[0]
        ok = False
        if isinstance(other, A.Index) and _size_of(other, x) and len(other.args) == 2 \
                and isinstance(other.args[1], A.Num) and other.args[1].text == "1":
            ok = True               # size(x, 1) == 1
        elif isinstance(other, A.Id):
            # m == 1, with m the first output of the last size(x) before the if
            for prev in reversed(body[:body.index(st)]):
                if isinstance(prev, A.Assign) and any(
                        isinstance(t, A.Id) and t.name == other.name for t in prev.targets):
                    ok = _size_of(prev.expr, x) and isinstance(prev.targets[0], A.Id) \
                        and prev.targets[0].name == other.name \
                        and (len(prev.expr.args) == 1 and len(prev.targets) >= 2
                             or len(prev.expr.args) == 2 and isinstance(prev.expr.args[1], A.Num)
                             and prev.expr.args[1].text == "1")
                    break
                if any(isinstance(n, A.Id) and n.name in (other.name, x) for n in _walk(prev)):
                    break
        if not ok:
            continue
        line = b[0].line
        conv = A.Assign(targets=[A.Id(x, line)],
                        expr=A.Index(A.Id("o2f_row2col", line), [A.Id(x, line)], line),
                        printed=False, line=line)
        i = body.index(st)
        body[i:i + 1] = [conv] + b[1:]


def split_reorientations(body: list, params=None, outputs=(), protected=()) -> None:
    """``x = x'`` gives x the other orientation from that statement on: give
    the earlier x its own name so that each variable has one orientation."""
    used = {n.name for n in _walk(body) if isinstance(n, A.Id)} | set(params or [])
    glob = {n for st in _walk(body) if isinstance(st, A.Global) for n in st.names}
    todo = []
    for st in list(body):
        name = _reorient_target(st, params or ())
        if name is not None:
            todo.append((name, st))
        elif isinstance(st, A.Assign) and st.op == "=" and len(st.targets) == 1 \
                and isinstance(st.targets[0], A.Id) and st.targets[0].name not in (params or ()) \
                and st.targets[0].name not in glob and not any(
                    isinstance(n, A.Id) and n.name == st.targets[0].name for n in _walk(st.expr)):
            # x = expr replaces x whole: the x assigned earlier gets its own name, so
            # that each can have its own shape
            nm = st.targets[0].name
            k = body.index(st)
            if any(isinstance(s2, A.Assign) and any(
                    isinstance(t, A.Id) and t.name == nm
                    or isinstance(t, A.Index) and isinstance(t.base, A.Id) and t.base.name == nm
                    for t in s2.targets)
                    or isinstance(s2, A.For) and s2.var == nm
                    for s2 in _walk(body[:k])):
                todo.append((nm, st))
        elif isinstance(st, A.For) and st.var not in (params or ()) and st.var not in glob \
                and not any(isinstance(n, A.Id) and n.name == st.var for n in _walk(st.expr)):
            # for x = ...: the loop replaces x; an x assigned whole earlier (i = find(..))
            # gets its own name
            k = body.index(st)
            if any(isinstance(s2, A.Assign) and len(s2.targets) == 1
                   and isinstance(s2.targets[0], A.Id) and s2.targets[0].name == st.var
                   for s2 in body[:k]) and not any(
                    isinstance(s2, A.For) and s2.var == st.var for s2 in _walk(body[:k])):
                todo.append((st.var, st))
        elif isinstance(st, A.Assign) and len(st.targets) > 1:
            # [x, ...] = f(...) replaces x whole: the earlier x may have another shape
            k = body.index(st)
            earlier = {t.name for s2 in _walk(body[:k]) if isinstance(s2, A.Assign)
                       for t in s2.targets if isinstance(t, A.Id)}
            for t in st.targets:
                if isinstance(t, A.Id) and t.name in earlier and t.name not in (params or ()) \
                        and t.name not in glob:
                    todo.append((t.name, st))
    for name, st in todo:
        if name is not None and params and name in params and name not in (outputs or ()) \
                and not any(isinstance(n, A.Id) and n.name == name for n in _walk(body[:body.index(st)])) \
                and not any(isinstance(n, A.Id) and n.name == name for n in _walk(st.expr)):
            continue          # a parameter replaced before any use: nothing to keep apart
        if name is None or name in protected:
            continue
        k = body.index(st)
        new = _fresh_name(name, used)
        used.add(new)
        ALIASES[new] = name
        earlier = body[:k]
        _rename(earlier, name, new)
        _rename(st.expr, name, new)
        if params is not None and name in params:
            params[params.index(name)] = new
        renamed = any(isinstance(n, A.Assign) and any(
            isinstance(t, A.Id) and t.name == new or isinstance(t, A.Index)
            and isinstance(t.base, A.Id) and t.base.name == new for t in n.targets)
            or isinstance(n, A.For) and n.var == new for n in _walk(earlier))
        if name in outputs and renamed:
            line = st.line
            def copy():
                a = A.Assign([A.Id(name, line)], A.Id(new, line), printed=False, line=line)
                a.weak = True
                return a
            _insert_before_returns(earlier, copy, new)
            body[:k] = earlier


def _nested_blocks(body: list):
    """The statement lists nested in body (loop and branch bodies), not body itself."""
    for n in _walk(body):
        if not isinstance(n, A.Node) or isinstance(n, A.Function):
            continue
        for v in vars(n).values():
            if not isinstance(v, list) or not v:
                continue
            if all(isinstance(x, A.Node) for x in v) and any(
                    isinstance(x, (A.Assign, A.ExprStmt, A.If, A.For, A.While)) for x in v):
                yield v
            else:
                for x in v:
                    if isinstance(x, tuple) and len(x) == 2 and isinstance(x[1], list):
                        yield x[1]


def _whole_assign_of(st, name: str) -> bool:
    return isinstance(st, A.Assign) and st.op == "=" and len(st.targets) == 1 \
        and isinstance(st.targets[0], A.Id) and st.targets[0].name == name


def product_accumulators_real(body: list) -> None:
    """x = 1; for ... x = x * e; end: in Octave x is a double, and a product of
    whole numbers soon passes 2^31.  When every whole assignment to x is an integer
    literal or such a product (in a loop), the literals are written as reals, so
    that x is a real variable rather than a 32-bit integer that overflows."""
    loops = [n for n in _walk(body) if isinstance(n, (A.For, A.While))]
    in_loop = {id(x) for lp in loops for x in _walk(lp.body)}
    # names that are variables here (so that v(...) is indexing, not a call)
    variables = {t.name for n in _walk(body) if isinstance(n, A.Assign)
                 for t in n.targets if isinstance(t, A.Id)} | {
        r.base.name for n in _walk(body) if isinstance(n, A.Assign)
        for r in n.targets if isinstance(r, A.Index) and isinstance(r.base, A.Id)} | {
        n.var for n in _walk(body) if isinstance(n, A.For)}

    def is_product_of(e, name):
        return isinstance(e, A.BinOp) and e.op in ("*", ".*") and any(
            isinstance(o, A.Id) and o.name == name for o in (e.left, e.right))
    cands = set()
    for n in _walk(body):
        if isinstance(n, A.Assign) and id(n) in in_loop and len(n.targets) == 1 \
                and isinstance(n.targets[0], A.Id):
            nm = n.targets[0].name
            if n.op == "*=" or n.op == "=" and is_product_of(n.expr, nm):
                cands.add(nm)
    for nm in cands:
        inits, ok = [], True
        for n in _walk(body):
            if isinstance(n, A.For) and n.var == nm:
                ok = False
            elif isinstance(n, A.Assign):
                for t in n.targets:
                    if isinstance(t, A.Id) and t.name == nm:
                        if len(n.targets) != 1:
                            ok = False
                        elif n.op == "*=" or n.op == "=" and is_product_of(n.expr, nm):
                            pass
                        elif n.op == "=" and isinstance(n.expr, A.Num) and n.expr.is_int:
                            inits.append(n.expr)
                        else:
                            ok = False
                    elif not isinstance(t, A.Id) and any(
                            isinstance(x, A.Id) and x.name == nm for x in _walk(t)):
                        pass
            elif isinstance(n, A.Index) and isinstance(n.base, A.Id) \
                    and n.base.name in variables and any(
                    isinstance(x, A.Id) and x.name == nm for a in n.args for x in _walk(a)):
                ok = False      # used in a subscript: left alone
        if ok and inits:
            for num in inits:
                num.text = num.text + ".0"


def empty_then_struct_rewrite(body: list) -> None:
    """x = []; x.f = ...: when the next statement in the same block that mentions x
    assigns one of its fields (without reading x), x = [] only names an empty value
    that becomes a struct: dropped (a struct cannot hold [])."""
    def blocks(stmts):
        yield stmts
        for st in stmts:
            for v in vars(st).values():
                if isinstance(v, list) and v and all(isinstance(x, A.Node) for x in v):
                    yield from blocks(v)
                elif isinstance(v, list):
                    for x in v:
                        if isinstance(x, tuple) and len(x) == 2 and isinstance(x[1], list):
                            yield from blocks(x[1])
    for lb in list(blocks(body)):
        k = 0
        while k < len(lb):
            st = lb[k]
            if isinstance(st, A.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], A.Id) \
                    and st.op == "=" and isinstance(st.expr, A.Matrix) and not st.expr.rows \
                    and not st.printed:
                name = st.targets[0].name
                nxt = next((s2 for s2 in lb[k + 1:]
                            if any(isinstance(n, A.Id) and n.name == name for n in _walk(s2))), None)
                if isinstance(nxt, A.Assign) and len(nxt.targets) == 1 \
                        and isinstance(nxt.targets[0], A.Field) \
                        and isinstance(nxt.targets[0].base, A.Id) and nxt.targets[0].base.name == name \
                        and not any(isinstance(n, A.Id) and n.name == name for n in _walk(nxt.expr)):
                    del lb[k]
                    continue
            k += 1


def split_switch_recodes(body: list, params: list, protected=()) -> None:
    """switch x, case 'a', x = 0; case 'b', x = 1; ... end: each case replaces x (a
    string option made a number), and so does an otherwise (or it stops with an
    error): the x before the switch gets its own name. (Without an otherwise an
    unmatched x keeps its string, so the switch is left alone.)"""
    used = {n.name for n in _walk(body) if isinstance(n, A.Id)} | set(params)
    for k, st in enumerate(body):
        if not isinstance(st, A.Switch):
            continue
        head = st.expr
        if isinstance(head, A.Index) and isinstance(head.base, A.Id) \
                and head.base.name in ("lower", "upper", "tolower", "toupper") and len(head.args) == 1:
            head = head.args[0]
        if not isinstance(head, A.Id):
            continue
        name = head.name
        if name in protected:
            continue
        branches = [b for _, b in st.cases] + ([st.otherwise] if st.otherwise else [])

        def stops(b):
            return bool(b) and isinstance(b[-1], A.ExprStmt) and isinstance(b[-1].expr, A.Index) \
                and isinstance(b[-1].expr.base, A.Id) and b[-1].expr.base.name == "error" \
                and not any(isinstance(n, (A.Assign, A.Return, A.Break, A.Continue))
                            for n in _walk(b))

        def recodes(b):
            if stops(b):
                return True      # it may read the old x, for its message
            for s2 in b:
                if _whole_assign_of(s2, name):
                    return not any(isinstance(n, A.Id) and n.name == name for n in _walk(s2.expr))
                if any(isinstance(n, A.Id) and n.name == name for n in _walk(s2)):
                    return False
                if isinstance(s2, (A.Return, A.Break, A.Continue)):
                    return False
            return False
        if not st.cases or not all(recodes(b) for b in branches):
            continue
        if not any(_whole_assign_of(s2, name) for b in branches for s2 in b):
            continue
        if not st.otherwise:
            # every case makes x a number, and later code reads only that: a value no
            # case matches (which would keep its text) stops the translated program
            if not all(isinstance(s2.expr, A.Num) for b in branches for s2 in b
                       if _whole_assign_of(s2, name)):
                continue
            line = getattr(st, "line", 0)
            st.otherwise = [A.ExprStmt(expr=A.Index(base=A.Id(name="error", line=line), args=[
                A.Str(value=f"switch: a value of '{name}' that no case handles (not translated)",
                      line=line)], line=line), printed=False, line=line)]
        new = _fresh_name(name, used)
        used.add(new)
        ALIASES[new] = name
        _rename(body[:k], name, new)
        _rename(st.expr, name, new)
        for b in branches:
            if stops(b):
                _rename(b, name, new)
        if name in params:
            params[params.index(name)] = new


def split_block_temporaries(body: list, protected=()) -> None:
    """In a loop or branch body, x = e1; ...; x = e2 (both replacing x whole, e1 not
    reading x, no break, continue or return between): the x of the first stretch
    cannot be seen after it, so it gets its own name (a temporary reused for values
    of different classes or shapes, as in swaps of matrix rows and of indices)."""
    used = {n.name for n in _walk(body) if isinstance(n, A.Id)}
    for lb in list(_nested_blocks(body)):
        k = 0
        while k < len(lb):
            st = lb[k]
            if not (isinstance(st, A.Assign) and st.op == "=" and len(st.targets) == 1
                    and isinstance(st.targets[0], A.Id)):
                k += 1
                continue
            name = st.targets[0].name
            if name in protected or any(isinstance(n, A.Id) and n.name == name
                                        for n in _walk(st.expr)):
                k += 1
                continue
            j = next((i for i in range(k + 1, len(lb)) if _whole_assign_of(lb[i], name)), None)
            if j is None:
                k += 1
                continue
            seg = lb[k:j]
            if any(isinstance(n, (A.Break, A.Continue, A.Return, A.Global)) for n in _walk(seg)) \
                    or any(isinstance(n, A.Index) and isinstance(n.base, A.Id)
                           and n.base.name in ("eval", "evalin", "assignin", "exist", "clear", "save")
                           for n in _walk(seg)):
                k += 1
                continue
            new = _fresh_name(name, used)
            used.add(new)
            ALIASES[new] = name
            _rename(seg, name, new)
            _rename(lb[j].expr, name, new)
            k = j


def split_loop_reorientations(body: list, protected=()) -> None:
    """``x = x'`` inside a loop body whose x is assigned whole at its first mention
    there (so no value carries over between iterations): the earlier x of the body
    gets its own name, as split_reorientations does for straight-line code."""
    used = {n.name for n in _walk(body) if isinstance(n, A.Id)}
    loops = [n for n in _walk(body) if isinstance(n, (A.For, A.While))]
    for loop in loops:
        lb = loop.body
        for st in list(lb):
            name = _reorient_target(st)
            if name is None or name in protected or (isinstance(loop, A.For) and loop.var == name):
                continue
            k = lb.index(st)
            if k == 0 or not _first_use_is_whole_assign(lb, name):
                continue
            if any(isinstance(n, (A.Break, A.Continue, A.Return)) for n in _walk(lb[:k])):
                continue
            new = _fresh_name(name, used)
            used.add(new)
            ALIASES[new] = name
            _rename(lb[:k], name, new)
            _rename(st.expr, name, new)


def _first_use_is_whole_assign(body: list, name: str, indexed: bool = False) -> bool:
    """The first statement mentioning ``name`` assigns it whole without reading it
    (with ``indexed``, also name(i, ...) = value, which creates a variable that does
    not exist yet)."""
    for st in body:
        if isinstance(st, A.Global):
            continue
        mentions = any(isinstance(n, A.Id) and n.name == name for n in _walk(st)) \
            or isinstance(st, A.For) and st.var == name
        if not mentions:
            continue
        if indexed and isinstance(st, A.Assign) and len(st.targets) == 1 \
                and isinstance(st.targets[0], A.Index) \
                and isinstance(st.targets[0].base, A.Id) and st.targets[0].base.name == name:
            return not any(isinstance(n, A.Id) and n.name == name
                           for n in _walk([st.expr] + list(st.targets[0].args)))
        return isinstance(st, A.Assign) and len(st.targets) == 1 \
            and isinstance(st.targets[0], A.Id) and st.targets[0].name == name \
            and not any(isinstance(n, A.Id) and n.name == name for n in _walk(st.expr))
    return False


def split_branch_reorientations(body: list, protected=()) -> None:
    """In a branch of a top-level if, x = x(:) (or x') gives x another shape until the
    end of the branch: when x is not used after the if, the reshaped x gets its own
    name there."""
    used = {n.name for n in _walk(body) if isinstance(n, A.Id)}
    for k, st in enumerate(body):
        if not isinstance(st, A.If):
            continue
        later = {n.name for n in _walk(body[k + 1:]) if isinstance(n, A.Id)}
        branches = [b for _, b in st.clauses] + ([st.else_body] if st.else_body else [])
        for b in branches:
            for i, s2 in enumerate(b):
                name = _reorient_target(s2)
                if name is None or name in later or name in protected:
                    continue
                new = _fresh_name(name, used)
                used.add(new)
                ALIASES[new] = name
                s2.targets[0].name = new
                _rename(b[i + 1:], name, new)
                break
    # a variable local to each branch (assigned whole at its first mention there, not
    # used before or after the if): its own name in each branch, so that each can
    # have its own type
    _split_branch_locals(body, set(protected), used)


def _split_branch_locals(body: list, protected: set, used: set, in_loop=False) -> None:
    for k, st in enumerate(body):
        if isinstance(st, (A.For, A.While)):
            # inside a loop: names used anywhere outside it (or as its variable) stay
            outside = {n.name for n in _walk(body[:k] + body[k + 1:]) if isinstance(n, A.Id)}
            if isinstance(st, A.For):
                outside |= {st.var} | {n.name for n in _walk(st.expr) if isinstance(n, A.Id)}
            else:
                outside |= {n.name for n in _walk(st.cond) if isinstance(n, A.Id)}
            _split_branch_locals(st.body, protected | outside, used, True)
            continue
        if isinstance(st, A.If):
            conds = {n.name for c, _ in st.clauses for n in _walk(c) if isinstance(n, A.Id)}
            branches = [b for _, b in st.clauses] + ([st.else_body] if st.else_body else [])
        elif isinstance(st, A.Switch):
            conds = {n.name for n in _walk([st.expr] + [v for v, _ in st.cases])
                     if isinstance(n, A.Id)}
            branches = [b for _, b in st.cases] + ([st.otherwise] if st.otherwise else [])
        else:
            continue
        before = {n.name for n in _walk(body[:k]) if isinstance(n, A.Id)}
        later = {n.name for n in _walk(body[k + 1:]) if isinstance(n, A.Id)}
        names = {}
        for bi, b in enumerate(branches):
            for n in _walk(b):
                if isinstance(n, A.Id):
                    names.setdefault(n.name, set()).add(bi)
        for name, where in names.items():
            if len(where) < 2 or name in before or name in later or name in conds \
                    or name in protected:
                continue
            if not all(_first_use_is_whole_assign(branches[bi], name, not in_loop)
                       for bi in where):
                continue
            for bi in sorted(where)[1:]:
                new = _fresh_name(name, used)
                used.add(new)
                ALIASES[new] = name
                _rename(branches[bi], name, new)


def _dead_nargin_clause(cond, nargs: int) -> bool:
    """cond is nargin < m (or m > nargin) with m <= nargs: false for this call."""
    if not isinstance(cond, A.BinOp):
        return False
    l, r, op = cond.left, cond.right, cond.op
    if op == ">":
        l, r, op = r, l, "<"
    if op == "<" and isinstance(l, A.Id) and l.name == "nargin" and isinstance(r, A.Num) \
            and r.is_int:
        return int(float(r.text)) <= nargs
    if op == "<=" and isinstance(l, A.Id) and l.name == "nargin" and isinstance(r, A.Num) \
            and r.is_int:
        return int(float(r.text)) < nargs
    return False


def propagate_string_params(prog) -> bool:
    """A function called from one place only, with a string literal for a parameter
    that it assigns only in branches dead for that call (if nargin < m): use the
    literal for the parameter (so that str2func(['@(x,y)', p]) becomes literal)."""
    nodes = [prog.body] + [f.body for f in prog.functions.values()]
    calls = {}
    handles = set()
    bases = {id(n.base) for n in _walk(nodes) if isinstance(n, A.Index)}
    for n in _walk(nodes):
        if id(n) in bases:
            continue
        if isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.base.name in prog.functions:
            calls.setdefault(n.base.name, []).append(n)
        elif isinstance(n, A.FuncHandle):
            handles.add(n.name)
        elif isinstance(n, A.Id) and n.name in prog.functions:
            calls.setdefault(n.name, []).append(None)       # a call without parentheses
    changed = False
    for fname, cl in calls.items():
        f = prog.functions[fname]
        if len(cl) != 1 or cl[0] is None or fname in handles or "varargin" in f.params:
            continue
        call = cl[0]
        if any(call is n for n in _walk(f.body)):
            continue          # recursive
        nargs = len(call.args)
        for k, a in enumerate(call.args):
            if k >= len(f.params) or not isinstance(a, A.Str):
                continue
            pname = f.params[k]
            # every assignment to the parameter must lie in a dead nargin branch
            live_assign = False

            def scan(stmts, dead):
                nonlocal live_assign
                for st in stmts:
                    if isinstance(st, A.If):
                        for cond, body in st.clauses:
                            scan(body, dead or _dead_nargin_clause(cond, nargs))
                        if st.else_body:
                            scan(st.else_body, dead)
                        continue
                    if isinstance(st, A.Assign) and any(
                            isinstance(t, A.Id) and t.name == pname
                            or isinstance(t, A.Index) and isinstance(t.base, A.Id)
                            and t.base.name == pname for t in st.targets) and not dead:
                        live_assign = True
                    for v in vars(st).values():
                        if isinstance(v, list) and v and all(isinstance(x, A.Node) for x in v):
                            scan(v, dead)
            scan(f.body, False)
            if live_assign:
                continue
            if any(isinstance(n, (A.Index, A.CellIndex)) and isinstance(n.base, A.Id)
                   and n.base.name == pname for n in _walk(f.body)):
                continue          # indexed: keep it a variable
            lit = a.value
            f.body = _transform_reads(f.body, pname, lit)
            changed = True
    return changed


def _names_function(f, pname, functions) -> bool:
    """Parameter pname of f is used as the name of a function: feval(pname, ...),
    str2func(pname), or passed on to a function of the program."""
    for n in _walk(f.body):
        if isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.args:
            if n.base.name in ("feval", "str2func") and isinstance(n.args[0], A.Id) \
                    and n.args[0].name == pname:
                return True
            if n.base.name in functions and any(isinstance(a, A.Id) and a.name == pname
                                                for a in n.args):
                return True
    return False


def clone_string_params(prog) -> bool:
    """f(..., 'name', ...) from several places with different literals for a
    parameter that f uses as a function name (feval(fname, x)) and never assigns:
    a copy of f for each literal, with the literal in place of the parameter (a
    recursive call passing the parameter on goes to the same copy)."""
    import copy
    from . import parser as P
    changed_any = False
    for _round in range(20):
        changed = False
        owners = [(None, prog.body)] + [(fn, f.body) for fn, f in prog.functions.items()]
        bases = {id(n.base) for _, b in owners for n in _walk(b) if isinstance(n, A.Index)}
        calls, handles, bare = {}, set(), set()
        for owner, body in owners:
            for n in _walk(body):
                if id(n) in bases:
                    continue
                if isinstance(n, A.Index) and isinstance(n.base, A.Id) \
                        and n.base.name in prog.functions:
                    calls.setdefault(n.base.name, []).append((owner, n))
                elif isinstance(n, A.FuncHandle):
                    handles.add(n.name)
                elif isinstance(n, A.Id) and n.name in prog.functions:
                    bare.add(n.name)
        for fname, cl in list(calls.items()):
            if fname in handles or fname in bare:
                continue
            f = prog.functions[fname]
            if "varargin" in f.params:
                continue
            for k, pname in enumerate(f.params):
                if not _names_function(f, pname, prog.functions):
                    continue
                if any(_assigns_name(st, pname) for st in f.body):
                    continue
                if any(isinstance(n, (A.Index, A.CellIndex)) and isinstance(n.base, A.Id)
                       and n.base.name == pname for n in _walk(f.body)):
                    continue
                def key(a):
                    if isinstance(a, A.Str):
                        return ("s", a.value)
                    if isinstance(a, A.FuncHandle):
                        return ("h", a.name)
                    return None
                lits, ok = set(), True
                for owner, call in cl:
                    a = call.args[k] if k < len(call.args) else None
                    if key(a) is not None:
                        lits.add(key(a))
                    elif not (owner == fname and isinstance(a, A.Id) and a.name == pname):
                        ok = False
                        break
                if not ok or not lits or all(kind == "h" for kind, _ in lits):
                    continue
                for kind, lit in sorted(lits):
                    stem = re.sub(r"\W", "_", lit)[:20] or "s"
                    cname = f"{fname}_{stem}"
                    if len(cname) > 40:
                        # within Fortran's 63 characters, leaving room for suffixes
                        k_ = 1
                        while f"{fname[:30]}_{k_}" in prog.functions:
                            k_ += 1
                        cname = f"{fname[:30]}_{k_}"
                    while cname in prog.functions:
                        cname += "_"
                    clone = copy.deepcopy(f)
                    clone.name = cname
                    for n in _walk(clone.body):
                        if isinstance(n, A.AnonFunc):
                            P._ANON_IDS += 1
                            n.uid = P._ANON_IDS
                        if isinstance(n, A.Index) and isinstance(n.base, A.Id) \
                                and n.base.name == fname and k < len(n.args) \
                                and isinstance(n.args[k], A.Id) and n.args[k].name == pname:
                            n.base = A.Id(cname, n.base.line)
                    if kind == "s":
                        clone.body = _transform_reads(clone.body, pname, lit)
                    else:
                        clone.body = _transform_reads(clone.body, pname, lit, handle=True)
                    prog.functions[cname] = clone
                    for owner, call in cl:
                        a = call.args[k]
                        if owner != fname and key(a) == (kind, lit):
                            call.base = A.Id(cname, call.base.line)
                changed = True
                break
            if changed:
                break
        if not changed:
            break
        changed_any = True
    return changed_any


def _transform_reads(stmts, pname, lit, handle=False):
    """Replace reads of variable pname (not assignment targets) by the literal (by
    the function handle @lit if handle)."""
    def fix(node):
        if isinstance(node, list):
            return [fix(x) for x in node]
        if isinstance(node, tuple):
            return tuple(fix(x) for x in node)
        if not isinstance(node, A.Node):
            return node
        if isinstance(node, A.Id) and node.name == pname:
            return A.FuncHandle(name=lit, line=node.line) if handle else A.Str(lit, node.line)
        for k, v in vars(node).items():
            if k == "targets":
                continue
            if isinstance(v, (A.Node, list, tuple)):
                setattr(node, k, fix(v))
        return node
    return fix(stmts)


def string_function_node(text: str, line: int = 0):
    """A function given by a string: a name, or an expression of its variables (as
    Octave's inline: the variables in alphabetical order, x when there are none)."""
    text = text.strip()
    if re.fullmatch(r"[A-Za-z]\w*", text):
        return A.FuncHandle(name=text, line=line)
    from .parser import parse
    if text.startswith("@"):
        return parse(f"__h = {text};").body[0].expr
    consts = {"pi", "e", "Inf", "inf", "NaN", "nan", "i", "j", "eps", "I", "J", "NA"}
    names = set()
    for m in re.finditer(r"(?<![\w.])([A-Za-z]\w*)(\s*\()?", re.sub(r"'[^']*'", "", text)):
        if not m.group(2) and m.group(1) not in consts:
            names.add(m.group(1))
    params = ", ".join(sorted(names)) or "x"
    return parse(f"__h = @({params}) {text};").body[0].expr


def _str2func_node(n):
    """str2func('name') or str2func('@(x) ...') with a literal argument."""
    if isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.base.name == "str2func" \
            and len(n.args) >= 1 and isinstance(n.args[0], A.Matrix) \
            and len(n.args[0].rows) == 1 and n.args[0].rows[0] \
            and all(isinstance(x, A.Str) for x in n.args[0].rows[0]):
        n.args[0] = A.Str("".join(x.value for x in n.args[0].rows[0]), n.line)
    if isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.base.name == "str2func" \
            and len(n.args) >= 1 and isinstance(n.args[0], A.Str):
        text = n.args[0].value.strip()
        if text.startswith("@"):
            from .parser import parse
            prog = parse(f"__h = {text};")
            e = prog.body[0].expr
            return e
        return A.FuncHandle(name=text, line=n.line)
    return None


def _transform(node, fn):
    """Replace, bottom-up, every node for which fn returns a node."""
    if isinstance(node, list):
        return [_transform(x, fn) for x in node]
    if isinstance(node, tuple):
        return tuple(_transform(x, fn) for x in node)
    if not isinstance(node, A.Node):
        return node
    for k, v in vars(node).items():
        if isinstance(v, (A.Node, list, tuple)):
            setattr(node, k, _transform(v, fn))
    r = fn(node)
    return node if r is None else r


def literal_rewrites(prog) -> None:
    prog.body = _transform(prog.body, _str2func_node)
    for f in prog.functions.values():
        f.body = _transform(f.body, _str2func_node)
