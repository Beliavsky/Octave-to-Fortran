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


def split_program(prog) -> None:
    ALIASES.clear()
    split_handle_vars(prog.body)
    drop_loop_var_inits(prog.body)
    split_reorientations(prog.body)
    for f in prog.functions.values():
        split_handle_vars(f.body, protected=set(f.params) | set(f.outputs))
        drop_loop_var_inits(f.body, protected=set(f.params) | set(f.outputs))
        glob = {n for st in _walk(f.body) if isinstance(st, A.Global) for n in st.names}
        if "varargin" not in f.params:
            split_reorientations(f.body, f.params, f.outputs, protected=glob)
    prog.aliases = dict(ALIASES)


# x = f(x) with these f changes the class of x
CONVERSIONS = {"char", "double", "num2str", "str2double", "str2num", "int2str", "logical",
               "int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64"}


def _reorient_target(st):
    """Name x if ``st`` is x = x', x = x.', x = x(:) or x = x(:)'."""
    if not (isinstance(st, A.Assign) and st.op == "=" and len(st.targets) == 1
            and isinstance(st.targets[0], A.Id)):
        return None
    name = st.targets[0].name
    e = st.expr
    if isinstance(e, A.Index) and isinstance(e.base, A.Id) and e.base.name in CONVERSIONS \
            and len(e.args) == 1:
        e2 = e.args[0]
        return name if isinstance(e2, A.Id) and e2.name == name else None
    if isinstance(e, A.Postfix):
        e = e.operand
    if isinstance(e, A.Index) and len(e.args) == 1 and isinstance(e.args[0], A.Colon):
        e = e.base
    if isinstance(e, A.Id) and e.name == name and e is not st.expr:
        return name
    return None


def _rename(node, old, new):
    for n in _walk(node):
        if isinstance(n, A.Id) and n.name == old:
            n.name = new
        elif isinstance(n, A.For) and n.var == old:
            n.var = new


def _insert_before_returns(stmts: list, make) -> None:
    i = 0
    while i < len(stmts):
        st = stmts[i]
        if isinstance(st, A.Return):
            stmts.insert(i, make())
            i += 2
            continue
        for v in vars(st).values():
            if isinstance(v, list):
                if v and all(isinstance(x, A.Node) for x in v):
                    _insert_before_returns(v, make)
                else:
                    for x in v:
                        if isinstance(x, tuple) and len(x) == 2 and isinstance(x[1], list):
                            _insert_before_returns(x[1], make)
        i += 1


def split_reorientations(body: list, params=None, outputs=(), protected=()) -> None:
    """``x = x'`` gives x the other orientation from that statement on: give
    the earlier x its own name so that each variable has one orientation."""
    used = {n.name for n in _walk(body) if isinstance(n, A.Id)} | set(params or [])
    for i, st in enumerate(list(body)):
        name = _reorient_target(st)
        if name is None or name in protected:
            continue
        k = body.index(st)
        new = f"{name}_0"
        while new in used:
            new += "_"
        used.add(new)
        ALIASES[new] = name
        earlier = body[:k]
        _rename(earlier, name, new)
        _rename(st.expr, name, new)
        if params is not None and name in params:
            params[params.index(name)] = new
        if name in outputs:
            line = st.line
            def copy():
                a = A.Assign([A.Id(name, line)], A.Id(new, line), printed=False, line=line)
                a.weak = True
                return a
            _insert_before_returns(earlier, copy)
            body[:k] = earlier
