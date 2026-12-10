"""Octave builtin functions: translation to Fortran intrinsics or runtime calls.

These functions are methods of :class:`o2f.translator.Translator` (they are
imported into the class body), so ``self`` is the translator.
"""

from __future__ import annotations

from . import ast as A
from .types import BOOL, CHAR, COMPLEX, INT, REAL, UNKNOWN, T, mat, normalize_arg, vec

# public names of the Fortran runtime module (user variables are renamed
# when they collide with these)
RUNTIME_NAMES = {
    "pi", "inf", "nan", "colon", "zeros", "ones", "eye", "rand", "randn", "randi", "rng",
    "linspace", "logspace", "filled", "row_mat", "col_mat", "hcat", "vcat", "outer", "solve",
    "inv", "det", "mpower", "mean", "median", "std", "var", "mode", "cumsum", "cumprod",
    "sort", "find", "diag", "trace", "triu", "tril", "cross", "kron", "flip", "fliplr",
    "flipud", "diff", "unique", "ismember", "setdiff", "intersect", "union", "trapz",
    "polyval", "polyfit", "interp1", "factorial", "nchoosek", "gcd", "lcm", "isprime",
    "primes", "fzero", "fminsearch", "fminbnd", "integral", "fsolve", "num2str", "mat2str",
    "sprintf", "fprintf", "disp", "show", "oarg", "error_stop", "warning", "upper", "lower",
    "strrep", "strcmp", "strcmpi", "str2double", "strfind", "isnan", "isinf", "isfinite",
    "tic", "toc", "toc_print", "cputime", "datenum_now", "datevec", "datestr", "clock_vec", "signum", "roots", "fft", "ifft", "angle", "nthroot", "log2", "log1p", "expm1",
    "repmat", "ensure_size", "get_linear", "set_linear", "delete_elements", "delete_rows",
    "delete_cols", "char_elems", "char_codes", "codes_to_char", "set_chars", "scalar_of", "fsolve", "format_long", "format_short", "eig", "eig_sym", "chol",
    "svd", "matrix_rank", "cond", "isequal", "quantile", "prctile", "corr", "corrcoef",
    "dec2bin", "reverse_str", "fzero_sub", "fminsearch_sub", "fminbnd_sub", "sort_index",
    "fun_s_s", "fun_v_s", "octave_rt", "assert_true", "norm_mat", "cov", "dp", "cummax", "cummin",
    "meshgrid_x", "meshgrid_y", "magic", "floor_r", "ceil_r", "int2str", "skewness", "kurtosis", "circshift",
}

ELEMENTAL_REAL = {
    "sqrt": "sqrt", "exp": "exp", "log": "log", "log10": "log10", "log2": "log2",
    "sin": "sin", "cos": "cos", "tan": "tan", "asin": "asin", "acos": "acos", "atan": "atan",
    "sinh": "sinh", "cosh": "cosh", "tanh": "tanh", "asinh": "asinh", "acosh": "acosh",
    "atanh": "atanh", "gamma": "gamma", "erf": "erf", "erfc": "erfc", "gammaln": "log_gamma",
    "lgamma": "log_gamma", "log1p": "log1p", "expm1": "expm1", "isnan": "isnan",
    "isinf": "isinf", "isfinite": "isfinite", "factorial": "factorial", "isprime": "isprime",
}
BOOL_RESULT = {"isnan", "isinf", "isfinite", "isprime"}

STATEMENT_BUILTINS = {
    "disp", "display", "fprintf", "printf", "puts", "fputs", "fdisp", "error", "warning", "tic",
    "rng", "format", "fflush", "assert", "input", "keyboard", "beep", "fclose", "frewind",
    "dlmwrite", "csvwrite", "save", "delete",
}


def _ex(code, t, prec=10):
    from .translator import Ex
    return Ex(code, t, prec)


def is_statement_builtin(self, name: str) -> bool:
    from .translator import NOOP_FUNCS
    return name in STATEMENT_BUILTINS or name in NOOP_FUNCS or name in ("toc", "rand", "randn")


def _is_str(node) -> bool:
    return isinstance(node, A.Str)


def _printf_args(self, args: list) -> str:
    items = []
    for a in self.expand_args(args):
        c = self.cs_list(a)
        if c is not None:
            ce = self.expr(c)
            if not ce.t.known:
                return "?"
            if ce.t.base != "cell":
                raise TranslateError("{:} of a value that is not a cell array")
            items.append(f"oarg({ce.code})")
            continue
        ex = self.expr(a)
        if not ex.t.known:
            return "?"
        if ex.t.base == "bool":
            ex = self.to_num(ex)
        if ex.t.base == "func":
            raise TranslateError("cannot print a function handle")
        if ex.t.base == "struct":
            raise TranslateError("cannot print a struct with printf")
        items.append(f"oarg({ex.code})")
    return "[" + ", ".join(items) + "]"


def _fmt_call(self, fmt_node, args: list) -> str:
    fmt = self.expr(fmt_node)
    if fmt.t.base != "char":
        # printf(x) with a number: print it with %g
        rest = _printf_args(self, [fmt_node] + list(args))
        return f'"%g\\n", {rest}'
    if args:
        return f"{fmt.code}, {_printf_args(self, args)}"
    return fmt.code


from .translator import TranslateError  # noqa: E402  (circular import is safe here)


def statement_builtin(self, name: str, args: list, printed: bool):
    from .translator import NOOP_FUNCS
    if name in ("disp", "fdisp", "display"):
        if name == "fdisp":
            args = args[1:]
        if len(args) != 1:
            raise TranslateError(f"{name} expects one argument")
        ex = self.expr(args[0])
        if not ex.t.known:
            return
        self.flush_pre()
        if name == "display":
            self.emit_show("ans" if not isinstance(args[0], A.Id) else args[0].name, ex)
            return
        if ex.t.base == "func":
            raise TranslateError("cannot display a function handle")
        col = ", col=.true." if ex.t.rank == 1 and ex.t.orient == "col" and ex.t.base != "struct" else ""
        self.emit(f"call disp({ex.code}{col})")
        return
    if name in ("fprintf", "printf", "fputs", "puts"):
        unit = ""
        if name in ("fprintf", "fputs") and args:
            first = args[0]
            if isinstance(first, A.Id) and first.name in ("stdout", "stderr") \
                    and self.lookup_var(first.name)[0] is None:
                fid = "1" if first.name == "stdout" else "2"
                args = args[1:]
            elif isinstance(first, A.Str):
                fid = "1"
            else:
                fx = self.expr(first)
                if not fx.t.known:
                    return
                if fx.t.base == "char":
                    fid = "1"
                else:
                    fid = self.to_int(fx).code
                    args = args[1:]
            if fid != "1":
                unit = f", fid={fid}"
        if not args:
            return
        if name in ("puts", "fputs"):
            ex = self.expr(args[0])
            self.flush_pre()
            self.emit(f"call fputs({ex.code}{unit})")
            return
        code = _fmt_call(self, args[0], args[1:])
        if "?" in code and self.mode != "emit":
            return
        self.flush_pre()
        self.emit(f"call fprintf({code}{unit})")
        return
    if name == "error":
        if not args:
            raise TranslateError("error() needs a message")
        a = list(args)
        if len(a) > 1 and _is_str(a[0]) and ":" in a[0].value and " " not in a[0].value \
                and _is_str(a[1]):
            a = a[1:]            # error(identifier, fmt, ...)
        if len(a) == 1:
            ex = self.expr(a[0])
            self.flush_pre()
            self.emit(f"call error_stop({ex.code})")
        else:
            code = _fmt_call(self, a[0], a[1:])
            self.flush_pre()
            self.emit(f"call error_stop(sprintf({code}))")
        return
    if name == "warning":
        if args and _is_str(args[0]) and args[0].value in ("off", "on", "query", "error"):
            self.emit(f"! warning('{args[0].value}', ...) ignored")
            return
        a = list(args)
        if len(a) > 1 and _is_str(a[0]) and ":" in a[0].value and " " not in a[0].value:
            a = a[1:]
        if len(a) == 1:
            ex = self.expr(a[0])
            self.emit(f"call warning({ex.code})")
        elif a:
            self.emit(f"call warning(sprintf({_fmt_call(self, a[0], a[1:])}))")
        return
    if name == "tic":
        self.emit("call tic()")
        return
    if name == "toc":
        self.emit("call toc_print()")
        return
    if name in ("rng", "rand", "randn"):
        if name == "rng":
            if not args:
                return
            a0 = args[0]
            if _is_str(a0):
                if a0.value in ("default",):
                    self.emit("call rng(0)")
                else:
                    self.emit(f"! rng('{a0.value}') ignored")
                return
            ex = self.expr(a0)
            self.emit(f"call rng({self.to_int(ex).code})")
            self.uses_rng = True
            return
        # rand('seed', x), randn('state', x)
        if len(args) == 2 and _is_str(args[0]):
            ex = self.expr(args[1])
            self.emit(f"call rng({self.to_int(ex).code})")
            return
        if not args:
            return
        raise TranslateError(f"{name}(...) used as a statement")
    if name == "format":
        arg = args[0].value.lower() if args and _is_str(args[0]) else "short"
        if arg in ("long", "short"):
            self.emit(f"call format_{arg}()")
        return
    if name == "assert":
        if len(args) == 1:
            c = self.cond(args[0])
            self.flush_pre()
            self.emit(f'if (.not. ({c})) call error_stop("assert failed")')
            return
        if len(args) >= 2 and not _is_str(args[1]):
            # assert(observed, expected [, tol])
            o = self.expr(args[0])
            ex = self.expr(args[1])
            tol = self.to_real(self.expr(args[2])).code if len(args) > 2 else "0.0_dp"
            l, r = self.coerce_pair(o, ex)
            lr, rr = self.to_real(l), self.to_real(r)
            diff = f"abs({lr.code} - ({rr.code}))"
            red = f"maxval({diff})" if (lr.t.rank or rr.t.rank) else diff
            self.flush_pre()
            self.emit(f'if ({red} > abs({tol})) call error_stop("assert failed")')
            return
        c = self.cond(args[0])
        msg = self.expr(args[1])
        self.emit(f"if (.not. ({c})) call error_stop({msg.code})")
        return
    if name in ("input", "keyboard"):
        raise TranslateError(f"{name} (interactive input) is not supported")
    if name == "fflush":
        self.emit("flush(output_unit)")
        return
    if name in ("fclose", "frewind"):
        if not args:
            raise TranslateError(f"{name} needs a file id")
        if name == "fclose" and _is_str(args[0]) and args[0].value == "all":
            self.emit("call fclose_all()")
            return
        fid = self.to_int(self.expr(args[0]))
        self.flush_pre()
        self.emit(f"call {name}({fid.code})")
        return
    if name in ("dlmwrite", "csvwrite"):
        if len(args) < 2:
            raise TranslateError(f"{name} needs a file name and a matrix")
        fname = self.expr(args[0])
        x = self.expr(args[1])
        if not (fname.t.known and x.t.known):
            return
        x = self.to_real(self.to_num(x))
        code = f"col_mat({x.code})" if x.t.rank == 1 and x.t.orient == "col" else x.code
        if x.t.rank == 0:
            code = f"[{x.code}]"
        extra = ""
        if name == "dlmwrite" and len(args) > 2:
            if not _is_str(args[2]) or len(args) > 3:
                raise TranslateError("dlmwrite is supported with a delimiter argument only")
            from .translator import fortran_string
            extra = f", {fortran_string(args[2].value)}"
        self.flush_pre()
        self.emit(f"call {name}({fname.code}, {code}{extra})")
        return
    if name == "save":
        if not all(_is_str(a) for a in args):
            raise TranslateError("save needs literal arguments")
        self.save_statement([a.value for a in args])
        return
    if name == "delete":
        f = self.expr(args[0])
        self.flush_pre()
        self.emit(f"call delete_file({f.code})")
        return
    if name in NOOP_FUNCS:
        self.emit(f"! {name}(...) omitted")
        return
    raise TranslateError(f"unsupported statement function {name}")


