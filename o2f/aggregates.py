"""Structs and cell arrays.

These functions are methods of :class:`o2f.translator.Translator`.

Structs become Fortran derived types.  Every struct value has a struct id;
ids are created where a struct first appears (a field assignment to a fresh
variable or a ``struct(...)`` call) and are merged (union-find) when struct
values meet, for example in ``t = s`` or when a function is called with
different structs.  The fields of a struct type are the union of all fields
assigned anywhere.

Cell arrays become arrays of the runtime type ``cell_t``, which can hold a
string, a real scalar, vector or matrix.  The translator tracks the element
type so that ``c{i}`` can name the right component; a cell whose elements
have different types can be built, displayed and printed but not indexed
with ``{}``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import ast as A
from .types import (CHAR, MIXED, REAL, UNKNOWN, T, TypeConflict, cell_item, join, vec)


@dataclass
class StructDef:
    sid: int
    hint: str
    fields: dict = field(default_factory=dict)   # Octave field name -> T


ITEM_COMPONENT = {0: "x", 1: "v", 2: "m"}


def _err(msg, line=0):
    from .translator import TranslateError
    return TranslateError(msg, line)


# ================================================================ struct registry
def init_aggregates(self):
    self.struct_defs: dict[int, StructDef] = {}
    self.struct_parent: dict[int, int] = {}
    self.struct_keys: dict = {}
    self.struct_counter = 0


def sfind(self, sid: int) -> int:
    while self.struct_parent.get(sid, sid) != sid:
        sid = self.struct_parent[sid]
    return sid


def sdef(self, sid: int) -> StructDef:
    return self.struct_defs[self.sfind(sid)]


def new_struct(self, key, hint: str) -> int:
    sid = self.struct_keys.get(key)
    if sid is not None:
        return self.sfind(sid)
    self.struct_counter += 1
    sid = self.struct_counter
    self.struct_defs[sid] = StructDef(sid=sid, hint=hint)
    self.struct_parent[sid] = sid
    self.struct_keys[key] = sid
    self.mark_changed()
    return sid


def unify(self, a: int, b: int) -> int:
    ra, rb = self.sfind(a), self.sfind(b)
    if ra == rb:
        return ra
    if self.mode == "emit":
        raise _err("internal: struct types merged during emission")
    lo, hi = min(ra, rb), max(ra, rb)
    self.struct_parent[hi] = lo
    dl, dh = self.struct_defs[lo], self.struct_defs[hi]
    for f, t in dh.fields.items():
        dl.fields[f] = self.join_t(dl.fields.get(f, UNKNOWN), t)
    self.mark_changed()
    return lo


def canon(self, t: T) -> T:
    if t is None:
        return t
    if t.base == "struct" and t.target is not None:
        r = self.sfind(t.target)
        if r != t.target:
            return T("struct", t.rank, t.orient, r)
        return t
    if t.base == "cell" and t.item is not None:
        it = self.canon(t.item)
        if it is not t.item:
            return T("cell", t.rank, t.orient, None, it)
    return t


def join_item(self, a: T, b: T) -> T:
    if a is None or not a.known:
        return b
    if b is None or not b.known:
        return a
    if a == MIXED or b == MIXED:
        return MIXED
    if a.base == "cell" and b.base == "cell":
        # cell arrays inside a cell array: their elements joined
        ai = a.item if a.item is not None else UNKNOWN
        bi = b.item if b.item is not None else UNKNOWN
        return T("cell", 1, "row", None, self.join_item(ai, bi))
    if a.base == "cell" or b.base == "cell":
        return MIXED
    if a.base in ("struct", "func") or b.base in ("struct", "func"):
        raise _err("cell arrays may hold strings, numeric arrays and cell arrays only")
    try:
        return join(a, b)
    except TypeConflict:
        return MIXED


def join_t(self, a: T, b: T) -> T:
    """join() extended to struct and cell types."""
    a, b = self.canon(a), self.canon(b)
    if a == b:
        return a
    if not a.known:
        return b
    if not b.known:
        return a
    if a.base == "struct" or b.base == "struct":
        if a.base == "empty":
            return b
        if b.base == "empty":
            return a
        if a.base != b.base:
            raise TypeConflict("a variable holds both a struct and another kind of value")
        sid = self.unify(a.target, b.target)
        rank = max(a.rank, b.rank)
        return T("struct", rank, "row" if rank == 1 else "", sid)
    if a.base == "cell" or b.base == "cell":
        if a.base == "empty":
            return b
        if b.base == "empty":
            return a
        if a.base != b.base:
            raise TypeConflict("a variable holds both a cell array and another kind of value")
        item = self.join_item(a.item, b.item)
        if a.rank == 2 or b.rank == 2:
            if a.rank != b.rank:
                raise TypeConflict("a variable holds both a 1-D and a 2-D cell array")
            return T("cell", 2, "", None, item)
        return T("cell", 1, a.orient or b.orient or "row", None, item)
    return join(a, b)


def set_field(self, sid: int, name: str, t: T, line: int = 0):
    if not t.known:
        return
    d = self.sdef(sid)
    old = d.fields.get(name, UNKNOWN)
    try:
        new = self.join_t(old, t)
    except TypeConflict as exc:
        raise _err(f"field '{name}': {exc}", line)
    d = self.sdef(sid)
    if new != self.canon(d.fields.get(name, UNKNOWN)):
        if self.mode == "emit":
            raise _err(f"internal: type of field '{name}' changed during emission", line)
        d.fields[name] = new
        self.mark_changed()


def field_type(self, t: T, name: str, line: int = 0) -> T:
    d = self.sdef(t.target)
    if name not in d.fields:
        if self.mode == "emit":
            raise _err(f"reference to unknown field '{name}'", line)
        return UNKNOWN
    return self.canon(d.fields[name])


# ================================================================ names used in the Fortran code
def comp_name(self, sid: int, fname: str) -> str:
    """Fortran component name of Octave field ``fname``."""
    from .translator import FORTRAN_RESERVED
    d = self.sdef(sid)
    cache = getattr(d, "_comps", None)
    if cache is None or len(cache) != len(d.fields):
        cache = {}
        used = set()
        for f in d.fields:
            c = f
            if c.lower() in FORTRAN_RESERVED:
                c += "_"
            base, k = c, 2
            while c.lower() in used:
                c = f"{base}{k}"
                k += 1
            used.add(c.lower())
            cache[f] = c
        d._comps = cache
    return cache.get(fname, fname)


def type_name(self, sid: int) -> str:
    names = getattr(self, "struct_type_names", None)
    if names is None:
        return "struct_t"
    return names[self.sfind(sid)]


def item_component(t: T) -> str:
    if t.base == "char":
        return "s"
    return ITEM_COMPONENT[t.rank]


# ================================================================ expressions
def is_designator(code: str) -> bool:
    return re.fullmatch(r"[A-Za-z]\w*(\([^()]*\))?(%[A-Za-z]\w*(\([^()]*\))?)*", code) is not None


def designator(self, ex):
    """A variable-like designator for ``ex`` (a temporary when it is a call)."""
    from .translator import Ex
    if is_designator(ex.code):
        return ex
    tmp = self.temp_for(ex.t)
    self.pre.append(f"{tmp} = {ex.code}")
    return Ex(tmp, ex.t)


def expr_field(self, e: A.Field):
    from .translator import Ex, unknown
    if isinstance(e.base, A.Id) and self.lookup_var(e.base.name)[0] is None \
            and e.base.name not in self.functions:
        raise _err(f"undefined variable '{e.base.name}'", e.line)
    b = self.expr(e.base)
    if not b.t.known:
        return unknown()
    if b.t.base in ("real", "int", "bool", "complex"):
        # Octave fails only when the statement is reached
        what = "scalar" if b.t.rank == 0 else "matrix"
        return Ex(f'error_value("{what} cannot be indexed with .")', b.t.elem())
    if b.t.base != "struct":
        raise _err(f"field '{e.name}' of a value that is not a struct", e.line)
    b = self.designator(b)
    ft = self.field_type(b.t, e.name, e.line)
    if not ft.known:
        return unknown()
    code = f"{b.code}%{self.comp_name(b.t.target, e.name)}"
    if b.t.rank == 0:
        return Ex(code, ft)
    if ft.rank != 0 or ft.base in ("char", "struct", "cell"):
        raise _err(f"[s.{e.name}] of a struct array needs a numeric scalar field", e.line)
    return Ex(code, T(ft.base, 1, "row"))


def cell_subscript(self, b, args: list, line: int = 0) -> str:
    """Scalar subscript of c{...} ("i, j" for a 2-D cell array)."""
    if len(args) == 2 and b.t.rank == 2:
        subs = []
        for d, a in enumerate(args):
            self.end_ctx.append((b.code, b.t, d, 2))
            try:
                code, kind = self.subscript(a)
            finally:
                self.end_ctx.pop()
            if kind != "scalar":
                raise _err("c{i, j} of a 2-D cell array needs scalar subscripts", line)
            subs.append(code)
        return ", ".join(subs)
    if len(args) == 2:
        one = [isinstance(a, A.Num) and a.text == "1" for a in args]
        if one[0]:
            args = [args[1]]
        elif one[1]:
            args = [args[0]]
        else:
            raise _err("2-D cell arrays are not supported", line)
    if len(args) != 1:
        raise _err("2-D cell arrays are not supported", line)
    self.end_ctx.append((b.code, b.t, 0, 1))
    try:
        code, kind = self.subscript(args[0])
    finally:
        self.end_ctx.pop()
    if kind != "scalar":
        raise _err("c{...} with several indices is supported only as a printf argument "
                   "or in [c{:}]", line)
    return code


def expr_cellindex(self, e: A.CellIndex):
    from .translator import Ex, unknown
    if isinstance(e.base, A.Id) and e.base.name == "varargin" and self.scope.kind == "func":
        return self.varargin_item(e)
    b = self.expr(e.base)
    if not b.t.known:
        return unknown()
    if b.t.base in ("real", "int", "bool", "complex"):
        # Octave fails only when the statement is reached
        what = "scalar" if b.t.rank == 0 else "matrix"
        return Ex(f'error_value("{what} cannot be indexed with {{")', b.t.elem())
    if b.t.base != "cell":
        raise _err("'{}' indexing of a value that is not a cell array", e.line)
    if isinstance(e.base, (A.Id, A.Field, A.CellIndex)) or (
            isinstance(e.base, A.Index) and isinstance(e.base.base, A.Id)
            and self.lookup_var(e.base.base.name)[0] is not None):
        b = self.designator(b)
    else:
        # f(x){k}: a call looks like an array element, so always a temporary
        tmp = self.temp_for(b.t)
        self.pre.append(f"{tmp} = {b.code}")
        b = Ex(tmp, b.t)
    item = self.canon(b.t.item) if b.t.item is not None else UNKNOWN
    if b.t.rank == 2 and len(e.args) == 1:
        # c{k} of a 2-D cell array: element k in column-major order
        self.end_ctx.append((b.code, b.t, 0, 1))
        try:
            k, kind = self.subscript(e.args[0])
        finally:
            self.end_ctx.pop()
        if kind != "scalar":
            raise _err("c{...} with several indices is supported only as a printf argument "
                       "or in [c{:}]", e.line)
        elem = f"cell_lin2({b.code}, {k})"
    else:
        elem = f"{b.code}({self.cell_subscript(b, e.args, e.line)})"
    if item == MIXED:
        raise _err("c{i} on a cell array whose elements have different types", e.line)
    if not item.known:
        return unknown()
    if item.base == "cell":
        # a cell array held in a cell array
        return Ex(f"cbox({elem})", item)
    if elem.startswith("cell_lin2("):
        return _cell_lin_elem(self, b, k, item)
    return Ex(f"{elem}%{item_component(item)}", item)


def cell_values(self, items: list, item: T) -> list[str]:
    """to_cell(...) constructors for the elements of a cell literal."""
    codes = []
    for x in items:
        if item != MIXED and item.known and x.t.base not in ("char", "cell"):
            x2 = self.to_real(self.to_num(x)) if x.t.base in ("int", "bool") else x
            code = self.convert(x2, item)
        else:
            code = self.to_num(x).code if x.t.base == "bool" else x.code
        codes.append(f"to_cell({code})")
    return codes


def expr_cell_literal(self, e: A.Cell):
    from .translator import Ex, unknown
    rows = [r for r in e.rows if r]
    if not rows:
        return Ex("[cell_t ::]", T("cell", 1, "row", None, UNKNOWN))
    if len(rows) == 1:
        nodes, orient = rows[0], "row"
    elif all(len(r) == 1 for r in rows):
        nodes, orient = [r[0] for r in rows], "col"
    elif all(len(r) == len(rows[0]) for r in rows):
        return _cell_literal_2d(self, rows, e.line)
    else:
        raise _err("vertical dimensions mismatch in a cell array literal", e.line)
    items = [self.expr(n) for n in nodes]
    if any(not x.t.known for x in items):
        return unknown()
    item = UNKNOWN
    for x in items:
        if x.t.base in ("struct", "func"):
            raise _err("cell arrays may hold strings, numeric arrays and cell arrays only", e.line)
        item = self.join_item(item, cell_item(x.t))
    return Ex(cell_list_code(self.cell_values(items, item)), T("cell", 1, orient, None, item))


def _cell_lin_elem(self, b, k, item):
    """c{k} of a 2-D cell array: the element in column-major order (a function result
    cannot be followed by %component, so the element goes to a temporary)."""
    from .translator import Ex
    if self.mode != "emit":
        return Ex("?", item)
    flat = self.temp_for(T("cell", 1, "col", None, item))
    self.pre.append(f"{flat} = cell_flat2({b.code})")
    self.pre.append(f"if ({k} < 1 .or. {k} > size({flat})) call error_stop('index ({k}): out of bound')")
    return Ex(f"{flat}({k})%{item_component(item)}", item)


def _cell_literal_2d(self, rows, line):
    """{a b; c d}: a 2-D cell array (the elements listed column by column)."""
    from .translator import Ex, unknown
    m, n = len(rows), len(rows[0])
    cols = [rows[i][j] for j in range(n) for i in range(m)]
    items = [self.expr(x) for x in cols]
    if any(not x.t.known for x in items):
        return unknown()
    item = UNKNOWN
    for x in items:
        if x.t.base in ("struct", "func"):
            raise _err("cell arrays may hold strings, numeric arrays and cell arrays only", line)
        item = self.join_item(item, cell_item(x.t))
    ct = T("cell", 2, "", None, item)
    if self.mode != "emit":
        return Ex("?", ct)
    # element by element into a temporary (reshape of cell arrays is miscompiled by
    # older gfortran)
    tmp = self.temp_for(ct)
    codes = self.cell_values(items, item)
    self.pre.append(f"if (allocated({tmp})) deallocate({tmp})")
    self.pre.append(f"allocate({tmp}({m}, {n}))")
    for idx, code in enumerate(codes):
        self.pre.append(f"{tmp}({idx % m + 1}, {idx // m + 1}) = {code}")
    return Ex(tmp, ct)


def cell_list_code(values: list[str]) -> str:
    """cell_list(...) takes at most 20 elements; longer lists are concatenated."""
    chunks = [f"cell_list({', '.join(values[k:k + 20])})" for k in range(0, len(values), 20)]
    code = chunks[0]
    for c in chunks[1:]:
        code = f"cell_cat({code}, {c})"
    return code


def cs_list(self, node):
    """For c{:} return the cell expression c, else None."""
    if isinstance(node, A.CellIndex) and len(node.args) == 1 and isinstance(node.args[0], A.Colon):
        return node.base
    return None


# ================================================================ assignment to fields and cells
def split_path(node):
    path = []
    while not isinstance(node, A.Id):
        if isinstance(node, A.Field):
            path.append(("field", node.name))
        elif isinstance(node, A.Index):
            path.append(("index", node.args))
        elif isinstance(node, A.CellIndex):
            path.append(("cell", node.args))
        else:
            raise _err("invalid assignment target")
        node = node.base
    path.reverse()
    return node.name, path


def indexed_numeric_type(self, old: T, args: list, rt: T) -> T:
    """Type of a numeric array after x(args) = value of type rt."""
    nargs = len(args)
    if old.base == "char" or rt.base == "char":
        return CHAR
    if old.known and old.base not in ("empty",) and old.rank > 0:
        rank, orient = old.rank, old.orient
    else:
        rank, orient = (1, "row") if nargs == 1 else (2, "")
        if nargs == 2 and isinstance(args[1], A.Num) and args[1].text == "1" and not (
                isinstance(args[0], A.Num) and args[0].text == "1"):
            rank, orient = 1, "col"
        elif nargs == 2 and isinstance(args[0], A.Num) and args[0].text == "1":
            rank, orient = 1, "row"
    base = rt.base if rt.base != "empty" else "real"
    return T(base, rank, orient if rank == 1 else "")


def path_type(self, cur: T, path: list, rt: T, key: tuple, line: int) -> T:
    """Type of a variable after assigning a value of type rt to var<path>."""
    cur = self.canon(cur) if cur is not None else UNKNOWN
    if not path:
        return rt
    kind, arg = path[0]
    rest = path[1:]
    if kind == "field":
        if cur.base == "struct":
            sid = self.sfind(cur.target)
        elif cur.base in ("unknown", "empty"):
            sid = self.new_struct(key, key[-1] if isinstance(key[-1], str) else "struct")
        else:
            raise _err(f"field assignment to a value that is not a struct", line)
        old = self.canon(self.sdef(sid).fields.get(arg, UNKNOWN))
        new = self.path_type(old, rest, rt, key + (arg,), line)
        self.set_field(sid, arg, new, line)
        rank = cur.rank if cur.base == "struct" else 0
        return T("struct", rank, "row" if rank == 1 else "", self.sfind(sid))
    if kind == "cell":
        if cur.base not in ("cell", "unknown", "empty"):
            raise _err("'{}' assignment to a value that is not a cell array", line)
        item = cur.item if cur.base == "cell" and cur.item is not None else UNKNOWN
        if rest:
            new_item = self.path_type(item, rest, rt, key + ("{}",), line)
        else:
            if rt.base in ("struct", "func"):
                raise _err("cell arrays may hold strings, numeric arrays and cell arrays only", line)
            new_item = cell_item(rt)
        if cur.base == "cell" and cur.rank == 2:
            return T("cell", 2, "", None, self.join_item(item, new_item))
        one = [isinstance(a, A.Num) and a.text == "1" for a in arg]
        if cur.base != "cell" and len(arg) == 2 and not any(one):
            # c{i, j} = v creating a cell array: two-dimensional
            return T("cell", 2, "", None, self.join_item(item, new_item))
        orient = cur.orient if cur.base == "cell" else "row"
        if cur.base != "cell" and len(arg) == 2 and isinstance(arg[1], A.Num) and arg[1].text == "1":
            orient = "col"
        return T("cell", 1, orient, None, self.join_item(item, new_item))
    # paren index
    if cur.base == "struct" or (rest and rest[0][0] == "field") or (
            not rest and rt.base == "struct"):
        elem = T("struct", 0, "", cur.target) if cur.base == "struct" else UNKNOWN
        new = self.path_type(elem, rest, rt, key, line) if rest else rt
        if new.base != "struct":
            raise _err("assignment of a non-struct value to an element of a struct array", line)
        if elem.base == "struct" and new.target != elem.target:
            self.unify(elem.target, new.target)
        return T("struct", 1, "row", self.sfind(new.target))
    if cur.base == "cell" or rt.base == "cell":
        if rest:
            raise _err("unsupported cell array assignment", line)
        if rt.base != "cell":
            raise _err("c(i) = value needs a cell value; use c{i} = value", line)
        return self.join_t(cur, rt) if cur.base == "cell" else rt
    if rest:
        raise _err("indexing followed by further subscripts on the left of '='", line)
    return self.indexed_numeric_type(cur, arg, rt)


def assign_path(self, tgt, rhs, line: int, printed: bool):
    """Assignment to a target involving fields or cell indexing."""
    from .translator import Ex
    root, path = split_path(tgt)
    scope = self.scope
    if root in scope.params:
        scope.modified_params.add(root)
    if root in ("varargin",):
        raise _err("assignment to varargin", line)
    if self.lookup_var(root)[0] is None:
        raise _err(f"'{root}' is not a variable", line)
    owner = self.owner_scope(root)
    if isinstance(rhs, A.Matrix) and not rhs.rows and path[-1][0] == "field":
        ex = Ex("?", T("empty"))
    else:
        ex = self.expr(rhs)
    if not ex.t.known:
        return
    if ex.t.base == "func":
        raise _err("function handles in structs or cells are not supported", line)
    cur = owner.vars.get(root, UNKNOWN)
    c0 = self.canon(cur)
    if path[0][0] == "field" and c0.base in ("real", "int", "bool", "complex"):
        # x.f = ... of a number: Octave stops (a graphics handle here, often)
        what = "scalar" if c0.rank == 0 else "matrix"
        if self.mode == "emit":
            self.flush_pre()
            self.emit(f'call error_stop("{what} cannot be indexed with .")')
        self.stmt_stops = True
        return
    new = self.path_type(cur, path, ex.t, ("var", id(owner), root), line)
    self.set_var(owner, root, new, line)
    t = self.canon(owner.vars.get(root, UNKNOWN))
    code = owner.fname(root)
    lines = self.path_code(code, t, path, ex, root, line)
    if self.mode == "emit":
        self.flush_pre()
        for ln in lines:
            self.emit(ln)
        if root in scope.persistents:
            self.emit(f"{self.persistent_flag(root)} = .true.")


def path_code(self, code: str, t: T, path: list, rhs, root: str, line: int) -> list[str]:
    from .translator import Ex
    lines: list[str] = []
    grow = root in self.scope.grow_vars
    for i, (kind, arg) in enumerate(path):
        last = i == len(path) - 1
        t = self.canon(t)
        if kind == "field":
            ft = self.field_type(t, arg, line)
            code = f"{code}%{self.comp_name(t.target, arg)}"
            t = ft
            if last:
                if rhs.t.base == "empty":
                    lines.append(f"{code} = {self.empty_value(t)}")
                else:
                    lines.append(f"{code} = {self.convert(rhs, t)}")
            continue
        if kind == "cell":
            item = self.canon(t.item) if t.item is not None else UNKNOWN
            if len(arg) == 1 and self.is_end_plus(arg[0]):
                if not last:
                    raise _err("c{end+1} must be the whole assignment target", line)
                lines.append(f"{code} = cell_append({code}, {self.cell_values([rhs], item)[0]})")
                return lines
            sub = self.cell_subscript(Ex(code, t), arg, line)
            if i == 0:
                # c{k} = v past the end grows c, as in Octave
                lines.append(f"call ensure_size({code}, {sub})")
            if last:
                lines.append(f"{code}({sub}) = {self.cell_values([rhs], item)[0]}")
                return lines
            if item.base == "cell":
                # c{i}{...} = v: the inner cell array copied out, changed, and stored
                # back as a new entry (entries of the table never change)
                tmp = self.temp_for(item)
                lines.append(f"{tmp} = cbox({code}({sub}))")
                lines.extend(self.path_code(tmp, item, path[i + 1:], rhs, "", line))
                lines.append(f"{code}({sub}) = to_cell({tmp})")
                return lines
            if item == MIXED:
                raise _err("c{i}(...) on a cell array whose elements have different types", line)
            code = f"{code}({sub})%{item_component(item)}"
            t = item
            continue
        # paren index
        if last:
            lines.extend(self.index_target_code(code, t, arg, rhs, grow and i == 0))
            return lines
        if t.base != "struct" or t.rank != 1:
            raise _err("unsupported assignment target", line)
        if len(arg) == 1 and self.is_end_plus(arg[0]):
            if i == 0 and code.replace("_", "").isalnum():
                # a struct array not yet created has no elements
                lines.append(f"if (.not. allocated({code})) allocate({code}(0))")
            lines.append(f"call ensure_size({code}, size({code}) + 1)")
            code = f"{code}(size({code}))"
            t = t.elem()
            grow = False
            continue
        self.end_ctx.append((code, t, 0, 1))
        try:
            sub, k = self.subscript(arg[0]) if len(arg) == 1 else (None, None)
        finally:
            self.end_ctx.pop()
        if len(arg) != 1 or k != "scalar":
            raise _err("a struct array element must be selected with one scalar index", line)
        if grow and i == 0:
            lines.append(f"call ensure_size({code}, {sub})")
        code = f"{code}({sub})"
        t = t.elem()
    return lines


# ================================================================ builtins for structs and cells
def aggregate_builtin(self, name: str, args: list, node):
    """Translate struct/cell library functions; None when ``name`` is not one."""
    from .translator import Ex, unknown
    from .builtins import _is_str
    if name == "struct":
        if len(args) % 2:
            raise _err("struct() needs field name / value pairs")
        key = ("ctor", id(node))
        sid = self.new_struct(key, "struct")
        vals = []
        for k in range(0, len(args), 2):
            if not _is_str(args[k]):
                raise _err("struct() field names must be literal strings")
            v = self.expr(args[k + 1])
            if not v.t.known:
                return unknown()
            if v.t.base == "cell":
                raise _err("struct() with cell-array values (struct arrays) is not supported")
            self.set_field(sid, args[k].value, v.t)
            vals.append((args[k].value, v))
        sid = self.sfind(sid)
        st = T("struct", 0, "", sid)
        if self.mode != "emit":
            return Ex("?", st)
        parts = []
        for fname, v in vals:
            ft = self.field_type(st, fname)
            code = self.empty_value(ft) if v.t.base == "empty" else self.convert(v, ft)
            parts.append(f"{self.comp_name(sid, fname)}={code}")
        return Ex(f"{self.type_name(sid)}({', '.join(parts)})", st)
    if name in ("isfield", "isstruct", "iscell", "iscellstr", "fieldnames", "numfields", "getfield",
                "rmfield", "setfield"):
        x = self.expr(args[0]) if args else None
        if x is not None and not x.t.known:
            return unknown()
        if name == "isstruct":
            return Ex(".true." if x.t.base == "struct" else ".false.", T("bool"))
        if name == "iscell":
            return Ex(".true." if x.t.base == "cell" else ".false.", T("bool"))
        if name == "iscellstr":
            ok = x.t.base == "cell" and x.t.item is not None and x.t.item.base == "char"
            return Ex(".true." if ok else ".false.", T("bool"))
        if x.t.base != "struct" and name == "isfield":
            return Ex(".false.", T("bool"))       # isfield of a non-struct is false
        if x.t.base != "struct" and name == "fieldnames":
            # Octave stops if the call is made (often guarded by isstruct/isempty)
            self.pre.append('call error_stop("fieldnames: Invalid input argument")')
            return Ex("[cell_t ::]", T("cell", 1, "col", None, T("char")))
        if x.t.base != "struct":
            raise _err(f"{name} of a value that is not a struct")
        fields = list(self.sdef(x.t.target).fields)
        if name == "isfield":
            if not _is_str(args[1]):
                raise _err("isfield needs a literal field name")
            return Ex(".true." if args[1].value in fields else ".false.", T("bool"))
        if name == "numfields":
            return Ex(str(len(fields)), T("int"))
        if name == "fieldnames":
            from .translator import fortran_string
            codes = [f"to_cell({fortran_string(f)})" for f in fields]
            return Ex(cell_list_code(codes), T("cell", 1, "col", None, CHAR))
        if name == "getfield":
            if not _is_str(args[1]):
                raise _err("getfield needs a literal field name")
            return self.expr(A.Field(base=args[0], name=args[1].value))
        if name == "rmfield" and len(args) == 2 and x.t.rank == 0:
            # a struct of a new type with the other fields
            if _is_str(args[1]):
                drop = [args[1].value]
            elif isinstance(args[1], A.Cell) and all(_is_str(v) for r in args[1].rows for v in r):
                drop = [v.value for r in args[1].rows for v in r]
            else:
                raise _err("rmfield needs literal field names")
            missing = [f for f in drop if f not in fields]
            if missing:
                return Ex(f'error_value("rmfield: structure does not contain remove field {missing[0]}")',
                          x.t)
            keep = [f for f in fields if f not in drop]
            sid = self.new_struct(("rmfield", id(node)), "struct")
            for f in keep:
                self.set_field(sid, f, self.field_type(x.t, f))
            sid = self.sfind(sid)
            st = T("struct", 0, "", sid)
            if self.mode != "emit":
                return Ex("?", st)
            b = self.designator(x)
            # field by field into a temporary (a structure constructor with
            # deferred-length character components loses them in older gfortran)
            tmp = self.temp_for(st)
            for f in keep:
                self.pre.append(f"{tmp}%{self.comp_name(sid, f)} = "
                                f"{b.code}%{self.comp_name(x.t.target, f)}")
            return Ex(tmp, st)
        raise _err(f"{name} is not supported")
    if name == "cell":
        from .builtins import _dims_from_args
        rank, orient, dims = _dims_from_args(self, args)
        if rank == 2 and len(args) == 1 and dims:
            # cell(n), used through one subscript: its n*n elements in a row
            n = dims[0]
            return Ex(f"cells(({n}) * ({n}))", T("cell", 1, "row", None, UNKNOWN))
        if rank == 2 and len(dims) == 2:
            return Ex(f"cells_2({dims[0]}, {dims[1]})", T("cell", 2, "", None, UNKNOWN))
        if rank == 2:
            raise _err("2-D cell arrays are not supported; use cell(1, n)")
        n = dims[0] if dims else "1"
        return Ex(f"cells({n})", T("cell", 1, orient or "row", None, UNKNOWN))
    if name == "textscan" and len(args) in (2, 3) and isinstance(args[1], A.Str) \
            and args[1].value.strip() in ("%s", "%q"):
        # C = textscan(fid, '%s') (or '%q'): a cell holding the cell of words
        f = self.expr(args[0])
        if not f.t.known:
            return unknown()
        nmax = "-1"
        if len(args) == 3:
            nx = self.expr(args[2])
            if not nx.t.known:
                return unknown()
            nmax = self.to_int(self.to_num(nx)).code
        q = ".true." if args[1].value.strip() == "%q" else ".false."
        inner = T("cell", 1, "row", None, CHAR)
        return Ex(f"cell_list(to_cell(textscan_words({self.to_int(f).code}, {q}, {nmax})))",
                  T("cell", 1, "row", None, inner))
    if name == "textread" and len(args) == 2 and isinstance(args[1], A.Str) \
            and args[1].value.strip() == "%s":
        # the words of a file, as a column cell array of strings
        f = self.expr(args[0])
        if not f.t.known:
            return unknown()
        return Ex(f"textread_words({f.code})", T("cell", 1, "col", None, CHAR))
    if name == "cell2mat" and len(args) == 1:
        # a 1-D cell array: [c{:}] (a column of scalars for a column cell array)
        c = self.expr(args[0])
        if not c.t.known:
            return unknown()
        if c.t.base != "cell" or c.t.rank != 1:
            raise _err("cell2mat is supported for 1-D cell arrays")
        line = getattr(node, "line", 0)
        cat = A.Matrix(rows=[[A.CellIndex(base=args[0], args=[A.Colon(line=line)], line=line)]],
                       line=line)
        item = c.t.item
        if item is not None and item.known and item.rank == 1 and item.base in ("int", "real", "bool") \
                and item.orient in ("row", "col") and item.orient != (c.t.orient or "row"):
            # columns side by side, or rows stacked: a matrix
            fn = "cell2mat_hcols" if item.orient == "col" else "cell2mat_vrows"
            return Ex(f"{fn}({c.code})", T("real", 2))
        if c.t.orient == "col":
            item = c.t.item
            if item is None or not item.known:
                return unknown()
            if item == MIXED:
                # elements of different kinds: stacked at run time
                return Ex(f"cell2mat_col({c.code})", vec("real", "col"))
            if item is not None and item.known and item.rank == 0:
                return self.expr(A.Postfix(op=".'", operand=cat, line=line))
            if item is not None and (item == MIXED or item.known and item.rank <= 2
                                     and item.base in ("int", "real", "bool")):
                # the elements stacked at run time (each a scalar or a column)
                return Ex(f"cell2mat_col({c.code})", vec("real", "col"))
            raise _err("cell2mat of a column cell array is supported for numeric elements")
        return self.expr(cat)
    if name in ("strjoin", "strsplit", "num2cell", "cellfun"):
        if name == "cellfun":
            return self.cellfun(args)
        exs = [self.expr(a) for a in args]
        if any(not x.t.known for x in exs):
            return unknown()
        if name == "num2cell":
            x = self.to_real(self.to_num(exs[0]))
            if x.t.rank != 1:
                raise _err("num2cell is supported for vectors")
            return Ex(f"num2cell({x.code})", T("cell", 1, x.t.orient, None, REAL))
        if name == "strsplit" and len(args) > 2:
            # strsplit(s, d, 'CollapseDelimiters', tf)
            if len(args) == 4 and _is_str(args[2]) \
                    and args[2].value.lower() == "collapsedelimiters":
                tf = self.to_bool(exs[3]).code
                return Ex(f"strsplit({exs[0].code}, {exs[1].code}, collapse={tf})",
                          T("cell", 1, "row", None, CHAR))
            raise _err("strsplit: only the CollapseDelimiters option is supported")
        codes = ", ".join(x.code for x in exs)
        if name == "strjoin":
            return Ex(f"strjoin({codes})", CHAR)
        return Ex(f"strsplit({codes})", T("cell", 1, "row", None, CHAR))
    return None


def cellfun(self, args: list):
    from .translator import Ex, unknown
    from .builtins import _is_str
    from .types import normalize_arg
    if len(args) < 2:
        raise _err("cellfun needs a function and a cell array")
    fnode, cnode = args[0], args[1]
    uniform = True
    rest = args[2:]
    if len(rest) == 2 and _is_str(rest[0]) and rest[0].value.lower() == "uniformoutput":
        v = rest[1]
        uniform = not ((isinstance(v, A.Id) and v.name == "false") or
                       (isinstance(v, A.Num) and v.text == "0"))
    elif rest:
        raise _err("cellfun is supported with one cell array (and 'UniformOutput')")
    if _is_str(fnode):
        fnode = A.FuncHandle(name=fnode.value, line=getattr(fnode, "line", 0))
    c = self.expr(cnode)
    if not c.t.known:
        return unknown()
    if c.t.base != "cell":
        raise _err("cellfun needs a cell array")
    item = self.canon(c.t.item) if c.t.item is not None else UNKNOWN
    if item == MIXED:
        # cells of mixed types: the queries the runtime answers from the element's kind
        queries = {"numel": (1, "real"), "length": (2, "real"), "isempty": (3, "bool"),
                   "ischar": (4, "bool"), "isnumeric": (5, "bool"), "isscalar": (6, "bool")}
        fname = fnode.name if isinstance(fnode, A.FuncHandle) else None
        if fname in queries and uniform and self.lookup_var(fname)[0] is None \
                and fname not in self.functions:
            q, base = queries[fname]
            code = f"cell_query({c.code}, {q})"
            if base == "bool":
                code = f"({code} /= 0.0_dp)"
            return Ex(code, T(base, 1, c.t.orient or "row"))
        raise _err("cellfun on a cell array whose elements have different types "
                   "(supported: numel, length, isempty, ischar, isnumeric, isscalar)")
    if not item.known:
        return unknown()
    at = normalize_arg(item)
    proc = self.handle_arg(fnode, (at,), result_rank=None)
    if proc == "?":
        return unknown()
    from .builtins import _last_spec
    spec = _last_spec(self, fnode, (at,))
    if spec is None or not spec.result.known:
        return unknown()
    arr = c.code
    if not re.fullmatch(r"[A-Za-z_]\w*(%\w+)*", arr):
        # (num2cell(x) is not an array that can be indexed)
        arr = self.temp_for(c.t)
        self.pre.append(f"{arr} = {c.code}")
    k = self.scope.new_temp("i", T("int")) if self.mode == "emit" else "i_"
    elem = f"{arr}({k})%{item_component(item)}"
    rt = spec.result
    if uniform:
        if rt.rank != 0 or rt.base == "char":
            raise _err("cellfun with UniformOutput true needs scalar results")
        return Ex(f"[({proc}({elem}), {k} = 1, size({arr}))]", T(rt.base, 1, c.t.orient))
    # built with a loop: array constructors of cell_t values are avoided
    res = self.temp_for(T("cell", 1, c.t.orient, None, cell_item(rt)))
    self.pre.append(f"{res} = cells(size({arr}))")
    self.pre.append(f"do {k} = 1, size({arr})")
    self.pre.append(f"   {res}({k}) = to_cell({proc}({elem}))")
    self.pre.append("end do")
    return Ex(res, T("cell", 1, c.t.orient, None, cell_item(rt)))


# ================================================================ emission of the types module
def live_struct_ids(self) -> list[int]:
    seen: list[int] = []

    def visit(t):
        if t is None:
            return
        t = self.canon(t)
        if t.base == "struct" and t.target is not None:
            r = self.sfind(t.target)
            if r in seen:
                return
            for ft in self.struct_defs[r].fields.values():
                visit(ft)       # nested types first
            if r not in seen:
                seen.append(r)
        elif t.base == "cell":
            visit(t.item)

    scopes = [self.main, self.gscope] + [s.scope for s in self.live_specs if s.scope] + \
             [a.scope for a in self.live_anons if a.scope]
    for sc in scopes:
        for t in list(sc.vars.values()) + list(sc.temps.values()):
            visit(t)
    for s in self.live_specs:
        for t in list(s.argtypes) + list(s.out_types):
            visit(t)
    return seen


def assign_struct_names(self, taken: set):
    names = {}
    used = set(taken)
    for sid in self.live_struct_ids():
        hint = re.sub(r"\W", "_", self.struct_defs[sid].hint) or "struct"
        base = f"{hint}_t"
        cand, k = base, 2
        while cand.lower() in used:
            cand = f"{hint}{k}_t"
            k += 1
        used.add(cand.lower())
        names[sid] = cand
    self.struct_type_names = names
    return names


def component_decl(self, t: T, name: str) -> str:
    t = self.canon(t)
    if not t.known or t.base == "empty":
        t = T("real", 2) if t.base == "empty" else REAL
    if t.base == "struct":
        tn = self.type_name(t.target)
        return f"type({tn}), allocatable :: {name}(:)" if t.rank else f"type({tn}) :: {name}"
    if t.base == "cell":
        return f"type(cell_t), allocatable :: {name}{'(:,:)' if t.rank == 2 else '(:)'}"
    if t.base == "char":
        return f"character(len=:), allocatable :: {name}"
    ft = {"int": "integer", "real": "real(dp)", "bool": "logical", "complex": "complex(dp)"}[t.base]
    if t.rank == 0:
        init = {"int": "0", "real": "0.0_dp", "bool": ".false.",
                "complex": "(0.0_dp, 0.0_dp)"}[t.base]
        return f"{ft} :: {name} = {init}"
    dims = "(:)" if t.rank == 1 else "(:,:)"
    return f"{ft}, allocatable :: {name}{dims}"


def emit_types_module(self, mod: str) -> list[str]:
    sids = list(self.struct_type_names)
    out = [f"module {mod}", "use octave_rt", "implicit none", ""]
    for sid in sids:
        tn = self.struct_type_names[sid]
        out.append(f"type :: {tn}")
        for f, t in self.struct_defs[sid].fields.items():
            out.append("   " + self.component_decl(t, self.comp_name(sid, f)))
        out.append(f"end type {tn}")
        out.append("")
    procs = []
    for sid in sids:
        tn = self.struct_type_names[sid]
        procs.append((f"show_{tn}", f"show_{tn}_arr", f"disp_{tn}", f"ensure_size_{tn}"))
    out.append("interface show")
    out.append("   module procedure " + ", ".join(p for x in procs for p in x[:2]))
    out.append("end interface show")
    out.append("interface disp")
    out.append("   module procedure " + ", ".join(x[2] for x in procs))
    out.append("end interface disp")
    out.append("interface ensure_size")
    out.append("   module procedure " + ", ".join(x[3] for x in procs))
    out.append("end interface ensure_size")
    out.append("")
    out.append("contains")
    from .translator import fortran_string
    for sid in sids:
        tn = self.struct_type_names[sid]
        fields = self.struct_defs[sid].fields
        body = []
        for f, t in fields.items():
            t = self.canon(t)
            comp = f"x%{self.comp_name(sid, f)}"
            col = ", col=.true." if t.rank == 1 and t.orient == "col" and t.base != "struct" else ""
            show = f'call show("{f}", {comp}{col})'
            if t.base in ("char", "cell") or (t.rank > 0) or t.base == "empty":
                body.append(f"   if (allocated({comp})) then")
                body.append(f"      {show}")
                body.append("   else")
                body.append(f'      call put_line("{f} = [](0x0)")')
                body.append("   end if")
            else:
                body.append(f"   {show}")
        names = [fortran_string(f) for f in fields] or ['""']
        width = max([len(f) for f in fields] + [1])
        out += ["", f"subroutine show_{tn}(name, x)",
                "   character(len=*), intent(in) :: name",
                f"   type({tn}), intent(in) :: x",
                "   call struct_begin(name)",
                f"   call fields_{tn}(x)",
                "   call struct_end()",
                f"end subroutine show_{tn}",
                "", f"subroutine disp_{tn}(x)",
                f"   type({tn}), intent(in) :: x",
                "   call struct_disp_begin()",
                f"   call fields_{tn}(x)",
                "   call struct_disp_end()",
                f"end subroutine disp_{tn}",
                "", f"subroutine fields_{tn}(x)",
                f"   type({tn}), intent(in) :: x"] + body + [
                f"end subroutine fields_{tn}",
                "", f"subroutine show_{tn}_arr(name, x)",
                "   character(len=*), intent(in) :: name",
                f"   type({tn}), intent(in) :: x(:)",
                f"   call struct_array_show(name, size(x), [character(len={width}) :: "
                f"{', '.join(names)}])",
                f"end subroutine show_{tn}_arr",
                "", f"subroutine ensure_size_{tn}(x, n)",
                f"   type({tn}), allocatable, intent(inout) :: x(:)",
                "   integer, intent(in) :: n",
                f"   type({tn}), allocatable :: tmp(:)",
                "   if (.not. allocated(x)) allocate(x(0))",
                "   if (size(x) >= n) return",
                "   allocate(tmp(n))",
                "   tmp(1:size(x)) = x",
                "   call move_alloc(tmp, x)",
                f"end subroutine ensure_size_{tn}"]
    out += ["", f"end module {mod}", ""]
    return out
