"""Static types used by the translator.

Every Octave value is classified by

* ``base``: ``int``, ``real``, ``bool``, ``char``, ``func``, ``empty`` or ``unknown``
* ``rank``: 0 (scalar), 1 (vector) or 2 (matrix)
* ``orient``: ``row`` or ``col`` for vectors, so that ``x'*y`` and display work

Octave stores every number as a double.  The translator keeps an ``int`` base
for values that are provably integer-valued (literals without a decimal point,
loop indices, sizes) so the generated Fortran can use integer loop variables
and subscripts.  Mixing ``int`` and ``real`` gives ``real``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

NUMERIC = ("bool", "int", "real", "complex")
_BASE_ORDER = {"unknown": -1, "empty": 0, "bool": 1, "int": 2, "real": 3, "complex": 4}
SPARSE = None   # set below


@dataclass(frozen=True)
class T:
    base: str
    rank: int = 0
    orient: str = ""            # 'row' / 'col' for rank-1 values
    target: Optional[int] = None  # anonymous-function uid (func) or struct id (struct)
    item: Optional["T"] = None    # element type of a cell array

    # convenience predicates
    @property
    def is_scalar(self) -> bool:
        return self.rank == 0

    @property
    def is_numeric(self) -> bool:
        return self.base in NUMERIC

    @property
    def known(self) -> bool:
        return self.base != "unknown"

    def with_base(self, base: str) -> "T":
        return T(base, self.rank, self.orient, None)

    def with_rank(self, rank: int, orient: str = "") -> "T":
        if rank == 1 and not orient:
            orient = "row"
        if rank != 1:
            orient = ""
        return T(self.base, rank, orient, None)

    def elem(self) -> "T":
        if self.base == "struct":
            return T("struct", 0, "", self.target)
        if self.base == "cell":
            return T("cell", 1, "row", None, self.item)
        return T(self.base)

    def transposed(self) -> "T":
        if self.rank == 1:
            return T(self.base, 1, "col" if self.orient == "row" else "row", self.target, self.item)
        return self

    def __str__(self) -> str:
        s = self.base
        if self.rank == 1:
            s += f"[{self.orient}]"
        elif self.rank == 2:
            s += "[:,:]"
        if self.target is not None:
            s += f"<{self.target}>"
        if self.item is not None:
            s += "{" + str(self.item) + "}"
        return s


UNKNOWN = T("unknown")
INT = T("int")
REAL = T("real")
COMPLEX = T("complex")
BOOL = T("bool")
CHAR = T("char")
CHAR1 = T("char", 0, "1")     # a string known to hold one character
CHARMAT = T("char", 2)          # a character matrix (rows of equal length)
FORMULA = T("char", 0, "fx")    # str2func of a string made at run time
EMPTY = T("empty")


def vec(base: str, orient: str = "row") -> T:
    return T(base, 1, orient)


def mat(base: str) -> T:
    return T(base, 2)


class TypeConflict(Exception):
    pass


def join_base(a: str, b: str) -> str:
    if a == b:
        return a
    if a == "unknown":
        return b
    if b == "unknown":
        return a
    if a == "empty":
        return b
    if b == "empty":
        return a
    if a in _BASE_ORDER and b in _BASE_ORDER:
        return a if _BASE_ORDER[a] >= _BASE_ORDER[b] else b
    raise TypeConflict(f"cannot combine {a} and {b} values in one variable")


def join(a: T, b: T) -> T:
    """Least upper bound of two variable types."""
    if a == b:
        return a
    if not a.known:
        return b
    if not b.known:
        return a
    if a.base == "empty":
        return b if b.rank else T(b.base, 1, "row") if b.base != "char" else b
    if b.base == "empty":
        return a if a.rank or a.base == "char" else T(a.base, 1, "row")
    if a.base == "sparse" or b.base == "sparse":
        if a.base == b.base:
            return a
        # a sparse matrix and anything else: a full matrix
        a = T("real", 2) if a.base == "sparse" else a
        b = T("real", 2) if b.base == "sparse" else b
        return join(a, b)
    if a.base == "func" or b.base == "func":
        if a.base == b.base == "func":
            if a.target != b.target:
                raise TypeConflict("a function-handle variable is assigned different functions")
            return a
        raise TypeConflict("a variable holds both a function handle and data")
    if a.base == "char" or b.base == "char":
        if a.base == b.base:
            if a.rank == 2 or b.rank == 2:
                # a string and a character matrix: a matrix (the string is one row)
                return a if a.rank == 2 else b
            return a if a == b else CHAR
        raise TypeConflict("a variable holds both character and numeric data")
    base = join_base(a.base, b.base)
    rank = max(a.rank, b.rank)
    if rank == 1:
        if a.rank == 1 and b.rank == 1 and a.orient != b.orient:
            # a row in one place and a column in another: a matrix of one row or
            # one column (marked "vec"), whose shape is known only at run time
            return T(base, 2, "vec")
        else:
            orient = a.orient if a.rank == 1 else b.orient
        return T(base, 1, orient)
    if all(x.rank == 1 or x.rank == 2 and x.orient == "vec" for x in (a, b)):
        # a row or column matrix with a vector (or another): still one row or column
        return T(base, 2, "vec")
    return T(base, rank)


def normalize_arg(t: T) -> T:
    """Argument types used to specialize user and anonymous functions."""
    if t.base in ("struct", "cell"):
        return t
    if t.base == "int":
        return T("real", t.rank, t.orient)
    if t.base == "empty":
        return t            # [] passed: the function may make it anything
    if t.base == "func":
        return t
    return T(t.base, t.rank, t.orient)


def normalize_result(t: T) -> T:
    if t.base in ("struct", "cell"):
        return t
    if t.base == "int":
        return T("real", t.rank, t.orient)
    if t.base in ("empty", "unknown"):
        return t if t.base == "unknown" else T("real", 1, "row")
    return t


def cell_item(t: T) -> T:
    """Element type stored in a cell array (numbers are stored as reals)."""
    if t.base == "complex":
        raise TypeConflict("complex values in cell arrays are not supported")
    if t.base in ("int", "bool"):
        return T("real", t.rank, t.orient)
    if t.base == "empty":
        return T("real", 2)
    if t.base == "cell":
        # a cell array inside a cell array (stored as a row)
        return T("cell", 1, "row", None, t.item)
    return T(t.base, t.rank, t.orient)


MIXED = T("mixed")


SPARSE = T("sparse", 2)     # a real sparse matrix (a variable stored by columns)