# ---------------------------------------------------------------- helpers
def _dims_from_args(self, args: list):
    """Interpret the size arguments of zeros/ones/rand/...

    Returns (rank, orient, [dim codes])."""
    args = [a for a in args if not (_is_str(a))]
    if not args:
        return 0, "", []
    if len(args) == 1:
        a = args[0]
        if isinstance(a, A.Index) and isinstance(a.base, A.Id) and a.base.name == "size" \
                and len(a.args) == 1:
            ex = self.expr(a.args[0])
            t = ex.t
            if t.rank == 0:
                return 0, "", []
            if t.rank == 1:
                return 1, t.orient, [f"size({ex.code})"]
            return 2, "", [f"size({ex.code}, 1)", f"size({ex.code}, 2)"]
        if isinstance(a, A.Matrix) and len(a.rows) == 1 and len(a.rows[0]) == 2:
            args = a.rows[0]
        else:
            ex = self.expr(a)
            if ex.t.rank == 1:
                return 2, "", [f"{self.to_int(ex).code}(1)", f"{self.to_int(ex).code}(2)"]
            if isinstance(a, A.Num) and a.text == "1":
                return 0, "", []
            n = self.to_int(ex).code
            return 2, "", [n, n]
    m, n = args[0], args[1]

    def one(x):
        return isinstance(x, A.Num) and x.text == "1"
    mc = self.to_int(self.expr(m)).code
    nc = self.to_int(self.expr(n)).code
    if one(m) and one(n):
        return 0, "", []
    if one(m):
        return 1, "row", [nc]
    if one(n):
        return 1, "col", [mc]
    return 2, "", [mc, nc]


def _array_ctor(self, fn: str, args: list, base: str, scalar_code: str):
    rank, orient, dims = _dims_from_args(self, args)
    if rank == 0:
        return _ex(scalar_code, T(base))
    t = T(base, rank, orient if rank == 1 else "")
    return _ex(f"{fn}({', '.join(dims)})", t)


def _reduce_dim(self, args: list, k: int = 1):
    """Literal dimension argument of sum(x, dim) etc."""
    if len(args) > k:
        d = args[k]
        if isinstance(d, A.Num):
            return int(d.text)
        if _is_str(d):
            return None
        raise TranslateError("the dimension argument must be a literal 1 or 2")
    return None


def _columnwise(self, ex, dim, fn_scalar, result_base, dim_call=None):
    """Reduction pattern for sum/prod/any/all/max/min."""
    t = ex.t
    if t.rank == 0:
        return ex
    if t.rank == 1:
        if dim is None or (dim == 2) == (t.orient == "row"):
            return _ex(fn_scalar(ex.code), T(result_base))
        return _ex(ex.code, T(result_base, 1, t.orient))
    d = dim or 1
    code = (dim_call or (lambda c, d_: fn_scalar(c)[:-1] + f", {d_})"))(ex.code, d)
    return _ex(code, T(result_base, 1, "row" if d == 1 else "col"))



# library functions that accept complex arguments
COMPLEX_OK = {
    "abs", "sum", "prod", "mean", "cumsum", "cumprod", "numel", "length", "size", "isempty",
    "rows", "columns", "num2str", "reshape", "fliplr", "flipud", "flip", "circshift", "find",
    "any", "all", "nnz", "norm", "det", "inv", "trace", "dot", "double", "single", "isscalar",
    "isvector", "ismatrix", "isrow", "iscolumn", "isnumeric", "ischar", "islogical", "isfloat",
    "isa", "max", "min", "sort",
}

# intrinsics that accept complex arguments
COMPLEX_ELEMENTAL = {"sqrt", "exp", "log", "sin", "cos", "tan", "asin", "acos", "atan", "sinh",
                     "cosh", "tanh", "asinh", "acosh", "atanh"}


def _neg_const(node) -> bool:
    return isinstance(node, A.UnOp) and node.op == "-" and isinstance(node.operand, A.Num) \
        and not node.operand.is_imag and float(node.operand.text.replace("d", "e")) > 0


def _complex_builtin(self, name, args):
    """Functions specific to complex numbers; None when ``name`` is not one."""
    from .translator import P_MUL, Ex, paren, unknown, complex_literal
    if name not in ("real", "imag", "conj", "angle", "arg", "complex", "iscomplex", "roots",
                    "fft", "ifft", "isreal"):
        return None
    if name == "complex" and len(args) == 2:
        a, b = (self.to_real(self.to_num(self.expr(x))) for x in args)
        t = a.t if a.t.rank >= b.t.rank else b.t
        return Ex(f"cmplx({a.code}, {b.code}, kind=dp)", T("complex", t.rank, t.orient))
    exs = [self.expr(a) for a in args]
    if any(not x.t.known for x in exs):
        return unknown()
    x = self.to_num(exs[0])
    t = x.t
    rt = T("real", t.rank, t.orient)
    cplx = t.base == "complex"
    if name == "iscomplex":
        return Ex(".true." if cplx else ".false.", BOOL)
    if name == "isreal":
        if not cplx:
            return Ex(".true." if t.base in ("int", "real", "bool", "char") else ".false.", BOOL)
        # Octave narrows complex values whose imaginary parts are zero
        code = f"aimag({x.code}) == 0.0_dp"
        return Ex(code if t.rank == 0 else f"all({code})", BOOL)
    if name == "real":
        return Ex(f"real({x.code})", rt) if cplx else x
    if name == "imag":
        if cplx:
            return Ex(f"aimag({x.code})", rt)
        return Ex("0.0_dp" if t.rank == 0 else f"0.0_dp * {paren(self.to_real(x), P_MUL)}", rt)
    if name == "conj":
        return Ex(f"conjg({x.code})", t) if cplx else x
    if name in ("angle", "arg"):
        if cplx:
            return Ex(f"atan2(aimag({x.code}), real({x.code}))", rt)
        xr = self.to_real(x)
        return Ex(f"atan2(0.0_dp, {xr.code})", rt)
    if name == "roots":
        xr = self.to_real(x) if not cplx else x
        if cplx:
            raise TranslateError("roots of a polynomial with complex coefficients is not supported")
        return Ex(f"roots({xr.code})", T("complex", 1, "col"))
    if name in ("fft", "ifft"):
        if len(args) > 1:
            raise TranslateError(f"{name} with a length argument is not supported")
        xc = self.to_complex(x)
        if t.rank == 2:
            raise TranslateError(f"{name} of a matrix is not supported")
        return Ex(f"{name}({xc.code})", T("complex", 1, t.orient or "row"))
    return None


def _io_builtin(self, name, args):
    """File input/output functions used as values; None when ``name`` is not one."""
    from .translator import Ex, unknown, fortran_string
    if name == "class" and len(args) == 1:
        flag = self.is_line_var(args[0])
        if flag is not None:
            return Ex(f'trim(merge("char  ", "double", {flag}))', CHAR)
        x = self.expr(args[0])
        if not x.t.known:
            return unknown()
        cls = {"int": "double", "real": "double", "complex": "double", "bool": "logical",
               "char": "char", "cell": "cell", "struct": "struct", "func": "function_handle",
               "empty": "double"}[x.t.base]
        return Ex(fortran_string(cls), CHAR)
    if name not in ("fopen", "fclose", "feof", "fscanf", "sscanf", "load", "dlmread", "csvread",
                    "exist", "fileread", "fgetl", "fgets", "ischar", "isnumeric"):
        return None
    if name in ("ischar", "isnumeric") and len(args) == 1:
        flag = self.is_line_var(args[0])
        if flag is None:
            return None
        return Ex(flag if name == "ischar" else f".not. {flag}", BOOL, 10 if name == "ischar" else 3)
    if name in ("ischar", "isnumeric"):
        return None
    if name == "exist":
        a = args[0]
        kind = args[1].value if len(args) > 1 and _is_str(args[1]) else ""
        if _is_str(a) and kind in ("", "var"):
            if self.lookup_var(a.value)[0] is not None:
                return Ex("1", INT)
            if kind == "var":
                return Ex("0", INT)
            if a.value in self.functions:
                return Ex("2", INT)
        if kind == "builtin":
            return Ex("5", INT)
        x = self.expr(a)
        if not x.t.known:
            return unknown()
        return Ex(f"exist_file({x.code})", INT)
    exs = [self.expr(a) for a in args]
    if any(not x.t.known for x in exs):
        return unknown()
    if name == "fopen":
        if not exs or exs[0].t.base != "char":
            raise TranslateError("fopen needs a file name")
        mode = f", {exs[1].code}" if len(exs) > 1 else ""
        if len(exs) > 2:
            raise TranslateError("fopen with an architecture or encoding is not supported")
        return Ex(f"fopen({exs[0].code}{mode})", INT)
    if name == "fclose":
        if _is_str(args[0]) and args[0].value == "all":
            self.pre.append("call fclose_all()")
        else:
            self.pre.append(f"call fclose({self.to_int(exs[0]).code})")
        return Ex("0", INT)
    if name == "feof":
        return Ex(f"feof({self.to_int(exs[0]).code})", BOOL)
    if name in ("fgetl", "fgets"):
        # used inside an expression: the end-of-file flag goes to a temporary
        flag = self.temp_for(BOOL)
        return Ex(f"{name}({self.to_int(exs[0]).code}, {flag})", CHAR)
    if name == "fileread":
        return Ex(f"fileread({exs[0].code})", CHAR)
    if name in ("fscanf", "sscanf"):
        if len(exs) < 2 or exs[1].t.base != "char":
            raise TranslateError(f"{name} needs a format string")
        if _is_str(args[1]) and any(c in args[1].value for c in ("%s", "%c", "%[")):
            raise TranslateError(f"{name}: only numeric conversions are supported")
        src = self.to_int(exs[0]).code if name == "fscanf" else exs[0].code
        call = f"{name}({src}, {exs[1].code}"
        if len(args) == 2:
            return Ex(call + ")", vec("real", "col"))
        size = args[2]
        if isinstance(size, A.Matrix) and len(size.rows) == 1 and len(size.rows[0]) == 2:
            m = self.to_int(self.expr(size.rows[0][0])).code
            nn = size.rows[0][1]
            if isinstance(nn, A.Id) and nn.name in ("Inf", "inf"):
                return Ex(f"fill_matrix({call}), {m})", mat("real"))
            n = self.to_int(self.expr(nn)).code
            return Ex(f"fill_matrix({call}, {m}*{n}), {m}, {n})", mat("real"))
        n = self.expr(size)
        if isinstance(size, A.Id) and size.name in ("Inf", "inf"):
            return Ex(call + ")", vec("real", "col"))
        return Ex(f"{call}, {self.to_int(n).code})", vec("real", "col"))
    if name == "load":
        if _is_str(args[0]) and args[0].value.lower().endswith(".mat"):
            raise TranslateError("loading .mat files is not supported (use a text file)")
        return Ex(f"load_matrix({exs[0].code})", mat("real"))
    if name in ("dlmread", "csvread"):
        if name == "dlmread" and len(exs) > 2:
            raise TranslateError("dlmread with a range or offsets is not supported")
        extra = f", {exs[1].code}" if name == "dlmread" and len(exs) > 1 else ""
        if name == "csvread" and len(exs) > 1:
            raise TranslateError("csvread with offsets is not supported")
        return Ex(f"{name}({exs[0].code}{extra})", mat("real"))
    return None


def _need(exs):
    return all(x.t.known for x in exs)


def builtin(self, name: str, args: list):
    from .translator import P_ADD, P_MUL, P_REL, Ex, paren, unknown, NOOP_FUNCS
    args = self.expand_args(args)
    nargs = len(args)
    node = getattr(self, "_call_node", None)
    agg = self.aggregate_builtin(name, args, node)
    if agg is not None:
        return agg
    cx = _complex_builtin(self, name, args)
    if cx is not None:
        return cx
    io = _io_builtin(self, name, args)
    if io is not None:
        return io
    if name in ("numel", "length", "isempty") and nargs == 1 and isinstance(args[0], A.Id) \
            and args[0].name == "varargin" and self.scope.kind == "func" \
            and self.lookup_var("varargin")[0] is None:
        n = self.scope.varargin_count
        if name == "isempty":
            return _ex(".true." if n == 0 else ".false.", BOOL)
        return _ex(str(n), INT)
    if name == "isempty" and nargs == 1 and isinstance(args[0], A.Id) \
            and args[0].name in self.scope.persistents:
        return _ex(f".not. {self.persistent_flag(args[0].name)}", BOOL, 3)
    if name == "isempty" and nargs == 1 and isinstance(args[0], A.CellIndex):
        # an element of a cell array may be unset: ask the element itself
        x = self.expr(args[0])
        if not x.t.known:
            return unknown()
        return _ex(f"cell_isempty({x.code.rsplit('%', 1)[0]})", BOOL)

    # ---- functions taking handles
    if name in ("fzero", "fminbnd", "integral", "quad", "quadgk", "quadl", "quadv", "fminsearch",
                "fminunc", "arrayfun", "feval", "fsolve"):
        return _handle_builtin(self, name, args)
    if name in NOOP_FUNCS:
        raise TranslateError(f"{name} does not return a value")

    # ---- constructors with size arguments
    if name in ("zeros", "ones"):
        return _array_ctor(self, name, args, "real", "0.0_dp" if name == "zeros" else "1.0_dp")
    if name in ("rand", "randn"):
        if args and _is_str(args[0]):
            raise TranslateError(f"{name}('{args[0].value}', ...) used as a value")
        self.uses_rng = True
        return _array_ctor(self, name, args, "real", f"{name}()")
    if name in ("Inf", "inf", "NaN", "nan", "NA"):
        v = "inf" if name.lower() == "inf" else "nan"
        rank, orient, dims = _dims_from_args(self, args)
        if rank == 0:
            return _ex(v, REAL)
        return _ex(f"filled({v}, {', '.join(dims)})", T("real", rank, orient))
    if name in ("true", "false"):
        v = f".{name}."
        rank, orient, dims = _dims_from_args(self, args)
        if rank == 0:
            return _ex(v, BOOL)
        return _ex(f"filled({v}, {', '.join(dims)})", T("bool", rank, orient))
    if name == "eye":
        rank, orient, dims = _dims_from_args(self, args)
        if rank == 0:
            return _ex("1.0_dp", REAL)
        if rank == 1:
            return _ex(f"eye(1, {dims[0]})", mat("real"))
        return _ex(f"eye({', '.join(dims)})", mat("real"))
    if name == "randi":
        self.uses_rng = True
        if not args:
            raise TranslateError("randi needs an argument")
        lim = args[0]
        if isinstance(lim, A.Matrix) and len(lim.rows) == 1 and len(lim.rows[0]) == 2:
            lo = self.to_int(self.expr(lim.rows[0][0])).code
            hi = self.to_int(self.expr(lim.rows[0][1])).code
        else:
            lo, hi = "1", self.to_int(self.expr(lim)).code
        rank, orient, dims = _dims_from_args(self, args[1:])
        if rank == 0:
            return _ex(f"randi({lo}, {hi})", INT)
        return _ex(f"randi({lo}, {hi}, {', '.join(dims)})", T("int", rank, orient))

    if name == "cat":
        if not args or not isinstance(args[0], A.Num):
            raise TranslateError("cat needs a literal dimension")
        rest = args[1:]
        if args[0].text == "1":
            return self.expr(A.Matrix(rows=[[x] for x in rest]))
        return self.expr(A.Matrix(rows=[rest]))
    if name == "horzcat":
        return self.expr(A.Matrix(rows=[list(args)]))
    if name == "vertcat":
        return self.expr(A.Matrix(rows=[[x] for x in args]))
    ops = {"plus": "+", "minus": "-", "times": ".*", "rdivide": "./", "power": ".^",
           "mtimes": "*", "mrdivide": "/", "mldivide": "\\", "mpower": "^", "eq": "==",
           "ne": "~=", "lt": "<", "le": "<=", "gt": ">", "ge": ">=", "and": "&", "or": "|"}
    if name in ops and nargs == 2:
        return self.expr(A.BinOp(op=ops[name], left=args[0], right=args[1]))
    if name == "not" and nargs == 1:
        return self.expr(A.UnOp(op="!", operand=args[0]))
    if name == "uminus" and nargs == 1:
        return self.expr(A.UnOp(op="-", operand=args[0]))
    if name in ("transpose", "ctranspose"):
        return self.expr(A.Postfix(op="'", operand=args[0]))

    # ---- string functions with non-expression arguments
    if name == "sprintf":
        if not args:
            raise TranslateError("sprintf needs a format")
        code = _fmt_call(self, args[0], args[1:])
        if "?" in code:
            return _ex("?", CHAR)
        return _ex(f"sprintf({code})", CHAR)
    if name == "toc":
        return _ex("toc()", REAL)
    if name == "tic":
        return _ex("tic()", INT)
    if name == "cputime":
        return _ex("cputime()", REAL)
    if name == "now" and nargs == 0:
        return _ex("datenum_now()", REAL)
    if name == "clock" and nargs == 0:
        return _ex("clock_vec()", vec("real", "row"))
    if name == "datevec" and nargs == 1:
        e = self.expr(args[0])
        if not _need([e]):
            return unknown()
        if e.t.rank != 0:
            return _ex(e.code, vec("real", "row"))
        return _ex(f"datevec({self.to_real(e).code})", vec("real", "row"))
    if name == "datestr" and nargs in (1, 2):
        e = self.expr(args[0])
        if not _need([e]):
            return unknown()
        if nargs == 2 and not (isinstance(args[1], A.Num) and float(args[1].text) == 0):
            raise TranslateError("datestr: only format 0 is supported")
        code = self.to_real(e).code
        if e.t.rank == 0:
            code = f"datevec({code})"
        return _ex(f"datestr({code})", CHAR)
    if name == "version" and nargs == 0:
        return _ex('"6.2.0"', CHAR)
    if name == "nargin" or name == "nargout":
        raise TranslateError(f"{name} used outside a function")
    if name == "linspace":
        exs = [self.expr(a) for a in args]
        if not _need(exs):
            return unknown()
        a, b = self.to_real(exs[0]).code, self.to_real(exs[1]).code
        n = self.to_int(exs[2]).code if nargs > 2 else "100"
        return _ex(f"linspace({a}, {b}, {n})", vec("real"))
    if name == "logspace":
        exs = [self.expr(a) for a in args]
        a, b = self.to_real(exs[0]).code, self.to_real(exs[1]).code
        n = self.to_int(exs[2]).code if nargs > 2 else "50"
        return _ex(f"logspace({a}, {b}, {n})", vec("real"))
    if name == "colon":
        return self.expr(A.Range(start=args[0], step=args[1] if nargs == 3 else None,
                                 stop=args[-1]))

    # whole-array reductions of A(:)
    if name in ("sum", "prod", "any", "all", "max", "min", "nnz", "numel") and nargs == 1:
        flat = _flat_matrix(self, args[0])
        if flat is not None:
            if not flat.t.known:
                return unknown()
            return _whole_reduce(self, name, flat)

    exs = [self.expr(a) for a in args]
    if not _need(exs):
        return unknown()

    if any(x.t.base == "complex" for x in exs) and name not in ELEMENTAL_REAL \
            and name not in COMPLEX_OK:
        raise TranslateError(f"{name} of a complex value is not supported "
                             "(use real(), imag() or abs() first)")

    # ---- element-wise math
    if name in ELEMENTAL_REAL:
        if nargs != 1:
            raise TranslateError(f"{name} expects one argument")
        if exs[0].t.base == "complex" or (name in ("sqrt", "log") and _neg_const(args[0])):
            # sqrt(-4) is 2i in Octave
            xc = self.to_complex(self.to_num(exs[0]))
            if name in COMPLEX_ELEMENTAL:
                return _ex(f"{name}({xc.code})", xc.t)
            if name in ("log10", "log2"):
                b = "10.0_dp" if name == "log10" else "2.0_dp"
                return _ex(f"log({xc.code})/log({b})", xc.t, P_MUL)
            if name in ("isnan", "isinf", "isfinite"):
                fn = {"isnan": "isnan", "isinf": "isinf", "isfinite": "isfinite"}[name]
                code = f"{fn}(real({xc.code})) .or. {fn}(aimag({xc.code}))"
                if name == "isfinite":
                    code = f"{fn}(real({xc.code})) .and. {fn}(aimag({xc.code}))"
                return _ex(code, T("bool", xc.t.rank, xc.t.orient), 2)
            raise TranslateError(f"{name} of a complex value is not supported")
        x = self.to_real(self.to_num(exs[0]))
        fn = ELEMENTAL_REAL[name]
        base = "bool" if name in BOOL_RESULT else "real"
        if name == "isprime":
            x = self.to_int(self.to_num(exs[0]))
        if name in ("isnan", "isinf") and exs[0].t.base in ("int", "bool"):
            return _ex(".false." if exs[0].t.rank == 0 else f"filled(.false., size({exs[0].code}))",
                       T("bool", exs[0].t.rank, exs[0].t.orient))
        if name == "log2":
            return _ex(f"log({x.code})/log(2.0_dp)", T(base, x.t.rank, x.t.orient), P_MUL)
        return _ex(f"{fn}({x.code})", T(base, x.t.rank, x.t.orient))
    if name == "abs":
        x = self.to_num(exs[0])
        if x.t.base == "complex":
            return _ex(f"abs({x.code})", T("real", x.t.rank, x.t.orient))
        return _ex(f"abs({x.code})", x.t)
    if name == "sign":
        x = self.to_num(exs[0])
        return _ex(f"signum({x.code})", x.t)
    if name in ("floor", "ceil"):
        x = self.to_num(exs[0])
        if x.t.base == "int":
            return x
        fn = "floor" if name == "floor" else "ceiling"
        ex = _ex(f"{fn}({x.code})", T("int", x.t.rank, x.t.orient))
        # where a real is needed, round in real arithmetic (no 32-bit overflow)
        ex.as_real = f"{name}_r({x.code})"
        return ex
    if name in ("round", "fix"):
        x = self.to_num(exs[0])
        if x.t.base == "int":
            return x
        if nargs > 1:
            raise TranslateError(f"{name} with a digits argument is not supported")
        fn = "anint" if name == "round" else "aint"
        return _ex(f"{fn}({x.code})", x.t)
    if name in ("mod", "rem"):
        a, b = self.coerce_pair(exs[0], exs[1])
        fn = "modulo" if name == "mod" else "mod"
        if a.t.rank and b.t.rank and a.t.orient != b.t.orient:
            a, b, _ = self.broadcast(a, b, "+")
        t = a.t if a.t.rank >= b.t.rank else b.t
        return _ex(f"{fn}({a.code}, {b.code})", T(a.t.base, t.rank, t.orient))
    if name in ("atan2", "hypot"):
        a, b = self.to_real(self.to_num(exs[0])), self.to_real(self.to_num(exs[1]))
        t = a.t if a.t.rank >= b.t.rank else b.t
        return _ex(f"{name}({a.code}, {b.code})", T("real", t.rank, t.orient))
    if name == "nthroot":
        a, b = self.to_real(exs[0]), self.to_real(exs[1])
        return _ex(f"nthroot({a.code}, {b.code})", T("real", a.t.rank, a.t.orient))
    if name in ("gcd", "lcm"):
        a, b = self.to_int(exs[0]), self.to_int(exs[1])
        t = a.t if a.t.rank >= b.t.rank else b.t
        return _ex(f"{name}({a.code}, {b.code})", T("int", t.rank, t.orient))
    if name == "nchoosek":
        a, b = self.to_int(exs[0]), self.to_int(exs[1])
        if a.t.rank:
            raise TranslateError("nchoosek of a vector is not supported")
        return _ex(f"nchoosek({a.code}, {b.code})", REAL)
    if name == "primes":
        return _ex(f"primes({self.to_int(exs[0]).code})", vec("int"))
    if name in ("deg2rad", "rad2deg"):
        x = self.to_real(exs[0])
        f = "(pi/180.0_dp)" if name == "deg2rad" else "(180.0_dp/pi)"
        return _ex(f"{paren(x, P_MUL)} * {f}", x.t, P_MUL)
    if name in ("double", "single"):
        x = exs[0]
        if x.t.base == "bool":
            return self.to_real(x)
        if x.t.base == "char":
            return self.to_real(self.to_num(x))
        return x
    if name == "logical":
        return self.to_bool(exs[0])
    if name in ("int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64"):
        x = self.to_num(exs[0])
        if x.t.base == "int":
            return x
        return _ex(f"nint({x.code})", T("int", x.t.rank, x.t.orient))
    if name == "char":
        if exs[0].t.base == "char" and nargs == 1:
            return exs[0]
        x = self.to_int(self.to_num(exs[0]))
        if x.t.rank == 1 and nargs == 1:
            return _ex(f"codes_to_char({x.code})", CHAR)
        if x.t.rank:
            raise TranslateError("char of a matrix (a character matrix) is not supported")
        from .types import CHAR1
        return _ex(f"achar({x.code})", CHAR1)
    if name in ("max", "min", "sort") and any(x.t.base == "complex" for x in exs):
        raise TranslateError(f"{name} of complex values is not supported")
    if name in ("max", "min"):
        return _maxmin(self, name, args, exs)[0]
    if name in ("sum", "prod"):
        x = exs[0]
        dim = _reduce_dim(self, args)
        if x.t.base == "bool":
            if name == "sum":
                return _columnwise(self, x, dim, lambda c: f"count({c})", "int",
                                   lambda c, d: f"count({c}, {d})")
            x = self.to_num(x)
        fn = "sum" if name == "sum" else "product"
        return _columnwise(self, x, dim, lambda c: f"{fn}({c})", x.t.base,
                           lambda c, d: f"{fn}({c}, {d})")
    if name in ("any", "all"):
        x = self.to_bool(exs[0])
        dim = _reduce_dim(self, args)
        return _columnwise(self, x, dim, lambda c: f"{name}({c})", "bool",
                           lambda c, d: f"{name}({c}, {d})")
    if name == "nnz":
        x = self.to_bool(exs[0])
        return _ex(f"count({x.code})", INT)
    if name == "mean" and exs[0].t.base == "complex":
        x = exs[0]
        dim = _reduce_dim(self, args, 1)
        if x.t.rank == 0:
            return x
        if x.t.rank == 1:
            return _ex(f"sum({x.code}) / size({x.code})", COMPLEX, P_MUL)
        d = dim or 1
        return _ex(f"sum({x.code}, {d}) / size({x.code}, {d})",
                   T("complex", 1, "row" if d == 1 else "col"), P_MUL)
    if name in ("mean", "median", "mode", "std", "var", "skewness", "kurtosis"):
        x = self.to_real(self.to_num(exs[0]))
        dim = None
        extra = ""
        if name in ("std", "var"):
            if nargs > 1:
                w = exs[1]
                if not (isinstance(args[1], A.Matrix) and not args[1].rows):
                    extra = f", {self.to_int(w).code}"
            dim = _reduce_dim(self, args, 2)
        else:
            dim = _reduce_dim(self, args, 1)
        t = x.t
        if t.rank == 0:
            if name in ("std", "var"):
                return _ex("0.0_dp", REAL)
            return x
        if t.rank == 1:
            if dim is None or (dim == 2) == (t.orient == "row"):
                return _ex(f"{name}({x.code}{extra})", REAL)
            return x
        d = dim or 1
        return _ex(f"{name}({x.code}{extra}, dim={d})", T("real", 1, "row" if d == 1 else "col"))
    if name in ("cumsum", "cumprod") and exs[0].t.base == "complex":
        if exs[0].t.rank != 1:
            raise TranslateError(f"{name} of a complex matrix is not supported")
        return _ex(f"{name}({exs[0].code})", exs[0].t)
    if name in ("cumsum", "cumprod"):
        x = self.to_num(exs[0])
        if x.t.rank == 0:
            return x
        if nargs > 1:
            raise TranslateError(f"{name} with a dimension argument is not supported")
        return _ex(f"{name}({x.code})", x.t)
    if name in ("cummax", "cummin"):
        x = self.to_real(self.to_num(exs[0]))
        return _ex(f"{name}({x.code})", x.t)
    if name in ("quantile", "prctile"):
        x = self.to_real(self.to_num(exs[0]))
        p = self.to_real(self.to_num(exs[1]))
        if x.t.rank != 1:
            raise TranslateError(f"{name} is supported for vectors only")
        return _ex(f"{name}({x.code}, {p.code})", p.t)
    if name in ("corr", "corrcoef", "cov"):
        if nargs != 2:
            raise TranslateError(f"{name} is supported with two vector arguments only")
        x, y = self.to_real(exs[0]), self.to_real(exs[1])
        if name == "corrcoef":
            return _ex(f"corrcoef({x.code}, {y.code})", mat("real"))
        return _ex(f"{name}({x.code}, {y.code})", REAL)
    if name in ("numel",):
        x = exs[0]
        if x.t.base == "char":
            return _ex(f"len({x.code})", INT)
        if x.t.rank == 0:
            return _ex("1", INT)
        return _ex(f"size({x.code})", INT)
    if name == "length":
        x = exs[0]
        if x.t.base == "char":
            return _ex(f"len({x.code})", INT)
        if x.t.rank == 0:
            return _ex("1", INT)
        if x.t.rank == 1:
            return _ex(f"size({x.code})", INT)
        return _ex(f"merge(maxval(shape({x.code})), 0, size({x.code}) > 0)", INT)
    if name in ("rows", "columns"):
        x = exs[0]
        d = 1 if name == "rows" else 2
        return _size_dim(self, x, d)
    if name == "size":
        x = exs[0]
        if nargs == 2:
            if isinstance(args[1], A.Num):
                return _size_dim(self, x, int(args[1].text))
            d = self.to_int(exs[1]).code
            if x.t.rank == 2:
                return _ex(f"size({x.code}, {d})", INT)
            return _ex(f"size_dim({_size_vec(self, x)}, {d})", INT)
        return _ex(_size_vec(self, x), vec("int"))
    if name == "isempty":
        x = exs[0]
        if x.t.base == "empty":
            return _ex(".true.", BOOL)
        if x.t.base == "char":
            return _ex(f"len({x.code}) == 0", BOOL, P_REL)
        if x.t.rank == 0:
            return _ex(".false.", BOOL)
        return _ex(f"size({x.code}) == 0", BOOL, P_REL)
    if name in ("isscalar", "isvector", "ismatrix", "isrow", "iscolumn", "ischar", "isnumeric",
                "isreal", "islogical", "isfloat", "isa", "is_function_handle", "iscell",
                "isstruct", "isinteger"):
        x = exs[0]
        t = x.t
        val = {
            "isscalar": t.rank == 0 and t.base != "char",
            "isvector": t.rank == 1 or t.base == "char",
            "ismatrix": True,
            "isrow": (t.rank == 1 and t.orient == "row") or t.base == "char" or t.rank == 0,
            "iscolumn": (t.rank == 1 and t.orient == "col") or t.rank == 0,
            "ischar": t.base == "char",
            "isnumeric": t.base in ("int", "real"),
            "isreal": t.base in ("int", "real", "bool", "char"),
            "islogical": t.base == "bool",
            "isfloat": t.base in ("int", "real"),
            "isinteger": False,
            "isa": True,
            "is_function_handle": t.base == "func",
            "iscell": False,
            "isstruct": False,
        }[name]
        if name == "isscalar" and t.rank > 0:
            return _ex(f"size({x.code}) == 1", BOOL, P_REL)
        return _ex(".true." if val else ".false.", BOOL)
    if name == "isequal":
        a, b = exs[0], exs[1]
        if a.t.base == "char" or b.t.base == "char":
            return _ex(f"strcmp({a.code}, {b.code})", BOOL)
        if a.t.rank == 0 and b.t.rank == 0:
            return self.compare("==", a, b)
        a, b = self.to_real(self.to_num(a)), self.to_real(self.to_num(b))
        if a.t.rank != b.t.rank:
            return _ex(".false.", BOOL)
        return _ex(f"isequal({a.code}, {b.code})", BOOL)
    if name == "dot":
        a, b = self.coerce_pair(exs[0], exs[1])
        return _ex(f"dot_product({a.code}, {b.code})", T(a.t.base))
    if name == "cross":
        a, b = self.to_real(exs[0]), self.to_real(exs[1])
        return _ex(f"cross({a.code}, {b.code})", a.t)
    if name == "kron":
        a, b = self.to_real(exs[0]), self.to_real(exs[1])
        return _ex(f"kron({self.as_matrix(a)}, {self.as_matrix(b)})", mat("real"))
    if name == "norm" and exs[0].t.base == "complex":
        if nargs > 1 or exs[0].t.rank == 2:
            raise TranslateError("only the 2-norm of a complex vector is supported")
        return _ex(f"sqrt(sum(abs({exs[0].code})**2))", REAL)
    if name == "norm":
        x = self.to_real(self.to_num(exs[0]))
        p = args[1] if nargs > 1 else None
        if x.t.rank <= 1:
            if p is None or (isinstance(p, A.Num) and p.text == "2"):
                return _ex(f"norm2({x.code})" if x.t.rank else f"abs({x.code})", REAL)
            if isinstance(p, A.Num) and p.text == "1":
                return _ex(f"sum(abs({x.code}))", REAL)
            if isinstance(p, A.Id) and p.name in ("Inf", "inf") or _is_str(p) and p.value == "inf":
                return _ex(f"maxval(abs({x.code}))", REAL)
            if _is_str(p) and p.value == "fro":
                return _ex(f"norm2({x.code})", REAL)
            pe = self.to_real(exs[1])
            return _ex(f"sum(abs({x.code})**{pe.code})**(1.0_dp/{pe.code})", REAL)
        if p is None or (isinstance(p, A.Num) and p.text == "2"):
            return _ex(f"norm_mat({x.code})", REAL)
        if _is_str(p) and p.value == "fro":
            return _ex(f"norm2({x.code})", REAL)
        if isinstance(p, A.Num) and p.text == "1":
            return _ex(f"maxval(sum(abs({x.code}), 1))", REAL)
        if isinstance(p, A.Id) and p.name in ("Inf", "inf"):
            return _ex(f"maxval(sum(abs({x.code}), 2))", REAL)
        raise TranslateError("unsupported matrix norm")
    if name in ("det", "inv", "trace") and exs[0].t.base == "complex":
        x = exs[0]
        if x.t.rank != 2:
            raise TranslateError(f"{name} of a complex scalar or vector")
        return _ex(f"{name}({x.code})", mat("complex") if name == "inv" else COMPLEX)
    if name in ("det", "inv", "trace", "chol", "matrix_rank", "rank", "cond", "pinv", "expm"):
        x = self.to_real(self.to_num(exs[0]))
        if x.t.rank == 0:
            return {"det": x, "trace": x, "inv": _ex(f"1.0_dp / {paren(x, P_MUL + 1)}", REAL, P_MUL)}.get(
                name, x)
        if x.t.rank != 2:
            raise TranslateError(f"{name} of a vector")
        if name in ("pinv", "expm"):
            raise TranslateError(f"{name} is not supported")
        fn = "matrix_rank" if name == "rank" else name
        t = mat("real") if name in ("inv", "chol") else (INT if fn == "matrix_rank" else REAL)
        return _ex(f"{fn}({x.code})", t)
    if name == "eig":
        x = self.to_real(self.to_num(exs[0]))
        return _ex(f"eig({x.code})", vec("real", "col"))
    if name == "svd":
        x = self.to_real(self.to_num(exs[0]))
        return _ex(f"svd({x.code})", vec("real", "col"))
    if name == "diag":
        x = self.to_num(exs[0])
        k = f", {self.to_int(exs[1]).code}" if nargs > 1 else ""
        if x.t.rank == 1:
            return _ex(f"diag({self.to_real(x).code}{k})", mat("real"))
        if x.t.rank == 2:
            return _ex(f"diag({self.to_real(x).code}{k})", vec("real", "col"))
        if k:
            return _ex(f"diag([{self.to_real(x).code}]{k})", mat("real"))
        return x
    if name == "magic" and nargs == 1:
        return _ex(f"magic({self.to_int(exs[0]).code})", mat("real"))
    if name in ("bitget", "bitand", "bitor", "bitxor", "bitshift") and nargs == 2:
        a, b = (self.to_num(e) for e in exs[:2])
        if "complex" in (a.t.base, b.t.base):
            raise TranslateError(f"{name} of complex values")
        ia, ib = (f"int({e.code}, int64)" for e in (a, b))
        rank = max(a.t.rank, b.t.rank)
        rt = a.t if a.t.rank == rank else b.t
        if name == "bitget":
            # Octave's bitget returns a logical array
            return _ex(f"btest({ia}, int({b.code}) - 1)", T("bool", rank, rt.orient))
        op = {"bitand": "iand", "bitor": "ior", "bitxor": "ieor", "bitshift": "ishft"}[name]
        if name == "bitshift":
            ib = f"int({b.code})"
        return _ex(f"real({op}({ia}, {ib}), dp)", T("real", rank, rt.orient))
    if name in ("triu", "tril"):
        x = self.to_real(self.to_num(exs[0]))
        k = f", {self.to_int(exs[1]).code}" if nargs > 1 else ""
        return _ex(f"{name}({x.code}{k})", mat("real"))
    if name in ("fliplr", "flipud", "flip"):
        x = exs[0]
        if x.t.base == "char":
            return _ex(f"reverse_str({x.code})", CHAR)
        if x.t.rank == 0:
            return x
        if x.t.rank == 1:
            if name == "flip" or (name == "fliplr") == (x.t.orient == "row"):
                if x.code.isidentifier():
                    return _ex(f"{x.code}(size({x.code}):1:-1)", x.t)
                return _ex(f"flip({x.code})", x.t)
            return x
        fn = "flipud" if name in ("flipud", "flip") else "fliplr"
        return _ex(f"{fn}({x.code})", x.t)
    if name == "circshift":
        x = exs[0]
        k = self.to_int(exs[1])
        if x.t.rank == 1:
            return _ex(f"cshift({x.code}, -({k.code}))", x.t)
        d = _reduce_dim(self, args, 2) or 1
        return _ex(f"cshift({x.code}, -({k.code}), {d})", x.t)
    if name == "reshape":
        x = self.to_num(exs[0])
        if nargs == 2:
            a = args[1]
            if isinstance(a, A.Matrix) and len(a.rows) == 1 and len(a.rows[0]) == 2:
                dims = a.rows[0]
            else:
                raise TranslateError("reshape needs two dimensions")
        else:
            dims = args[1:3]
        src = x.code if x.t.rank else f"[{x.code}]"

        def one(n):
            return isinstance(n, A.Num) and n.text == "1"
        mc = self.to_int(self.expr(dims[0])).code
        nc = self.to_int(self.expr(dims[1])).code
        if one(dims[0]):
            return _ex(f"reshape({src}, [{nc}])", T(x.t.base, 1, "row"))
        if one(dims[1]):
            return _ex(f"reshape({src}, [{mc}])", T(x.t.base, 1, "col"))
        return _ex(f"reshape({src}, [{mc}, {nc}])", mat(x.t.base))
    if name == "repmat":
        x = exs[0]
        rank, orient, dims = _dims_from_args(self, args[1:])
        if x.t.base == "char":
            if rank == 1 and orient == "row":
                return _ex(f"repeat({x.code}, {dims[0]})", CHAR)
            if rank == 0:
                return x
            raise TranslateError("repmat of characters into a matrix")
        x = self.to_num(x)
        if x.t.rank == 0:
            if rank == 0:
                return x
            return _ex(f"filled({x.code}, {', '.join(dims)})", T(x.t.base, rank, orient))
        if rank == 0:
            return x
        if x.t.rank == 1 and rank == 1 and orient == x.t.orient:
            return _ex(f"repmat({x.code}, {dims[0]})", x.t)
        if rank == 1:
            dims = ["1", dims[0]] if orient == "row" else [dims[0], "1"]
        xm = self.as_matrix(self.to_real(x))
        return _ex(f"repmat({xm}, {dims[0]}, {dims[1]})", mat("real"))
    if name in ("sort", "unique") and exs[0].t.base == "cell":
        desc = any(_is_str(a) and a.value.lower() == "descend" for a in args[1:])
        return _ex(f"{name}({exs[0].code}{', descend=.true.' if desc else ''})", exs[0].t)
    if name == "sort":
        x = self.to_num(exs[0])
        desc = any(_is_str(a) and a.value.lower() == "descend" for a in args[1:])
        if x.t.rank == 0:
            return x
        if x.t.rank == 2:
            raise TranslateError("sort of a matrix is not supported")
        x = self.to_real(x) if x.t.base != "int" else x
        return _ex(f"sort({x.code}{', descend=.true.' if desc else ''})", x.t)
    if name == "find":
        x = self.to_bool(exs[0])
        n = f", {self.to_int(exs[1]).code}" if nargs > 1 else ""
        if x.t.rank == 0:
            return _ex(f"find([{x.code}]{n})", vec("int"))
        if x.t.rank == 2:
            return _ex(f"find(reshape({x.code}, [size({x.code})]){n})", vec("int", "col"))
        return _ex(f"find({x.code}{n})", T("int", 1, x.t.orient))
    if name == "diff":
        x = self.to_num(exs[0])
        if nargs > 1:
            raise TranslateError("diff with an order argument is not supported")
        if x.t.rank == 0:
            return _ex("[real(dp) ::]", vec("real"))
        return _ex(f"diff({x.code})", x.t)
    if name == "unique":
        x = self.to_num(exs[0])
        t = x.t if x.t.rank == 1 else T(x.t.base, 1, "col")
        src = x.code if x.t.rank == 1 else f"reshape({x.code}, [size({x.code})])"
        return _ex(f"unique({src})", t)
    if name == "ismember" and exs[1].t.base == "cell":
        if exs[0].t.base != "char":
            raise TranslateError("ismember(x, cell array) needs a string x")
        return _ex(f"ismember({exs[0].code}, {exs[1].code})", BOOL)
    if name == "ismember":
        a, s = self.coerce_pair(exs[0], exs[1])
        if a.t.base == "char":
            raise TranslateError("ismember on strings is not supported")
        sc = s.code if s.t.rank <= 1 else f"reshape({s.code}, [size({s.code})])"
        if a.t.rank == 0:
            return _ex(f"any({sc} == {paren(a, P_ADD)})", BOOL)
        return _ex(f"ismember({a.code}, {sc})", T("bool", a.t.rank, a.t.orient))
    if name in ("setdiff", "intersect", "union"):
        a, b = self.coerce_pair(exs[0], exs[1])
        a, b = self.to_real(a), self.to_real(b)
        return _ex(f"{name}({a.code}, {b.code})", vec("real", a.t.orient or "row"))
    if name == "trapz":
        if nargs == 1:
            return _ex(f"trapz({self.to_real(exs[0]).code})", REAL)
        return _ex(f"trapz({self.to_real(exs[0]).code}, {self.to_real(exs[1]).code})", REAL)
    if name == "polyval":
        p, x = self.to_real(exs[0]), self.to_real(exs[1])
        return _ex(f"polyval({p.code}, {x.code})", T("real", x.t.rank, x.t.orient))
    if name == "polyfit":
        x, y, n = self.to_real(exs[0]), self.to_real(exs[1]), self.to_int(exs[2])
        return _ex(f"polyfit({x.code}, {y.code}, {n.code})", vec("real"))
    if name == "interp1":
        if nargs > 3 and not (_is_str(args[3]) and args[3].value == "linear"):
            raise TranslateError("only linear interp1 is supported")
        x, y, xi = (self.to_real(e) for e in exs[:3])
        return _ex(f"interp1({x.code}, {y.code}, {xi.code})", T("real", xi.t.rank, xi.t.orient))
    if name == "meshgrid":
        raise TranslateError("meshgrid needs two outputs: [X, Y] = meshgrid(x, y)")

    # ---- strings
    if name in ("num2str", "int2str"):
        x = exs[0]
        if x.t.base == "char":
            return x
        if x.t.base == "complex":
            if x.t.rank or nargs > 1:
                raise TranslateError("num2str of a complex array is not supported")
            return _ex(f"num2str({x.code})", CHAR)
        x = self.to_num(x)
        if name == "int2str":
            x = self.to_real(x)
            x = _ex(f"anint({x.code})", x.t)
        if nargs > 1:
            if exs[1].t.base == "char":
                return _ex(f"sprintf({exs[1].code}, [oarg({x.code})])", CHAR)
            return _ex(f"num2str({x.code}, {self.to_int(exs[1]).code})", CHAR)
        if x.t.rank == 2:
            raise TranslateError("num2str of a matrix is not supported")
        return _ex(f"num2str({x.code})", CHAR)
    if name == "mat2str":
        x = self.to_num(exs[0])
        prec = f", {self.to_int(exs[1]).code}" if nargs > 1 else ""
        if x.t.rank == 1 and x.t.orient == "col":
            return _ex(f"mat2str(col_mat({self.to_real(x).code}){prec})", CHAR)
        return _ex(f"mat2str({self.to_real(x).code}{prec})", CHAR)
    if name in ("upper", "lower", "toupper", "tolower"):
        fn = "upper" if name in ("upper", "toupper") else "lower"
        return _ex(f"{fn}({exs[0].code})", CHAR)
    if name in ("strtrim", "deblank"):
        if name == "deblank":
            return _ex(f"trim({exs[0].code})", CHAR)
        return _ex(f"trim(adjustl({exs[0].code}))", CHAR)
    if name == "strcat":
        parts = []
        for x in exs:
            if x.t.base != "char":
                raise TranslateError("strcat of non-character data")
            parts.append(f"trim({x.code})")
        return _ex(" // ".join(parts), CHAR, 5)
    if name in ("strcmp", "strcmpi"):
        cells = [x for x in exs if x.t.base == "cell"]
        if cells:
            if name == "strcmpi" and exs[0].t.base != "cell":
                exs = [exs[1], exs[0]]
            return _ex(f"{name}({exs[0].code}, {exs[1].code})", T("bool", 1, cells[0].t.orient))
        return _ex(f"{name}({exs[0].code}, {exs[1].code})", BOOL)
    if name == "strrep":
        return _ex(f"strrep({exs[0].code}, {exs[1].code}, {exs[2].code})", CHAR)
    if name in ("strfind", "index"):
        if name == "index":
            return _ex(f"index({exs[0].code}, {exs[1].code})", INT)
        return _ex(f"strfind({exs[0].code}, {exs[1].code})", vec("int"))
    if name in ("str2num", "str2double"):
        return _ex(f"str2double({exs[0].code})", REAL)
    if name == "blanks":
        return _ex(f'repeat(" ", {self.to_int(exs[0]).code})', CHAR)
    if name == "dec2bin":
        return _ex(f"dec2bin({self.to_int(exs[0]).code})", CHAR)
    if name in ("fflush", "stdout", "stderr"):
        return _ex("1" if name != "stderr" else "2", INT)
    raise TranslateError(f"unsupported function '{name}'")


def _size_vec(self, x) -> str:
    t = x.t
    if t.base == "char":
        return f"[1, len({x.code})]"
    if t.rank == 0:
        return "[1, 1]"
    if t.rank == 1:
        return f"[1, size({x.code})]" if t.orient == "row" else f"[size({x.code}), 1]"
    return f"shape({x.code})"


def _size_dim(self, x, d: int):
    t = x.t
    if t.base == "char":
        return _ex("1" if d == 1 else f"len({x.code})", INT)
    if t.rank == 0 or d > 2:
        return _ex("1", INT)
    if t.rank == 1:
        if (t.orient == "row") == (d == 2):
            return _ex(f"size({x.code})", INT)
        return _ex("1", INT)
    return _ex(f"size({x.code}, {d})", INT)


def _maxmin(self, name, args, exs, nout=1):
    from .translator import Ex
    nargs = len(args)
    fn = "max" if name == "max" else "min"
    if nargs >= 2 and not (isinstance(args[1], A.Matrix) and not args[1].rows):
        a, b = self.coerce_pair(exs[0], exs[1])
        if a.t.rank and b.t.rank and a.t.orient != b.t.orient:
            a, b, _ = self.broadcast(a, b, "+")
        t = a.t if a.t.rank >= b.t.rank else b.t
        return [_ex(f"{fn}({a.code}, {b.code})", T(a.t.base, t.rank, t.orient))]
    x = self.to_num(exs[0])
    dim = _reduce_dim(self, args, 2)
    val = _columnwise(self, x, dim, lambda c: f"{fn}val({c})", x.t.base,
                      lambda c, d: f"{fn}val({c}, {d})")
    if nout == 1:
        return [val]
    if x.t.rank == 0:
        return [val, _ex("1", INT)]
    if x.t.rank == 1:
        return [val, _ex(f"{fn}loc({x.code}, 1)", INT)]
    d = dim or 1
    return [val, _ex(f"{fn}loc({x.code}, {d})", T("int", 1, "row" if d == 1 else "col"))]


def builtin_multi(self, name: str, args: list, nout: int):
    from .translator import Ex, unknown
    if name in ("fzero", "fminbnd", "fminsearch", "fminunc"):
        first = _handle_builtin(self, name, args)
        if nout == 1:
            return ("exprs", [first])
        if not first.t.known:
            return ("exprs", [unknown()] * nout)
        # [x, fval] = fzero(...): evaluate the function at the solution
        fcall = first.code.split("(", 1)
        return ("call", f"{fcall[0]}_sub", _split_top_args(fcall[1][:-1]), [first.t, REAL])
    exs = [self.expr(a) for a in args if not isinstance(a, A.Str)]
    if not _need(exs):
        return ("exprs", [unknown()] * nout)
    if name == "size":
        x = exs[0]
        outs = [_size_dim(self, x, 1), _size_dim(self, x, 2)]
        for _ in range(2, nout):
            outs.append(_ex("1", INT))
        return ("exprs", outs[:nout])
    if name in ("max", "min"):
        return ("exprs", _maxmin(self, name, args, exs, nout))
    if name == "sort":
        x = self.to_num(exs[0])
        desc = any(_is_str(a) and a.value.lower() == "descend" for a in args[1:])
        if x.t.rank != 1:
            raise TranslateError("[s, i] = sort(x) is supported for vectors only")
        x = self.to_real(x)
        argc = [x.code] + ([".true."] if desc else [".false."])
        return ("call", "sort_index", argc, [x.t, T("int", 1, x.t.orient)])
    if name == "eig":
        x = self.to_real(exs[0])
        return ("call", "eig_sym", [x.code], [mat("real"), mat("real")])
    if name == "meshgrid":
        x = self.to_real(exs[0])
        y = self.to_real(exs[1]) if len(exs) > 1 else x
        return ("exprs", [_ex(f"spread({x.code}, 1, size({y.code}))", mat("real")),
                          _ex(f"spread({y.code}, 2, size({x.code}))", mat("real"))])
    if name == "find" and nout == 2:
        raise TranslateError("[r, c] = find(A) is not supported")
    if name == "fopen":
        fx = [self.expr(a) for a in args]
        if any(not x.t.known for x in fx):
            return ("exprs", [unknown()] * nout)
        mode = [fx[1].code] if len(fx) > 1 else ['"r"']
        return ("call", "fopen_sub", [fx[0].code] + mode, [INT, CHAR])
    if name == "deal":
        if len(exs) == 1:
            return ("exprs", [exs[0]] * nout)
        return ("exprs", exs[:nout])
    if name == "polyfit":
        raise TranslateError("[p, S] = polyfit(...) is not supported")
    if nout == 1:
        return ("exprs", [self.builtin(name, args)])
    raise TranslateError(f"multiple outputs from '{name}' are not supported")


def _split_top_args(s: str) -> list[str]:
    out, depth, cur, q = [], 0, [], False
    for ch in s:
        if ch == '"':
            q = not q
        if not q:
            if ch in "([":
                depth += 1
            elif ch in ")]":
                depth -= 1
            elif ch == "," and depth == 0:
                out.append("".join(cur).strip())
                cur = []
                continue
        cur.append(ch)
    if cur:
        out.append("".join(cur).strip())
    return out


def _handle_builtin(self, name: str, args: list):
    from .translator import Ex, unknown
    if not args:
        raise TranslateError(f"{name} needs a function argument")
    fnode = args[0]
    rest = args[1:]
    if name == "feval":
        if isinstance(fnode, A.Str):
            return self.call_function(fnode.value, rest, fnode)
        if isinstance(fnode, A.Id):
            sc, t = self.lookup_var(fnode.name)
            if sc is not None and t.base == "func":
                return self.call_handle(t.target, rest, fnode.name, sc)
            if sc is not None and not t.known:
                return unknown()
        if isinstance(fnode, (A.AnonFunc, A.FuncHandle)):
            uid = self.register_handle(fnode)
            return self.call_handle(uid, rest, None, None)
        raise TranslateError("feval needs a function handle or name")
    if name == "arrayfun":
        if len(rest) != 1:
            raise TranslateError("arrayfun is supported with one array argument")
        v = self.expr(rest[0])
        if not v.t.known:
            return unknown()
        if v.t.rank != 1:
            raise TranslateError("arrayfun is supported for vectors only")
        et = normalize_arg(v.t.elem())
        proc = self.handle_arg(fnode, (et,))
        if proc == "?":
            return unknown()
        spec = _last_spec(self, fnode, (et,))
        if spec is None or not spec.result.known:
            return unknown()
        if self.mode == "emit":
            k = self.scope.new_temp("i", INT)
        else:
            k = "i_"
        arr = v.code
        if not arr.isidentifier():
            arr = self.temp_for(v.t)
            self.pre.append(f"{arr} = {v.code}")
        elem = self.actual_arg(Ex(f"{arr}({k})", v.t.elem()), et)
        rt = spec.result
        return _ex(f"[({proc}({elem}), {k} = 1, size({arr}))]", T(rt.base, 1, v.t.orient))
    if name in ("fzero", "fminbnd", "integral", "quad", "quadgk", "quadl", "quadv"):
        exs = [self.expr(a) for a in rest if not isinstance(a, (A.Str,))]
        if not _need(exs):
            return unknown()
        proc = self.handle_arg(fnode, (REAL,))
        if proc == "?":
            return unknown()
        if name == "fzero":
            x0 = self.to_real(exs[0])
            return _ex(f"fzero({proc}, {x0.code})", REAL)
        a, b = self.to_real(exs[0]), self.to_real(exs[1])
        fn = "fminbnd" if name == "fminbnd" else "integral"
        return _ex(f"{fn}({proc}, {a.code}, {b.code})", REAL)
    if name in ("fminsearch", "fminunc"):
        x0 = self.expr(rest[0])
        if not x0.t.known:
            return unknown()
        x0 = self.to_real(x0)
        at = normalize_arg(x0.t)
        proc = self.handle_arg(fnode, (at,))
        if proc == "?":
            return unknown()
        return _ex(f"fminsearch({proc}, {x0.code})", x0.t)
    if name == "fsolve":
        x0 = self.expr(rest[0])
        if not x0.t.known:
            return unknown()
        x0 = self.to_real(x0)
        if x0.t.rank == 2:
            raise TranslateError("fsolve with a matrix starting point is not supported")
        at = normalize_arg(x0.t)
        proc = self.handle_arg(fnode, (at,), result_rank=x0.t.rank)
        if proc == "?":
            return unknown()
        # options (optimset) are ignored
        return _ex(f"fsolve({proc}, {x0.code})", x0.t)
    raise TranslateError(f"unsupported function {name}")


def _last_spec(self, fnode, argtypes):
    if isinstance(fnode, A.Id):
        sc, t = self.lookup_var(fnode.name)
        if sc is not None and t.base == "func":
            uid = t.target
        else:
            uid = self.register_handle(A.FuncHandle(name=fnode.name))
    else:
        uid = self.register_handle(fnode)
    return self.anon_specs.get((uid, argtypes))


def _flat_matrix(self, node):
    """For an argument of the form X(:) with X a matrix, return X translated."""
    if isinstance(node, A.Index) and len(node.args) == 1 and isinstance(node.args[0], A.Colon) \
            and isinstance(node.base, A.Id):
        sc, t = self.lookup_var(node.base.name)
        if sc is not None and t is not None and (t.rank == 2 or not t.known):
            return self.expr(node.base)
    return None


def _whole_reduce(self, name, x):
    if name == "numel":
        return _ex(f"size({x.code})", INT)
    if name == "nnz":
        return _ex(f"count({self.to_bool(x).code})", INT)
    if name in ("any", "all"):
        return _ex(f"{name}({self.to_bool(x).code})", BOOL)
    if x.t.base == "bool":
        if name == "sum":
            return _ex(f"count({x.code})", INT)
        x = self.to_num(x)
    fn = {"sum": "sum", "prod": "product", "max": "maxval", "min": "minval"}[name]
    return _ex(f"{fn}({x.code})", T(x.t.base))
