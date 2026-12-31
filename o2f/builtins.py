"""Octave builtin functions: translation to Fortran intrinsics or runtime calls.

These functions are methods of :class:`o2f.translator.Translator` (they are
imported into the class body), so ``self`` is the translator.
"""

from __future__ import annotations

import re

from . import ast as A
from .types import BOOL, CHAR, COMPLEX, INT, REAL, SPARSE, UNKNOWN, T, mat, normalize_arg, vec

# public names of the Fortran runtime module (user variables are renamed
# when they collide with these)
RUNTIME_NAMES = {
    "pi", "inf", "nan", "colon", "zeros", "ones", "eye", "rand", "randn", "randi", "rng",
    "linspace", "logspace", "filled", "row_mat", "col_mat", "hcat", "vcat", "outer", "solve",
    "inv", "det", "mpower", "mean", "median", "std", "var", "mode", "cumsum", "cumprod",
    "sort", "find", "diag", "trace", "triu", "tril", "cross", "kron", "flip", "fliplr",
    "flipud", "diff", "unique", "ismember", "setdiff", "intersect", "union", "trapz",
    "polyval", "polyfit", "interp1", "o2f_scalar_of", "o2f_sat", "o2f_dbl", "o2f_row2col", "o2f_sqdist", "row2col_m", "o2f_eig_c", "spconvert", "rgb2gray", "datenum", "factorial", "nchoosek", "gcd", "lcm", "isprime",
    "primes", "fzero", "fminsearch", "fminbnd", "integral", "fsolve", "num2str", "mat2str",
    "sprintf", "fprintf", "disp", "show", "oarg", "error_stop", "warning", "upper", "lower",
    "strrep", "strcmp", "strcmpi", "str2double", "strfind", "isnan", "isinf", "isfinite",
    "tic", "toc", "toc_print", "cputime", "datenum_now", "datevec", "datestr", "clock_vec", "signum", "roots", "fft", "ifft", "angle", "nthroot", "log2", "log1p", "expm1",
    "repmat", "ensure_size", "get_linear", "set_linear", "delete_elements", "delete_rows",
    "delete_cols", "char_elems", "char_codes", "codes_to_char", "set_chars", "scalar_of", "fsolve", "format_long", "format_short", "eig", "eig_sym", "chol",
    "svd", "matrix_rank", "cond", "isequal", "quantile", "prctile", "corr", "corrcoef",
    "dec2bin", "reverse_str", "fzero_sub", "fminsearch_sub", "fminbnd_sub", "sort_index",
    "fun_s_s", "fun_v_s", "octave_rt", "assert_true", "norm_mat", "cov", "dp", "cummax", "cummin",
    "meshgrid_x", "meshgrid_y", "char_eq_v", "tsearch_m", "tsearchn_m", "load_mat", "spline_unmkpp", "na_value", "is_na_e", "interp1_spline", "narrow_z", "convhulln_m", "eval_num", "erf_oct", "lgamma_oct", "dot_cols", "mod_oct", "rem_oct", "gamma_oct", "log1p_oct", "log2_oct", "asinh_oct", "acosh_oct", "atanh_oct", "expm1_oct", "erfc_oct", "get_linear_vec", "quad2d_h", "rand_state", "randi_v", "fsolve_sub_v", "givens_m", "planerot_sub", "optim_options", "invhilb_m", "ellipke_sub", "ellipj_one", "ellipj_sn", "charmat_elem", "sp_sum", "tic_id", "toc_id", "rpow", "sin_x87", "cos_x87", "tan_x87", "magic", "randperm", "order_int", "ode_solve", "sscanf_sub", "hist_sub", "sortrows_sub", "fileparts_sub", "vander", "toeplitz", "wilkinson", "rcond_m", "poly_v", "delaunay2", "delaunayn_m", "dsearchn_m", "accum_sum", "lu_sub", "qr_sub", "chol_sub", "unique_sub", "find_rc", "sparse_build", "sparse_build_z", "spdiags_build", "formula_s", "formula_v", "eps_of", "first_of", "undefined_function", "sum_columns", "prod_columns", "inpolygon_v", "inpolygon_sub", "num2str_mat", "num2str_zn", "besselj_nu", "besseli_nu", "besselk_nu", "expint_e1", "betainc_r", "hess_sub", "size3_oct", "diff_k", "poly_zr", "gcd_ext_v", "fit_length_z", "fft_cols", "pinv_m", "char_vcat", "set_charmat", "roots_c", "poly_zc", "fill_like", "fscan_word", "eig_herm", "norm2_z", "eig_c", "eig_zg", "eigs_small", "hsv2rgb_m", "mrdiv_rows", "interp2_pts", "interp2_grid", "null_m", "orth_m", "nchoosek_rows", "conv_v", "filter_v", "deconv_v", "filter_core", "interp1_extrap", "interp1_value", "factor_v", "cumtrapz_v", "pchip_v", "cell_query", "regexprep_s", "regexp_pos", "regexp_match", "regexp_match1", "regexp_split", "dec2hex_s", "base2dec_s", "char_class_v", "postpad_v", "prepad_v", "ostrsplit_c", "spconvert_m", "regexp_tokens1", "regexp_group1", "expm_z", "eig_zvec", "hilb_m", "regexp_tokens", "cbox", "textscan_words", "cell2mat_col", "cell_flat2", "cross_m", "narrow_real", "sqdist_m", "sp_zeros", "sp_build", "sp_from_full", "sp_eye", "sp_full", "sp_get", "sp_set", "sp_add_to", "sp_nnz", "sp_size", "sp_matvec", "sp_matmat", "sp_transpose", "sp_scale", "sp_plus", "sp_solve", "gmres_sp", "gmres_d", "histc_sub1", "bc_op", "first_dim", "first_dim_back", "cwd_path", "cwd_enter", "weekday_name", "ftell", "fseek", "scalar_product_z", "maxmin_zi", "qrp_sub", "datenum_ymd", "datenum_v", "fminbnd_sub3", "fminbnd_sub4", "ew_v", "ode_options", "is_true", "ipow", "blas_dot", "gemv_n", "gemv_t", "gemm_o", "norm_oct", "perms_m", "peaks_m", "nargchk_s", "etime_v", "bwlabel2", "bwlabel3", "addpath_warn", "invalid_call", "error_value", "save_text_begin", "save_text_mat", "save_text_str", "load_text_m", "load_text_s", "load_text_v", "rot90_m", "x87_log", "x87_exp", "x87_atan2", "exp_z87", "log_z87", "sin_z87", "cos_z87", "setdiff_rows", "ew_add", "ew_sub", "ew_mul", "ew_div", "vectorize_str", "set_char_row", "unique_rows_sub", "spline_eval", "mat2str_bool", "zeros3", "ones3", "get_linear3", "run_command", "svd_sub", "histc_sub", "rref_sub", "gcd_ext", "ismember_loc", "ismember_loc_s", "ismember_rows", "gradient2", "last_line_ok", "norm_p", "norm_s", "log2_sub", "imread_stub", "input_num", "input_str", "convhull2", "expm_m", "fread_sub", "fscanf_sub", "fscanf_sub_m", "strncmp_s", "strncmpi_s", "strtok_sub", "sphere_sub", "sort_columns", "max_z", "min_z", "floor_r", "ceil_r", "int2str", "skewness", "kurtosis", "circshift",
}



_OCTAVE_FUNCTIONS = None


def knows_function(name: str) -> bool:
    """True if Octave 6 has a function of this name (o2f/octave_functions.txt)."""
    global _OCTAVE_FUNCTIONS
    if _OCTAVE_FUNCTIONS is None:
        from pathlib import Path as _P
        path = _P(__file__).resolve().parent / "octave_functions.txt"
        try:
            _OCTAVE_FUNCTIONS = {ln.strip() for ln in path.read_text().splitlines()
                                 if ln.strip() and not ln.startswith("#")}
        except OSError:
            _OCTAVE_FUNCTIONS = set()
    return name in _OCTAVE_FUNCTIONS or not _OCTAVE_FUNCTIONS


def _runtime_public_names() -> set:
    """Every public name of the runtime module (user names must not clash)."""
    import re as _re
    from pathlib import Path as _P
    here = _P(__file__).resolve().parent
    path = next((p for p in (here.parent / "runtime" / "octave_rt.f90",
                             here / "runtime" / "octave_rt.f90") if p.is_file()),
                here.parent / "runtime" / "octave_rt.f90")
    names = set()
    try:
        text = path.read_text()
    except OSError:
        return names
    for m in _re.finditer(r"^public ::(.*(?:&\s*\n.*)*)$", text, _re.M):
        for w in _re.split(r"[,&\s]+", m.group(1)):
            if w:
                names.add(w.lower())
    return names


RUNTIME_NAMES |= _runtime_public_names()

ELEMENTAL_REAL = {
    "sqrt": "sqrt", "exp": "x87_exp", "log": "x87_log", "log10": "log10", "log2": "log2",
    "sin": "sin_x87", "cos": "cos_x87", "tan": "tan", "asin": "asin", "acos": "acos", "atan": "atan",
    "sinh": "sinh", "cosh": "cosh", "tanh": "tanh", "asinh": "asinh_oct", "acosh": "acosh_oct",
    "atanh": "atanh_oct", "gamma": "gamma_oct", "erf": "erf_oct", "erfc": "erfc_oct", "gammaln": "lgamma_oct",
    "lgamma": "lgamma_oct", "log1p": "log1p_oct", "expm1": "expm1_oct", "isnan": "isnan",
    "isinf": "isinf", "isfinite": "isfinite", "factorial": "factorial", "isprime": "isprime",
    "sind": "sind", "cosd": "cosd", "tand": "tand", "asind": "asind", "acosd": "acosd", "atand": "atand", "sec": "sec", "csc": "csc", "cot": "cot", "sech": "sech", "csch": "csch", "coth": "coth", "asec": "asec", "acsc": "acsc", "acot": "acot", "asech": "asech", "acsch": "acsch", "acoth": "acoth", "cbrt": "cbrt",
}
BOOL_RESULT = {"isnan", "isinf", "isfinite", "isprime"}

STATEMENT_BUILTINS = {
    "disp", "display", "fprintf", "printf", "puts", "fputs", "fdisp", "error", "warning", "tic",
    "rng", "format", "fflush", "assert", "input", "keyboard", "beep", "fclose", "frewind",
    "dlmwrite", "csvwrite", "save", "delete", "o2f_formula_register", "system", "unix", "dos",
    "o2f_cwd_path", "o2f_cwd_enter",
}


def _ex(code, t, prec=10):
    from .translator import Ex
    return Ex(code, t, prec)


_FIRST_DIM_REDUCE = {"sum", "prod", "max", "min", "mean", "any", "all", "median", "std", "var",
                     "mode"}
_FIRST_DIM_SHAPED = {"cumsum", "cumprod", "sort", "diff"}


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
        if ex.as_real is not None:
            ex = self.to_real(ex)       # floor/ceil of a large value: no 32-bit overflow
        items.append(f"oarg({ex.code})")
    return "[" + ", ".join(items) + "]"


def _fread_args(self, args):
    """fid, count code (-1 for Inf) of fread(fid [, n [, precision]]) for bytes."""
    fid = self.to_int(self.expr(args[0])).code
    n = "-1"
    if len(args) >= 2:
        a = args[1]
        if isinstance(a, A.Id) and a.name in ("Inf", "inf"):
            n = "-1"
        else:
            ex = self.expr(a)
            if ex.t.rank != 0:
                raise TranslateError("fread: only a scalar count is supported")
            n = self.to_int(ex).code
    if len(args) == 3:
        if not (_is_str(args[2]) and args[2].value in ("uchar", "uint8", "char", "uint8=>char",
                                                       "*char", "char=>char", "*uint8")):
            raise TranslateError("fread: only byte precisions are supported")
    if len(args) > 3:
        raise TranslateError("fread: skip and machine format are not supported")
    return fid, n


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
        self.sparse_ok(args[0])          # a sparse matrix is shown as Octave shows one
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
        if not unit and _is_str(args[0]) and len(args) > 1:
            # Octave 6 leaves the screen stream justified as its last %s asked
            convs = re.findall(r"%(%|[-+ 0#]*(?:\*|\d+)?(?:\.(?:\*|\d+))?[a-zA-Z])",
                               args[0].value)
            last_s = [c for c in convs if c.endswith("s")]
            if last_s:
                left = "-" in last_s[-1]
                self.emit(f"oct_left_zero = {'.true.' if left else '.false.'}")
        return
    if name == "error":
        if not args:
            self.emit('call error_stop("Invalid call to error")')
            return
        a = list(args)
        if len(a) == 1 and isinstance(a[0], A.Index) and isinstance(a[0].base, A.Id) \
                and a[0].base.name == "message" and a[0].args:
            a = list(a[0].args)          # error(message(id_or_text, ...))
        ident = ""
        if len(a) > 1 and _is_str(a[0]) and ":" in a[0].value and " " not in a[0].value \
                and _is_str(a[1]):
            ident = a[0].value
            a = a[1:]            # error(identifier, fmt, ...)
        tc = getattr(self, "try_stack", None)
        if tc and tc[-1]["scope"] is self.scope:
            # error() directly inside try: record the message and leave the try block
            from .translator import fortran_string
            ctx = tc[-1]
            if len(a) == 1:
                ex = self.expr(a[0])
                msg = ex.code if ex.t.base == "char" else f"num2str({ex.code})"
            else:
                msg = f"sprintf({_fmt_call(self, a[0], a[1:])})"
            self.flush_pre()
            self.emit(f"{self.scope.fname(ctx['msg'])} = {msg}")
            self.emit(f"{self.scope.fname(ctx['id'])} = {fortran_string(ident)}")
            self.emit(f"{self.scope.fname(ctx['flag'])} = .true.")
            self.emit(f"exit {ctx['label']}")
            return
        if len(a) == 1:
            ex = self.expr(a[0])
            self.flush_pre()
            m = re.fullmatch(r'error_value\(("[^"]*")\)', ex.code)
            if m:
                # the message itself fails to evaluate: that is the error
                self.emit(f"call error_stop({m.group(1)})")
            elif ex.t.base != "char":
                self.emit(f"call error_stop(num2str({ex.code}))")
            else:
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
            if ex.t.base != "char":
                # warning(state): restores a saved state; warnings are not switched off here
                self.emit("! warning(state) ignored")
                return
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
            # rng(seed) as Octave 7+: rand('state', seed) and randn('state', seed)
            if _is_str(a0):
                if a0.value in ("default",):
                    self.emit("call rand_state([0.0_dp])")
                    self.emit("call rand_state([0.0_dp], 2)")
                else:
                    self.emit(f"! rng('{a0.value}') ignored")
                return
            ex = self.expr(a0)
            sv = self.to_real(self.to_num(ex)).code
            self.emit(f"call rand_state([{sv}])")
            self.emit(f"call rand_state([{sv}], 2)")
            self.uses_rng = True
            return
        # rand('state', x) and rand('twister', x): Octave's Mersenne twister
        if name == "rand" and len(args) == 2 and _is_str(args[0]) \
                and args[0].value in ("state", "twister", "seed") and not _is_str(args[1]):
            ex = self.to_real(self.to_num(self.expr(args[1])))
            vc = ex.code if ex.t.rank == 1 else f"[{ex.code}]" if ex.t.rank == 0 \
                else f"reshape({ex.code}, [size({ex.code})])"
            self.emit(f"call rand_state({vc})")
            return
        # randn('state', x) and randn('twister', x): the normal distribution's state
        if name == "randn" and len(args) == 2 and _is_str(args[0]) \
                and args[0].value in ("state", "twister", "seed") and not _is_str(args[1]):
            ex = self.to_real(self.to_num(self.expr(args[1])))
            vc = ex.code if ex.t.rank == 1 else f"[{ex.code}]" if ex.t.rank == 0 \
                else f"reshape({ex.code}, [size({ex.code})])"
            self.emit(f"call rand_state({vc}, 2)")
            return
        if len(args) == 2 and _is_str(args[0]):
            ex = self.expr(args[1])
            self.emit(f"call rng({self.to_int(ex).code})")
            return
        if not args:
            return
        raise TranslateError(f"{name}(...) used as a statement")
    if name == "format":
        words = [a.value.lower() for a in args if _is_str(a)] or ["short"]
        arg = "".join(words)
        if arg in ("long", "short"):
            self.emit(f"call format_{arg}()")
        elif arg in ("longe", "shorte"):
            self.emit(f"call format_{arg[:-1]}_e()")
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
    if name == "input" and args:
        ex = self.expr(A.Index(A.Id("input"), list(args)))
        if not ex.t.known:
            return
        tmp = self.temp_for(ex.t)
        self.flush_pre()
        self.emit(f"{tmp} = {ex.code}")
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
        if args and not _is_str(args[0]) and all(_is_str(a) for a in args[1:]):
            # save(filename, 'x', '-ascii') with a computed file name
            f = self.expr(args[0])
            if f.t.known and f.t.base != "char":
                raise TranslateError("save needs a file name")
            self.save_statement(["\0file"] + [a.value for a in args[1:]], fname_code=f.code)
            return
        if not all(_is_str(a) for a in args):
            raise TranslateError("save needs literal arguments")
        self.save_statement([a.value for a in args])
        return
    if name in ("system", "unix", "dos") and args:
        if _is_str(args[0]) and args[0].value.lstrip().startswith(("rm ", "del ")):
            # removing files the program made (often plots, which are not drawn
            # here): quiet when they are missing, as they are not in Octave's run
            from .translator import fortran_string
            self.flush_pre()
            self.emit(f"call execute_command_line({fortran_string(args[0].value + ' 2>NUL')})")
            return
        cmd = self.expr(args[0])
        self.flush_pre()
        self.emit(f"call execute_command_line({cmd.code})")
        return
    if name == "o2f_formula_register":
        two = len(args) > 1
        argtypes = (CHAR, REAL, REAL) if two else (CHAR, REAL)
        try:
            proc = self.handle_arg(args[0], argtypes, result_rank=0)
        except TranslateError:
            # a function named in a string returns an array: formulas made at run
            # time cannot call the program's functions
            return
        if proc != "?":
            self.emit(f"call formula_set_hook{'2' if two else ''}({proc})")
        return
    if name == "o2f_cwd_path":
        self.flush_pre()
        self.emit(f"call cwd_path({args[0].text})")
        return
    if name == "o2f_cwd_enter":
        self.flush_pre()
        self.emit(f'call cwd_enter({args[0].text}, "{args[1].value}")')
        return
    if name == "delete":
        f = self.expr(args[0])
        if f.t.base != "char":
            return                      # a graphics object: drawing is not translated
        self.flush_pre()
        self.emit(f"call delete_file({f.code})")
        return
    if name == "addpath" and args and all(_is_str(a) for a in args) \
            and self.scope.kind == "func" \
            and self.scope.name.split("#")[0] == getattr(self.program, "entry_function", None):
        # Octave warns about a directory that does not exist, naming this call
        fname = self.scope.name.split("#")[0]
        f = self.functions.get(fname)
        line = self.current_line
        col = 1
        src = getattr(f, "src_lines", None)
        if src and 0 < line <= len(src):
            k = src[line - 1].find("addpath")
            if k >= 0:
                col = k + 1
        self.flush_pre()
        for a in args:
            if a.value.startswith("-"):
                continue
            self.emit(f'call addpath_warn("{a.value}", "{fname}", {line}, {col})')
        return
    if name in NOOP_FUNCS:
        _noop_index_checks(self, args)
        self.emit(f"! {name}(...) omitted")
        return
    raise TranslateError(f"unsupported statement function {name}")


def _noop_index_checks(self, args):
    """Octave evaluates the arguments of a call that is not translated (a plot): an
    argument v(k), k literal, past the end of a vector v stops the program there."""
    from .translator import walk_nodes
    for n in walk_nodes(args):
        if not (isinstance(n, A.Index) and isinstance(n.base, A.Id) and len(n.args) == 1):
            continue
        t = self.scope.vars.get(n.base.name)
        if t is None or not t.known or t.rank != 1 or t.base not in ("real", "int", "bool"):
            continue
        a = n.args[0]
        nums = [a] if isinstance(a, A.Num) else \
            [x for row in a.rows for x in row] if isinstance(a, A.Matrix) else []
        if not nums or not all(isinstance(x, A.Num) and x.is_int for x in nums):
            continue
        k = max(int(x.text) for x in nums)
        v = self.scope.fname(n.base.name)
        dims = f'"1x" // num2str(real(size({v}), dp))' if t.orient != "col" \
            else f'num2str(real(size({v}), dp)) // "x1"'
        self.emit(f'if (size({v}) < {k}) call error_stop("index ({k}): out of bound; value {k} '
                  f'out of bound " // num2str(real(size({v}), dp)) // " (dimensions are " // {dims} // ")")')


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
                code = self.to_int(ex).code
                if not re.fullmatch(r"\w+", code):
                    tmp = self.temp_for(vec("int"))
                    self.pre.append(f"{tmp} = {code}")
                    code = tmp
                # more than two dimensions fold into the second (the element count and
                # linear indexing stay those of Octave's N-D array)
                return 2, "", [f"{code}(1)", f"product({code}(2:))"]
            if isinstance(a, A.Num) and a.text == "1":
                return 0, "", []
            n = self.to_int(ex).code
            return 2, "", [n, n]
    m, n = args[0], args[1]

    def one(x):
        return isinstance(x, A.Num) and x.text == "1"

    def dim(x):
        ex = self.to_num(self.expr(x))
        if ex.t.rank > 0:
            # a size that is an array: Octave takes its first element
            code = self.to_real(ex).code
            if ex.t.rank == 2:
                code = f"reshape({code}, [size({code})])"
            ex = _ex(f"first_of({code})", REAL)
        return self.to_int(ex).code
    mc = dim(m)
    nc = dim(n)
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
COMPLEX_OK = {"expm", 
    "abs", "ndims", "poly", "sum", "prod", "mean", "cumsum", "cumprod", "numel", "length", "size", "isempty",
    "rows", "columns", "num2str", "reshape", "fliplr", "flipud", "flip", "circshift", "find",
    "any", "all", "nnz", "norm", "det", "inv", "trace", "dot", "double", "single", "isscalar",
    "isvector", "ismatrix", "isrow", "iscolumn", "isnumeric", "ischar", "islogical", "isfloat",
    "isa", "max", "min", "sort", "sparse", "full", "issparse",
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
    if name == "complex" and len(args) == 1:
        a = self.to_num(self.expr(args[0]))
        if a.t.base == "complex":
            return a
        a = self.to_real(a)
        return Ex(f"cmplx({a.code}, 0.0_dp, kind=dp)", T("complex", a.t.rank, a.t.orient))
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
            return Ex(f"x87_atan2(aimag({x.code}), real({x.code}))", rt)
        xr = self.to_real(x)
        return Ex(f"x87_atan2(0.0_dp, {xr.code})", rt)
    if name == "roots":
        xr = self.to_real(x) if not cplx else x
        if cplx:
            return Ex(f"roots_c({x.code})", T("complex", 1, "col"))
        return Ex(f"roots({xr.code})", T("complex", 1, "col"))
    if name in ("fft", "ifft"):
        if len(args) > 2:
            raise TranslateError(f"{name} with a dimension argument is not supported")
        xc = self.to_complex(x)
        if t.rank == 2:
            # each column
            n = self.to_int(self.to_num(self.expr(args[1]))).code if len(args) == 2 else "-1"
            inv = ".true." if name == "ifft" else ".false."
            return Ex(f"fft_cols({xc.code}, {n}, {inv})", T("complex", 2))
        if len(args) == 2:
            # fft(x, n): x padded with zeros or truncated to n values
            n = self.to_int(self.to_num(self.expr(args[1]))).code
            code = xc.code if t.rank == 1 else f"[{xc.code}]"
            return Ex(f"{name}(fit_length_z({code}, {n}))", T("complex", 1, t.orient or "row"))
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
    if name not in ("fopen", "fclose", "feof", "ftell", "fseek", "fscanf", "sscanf", "load", "dlmread", "csvread",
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
            sc = self.scope
            if sc.kind == "func" and getattr(sc, "spec", None) is not None \
                    and a.value not in sc.params and (a.value in sc.spec.func.params
                                                      or a.value in sc.outputs):
                # a parameter not passed, or an output: not set when the function
                # starts (where exist(...) is asked)
                return Ex("0", INT)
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
            arch = args[2].value.lower() if _is_str(args[2]) else None
            if arch in ("n", "native", "l", "ieee-le", "ieee-le.l64"):
                pass        # the machine's own (little-endian) byte order
            elif arch in ("b", "ieee-be", "ieee-be.l64"):
                self.pre.append('call error_stop("fopen: big-endian files are not supported by the translation")')
            else:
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
    if name == "ftell" and len(exs) == 1:
        return Ex(f"ftell({self.to_int(exs[0]).code})", REAL)
    if name == "fseek" and len(exs) in (2, 3):
        org = "-1"
        if len(args) == 3:
            if _is_str(args[2]):
                o = args[2].value.lower()
                if o not in ("bof", "cof", "eof"):
                    raise TranslateError(f"fseek origin '{args[2].value}'")
                org = {"bof": "-1", "cof": "0", "eof": "1"}[o]
            else:
                org = self.to_int(exs[2]).code
        return Ex(f"fseek({self.to_int(exs[0]).code}, {self.to_int(exs[1]).code}, {org})", REAL)
    if name in ("fgetl", "fgets"):
        # used inside an expression: the end-of-file flag goes to a temporary
        flag = self.temp_for(BOOL)
        return Ex(f"{name}({self.to_int(exs[0]).code}, {flag})", CHAR)
    if name == "fileread":
        return Ex(f"fileread({exs[0].code})", CHAR)
    if name in ("fscanf", "sscanf"):
        if len(exs) < 2 or exs[1].t.base != "char":
            raise TranslateError(f"{name} needs a format string")
        if name == "fscanf" and _is_str(args[1]) and args[1].value.strip() == "%s" \
                and len(args) == 3 and isinstance(args[2], A.Num) and args[2].text == "1":
            return Ex(f"fscan_word({self.to_int(exs[0]).code})", CHAR)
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
            # Octave stops if the file is missing; reading one is not translated
            self.pre.append(f'call load_mat("{args[0].value}")')
            self.stmt_stops = True
            return Ex("0.0_dp", REAL)
        return Ex(f"load_matrix({exs[0].code})", mat("real"))
    if name in ("dlmread", "csvread"):
        if name == "dlmread" and len(exs) > 2:
            raise TranslateError("dlmread with a range or offsets is not supported")
        extra = f", {exs[1].code}" if name == "dlmread" and len(exs) > 1 else ""
        if name == "csvread" and len(exs) == 3:
            # csvread(file, r, c): the data from row r+1 and column c+1 on
            m = self.temp_for(mat("real"))
            self.pre.append(f"{m} = csvread({exs[0].code})")
            r, c = self.to_int(exs[1]).code, self.to_int(exs[2]).code
            return Ex(f"{m}({r} + 1:, {c} + 1:)", mat("real"))
        if name == "csvread" and len(exs) == 2 and exs[1].t.base != "char":
            # csvread(file, r): Octave reads r as a range and fails
            return Ex('error_value("dlmread: error parsing RANGE")', mat("real"))
        if name == "csvread" and len(exs) > 1:
            raise TranslateError("csvread with offsets is not supported")
        return Ex(f"{name}({exs[0].code}{extra})", mat("real"))
    return None


def _min_max_source(self, e):
    """'min' or 'max' if variable e is assigned only x = min(v) / max(v) (one argument)
    in the current function, else None."""
    from .translator import walk_nodes
    if not isinstance(e, A.Id):
        return None
    sc = self.scope
    body = self.program.body if sc.kind == "main" else (sc.spec.func.body if sc.spec else [])
    kinds = set()
    for n in walk_nodes(body):
        if isinstance(n, A.Assign) and any(isinstance(t, A.Id) and t.name == e.name
                                           for t in n.targets):
            x = n.expr
            if len(n.targets) == 1 and isinstance(x, A.Index) and isinstance(x.base, A.Id) \
                    and x.base.name in ("min", "max") and len(x.args) == 1:
                kinds.add(x.base.name)
            else:
                return None
    return kinds.pop() if len(kinds) == 1 else None


def _need(exs):
    return all(x.t.known for x in exs)


def _undefined_call(self, name: str):
    """A call of a function that Octave does not have: Octave stops at it without
    evaluating its arguments, and so does the translation."""
    from .translator import Ex
    if knows_function(name) or name.startswith("o2f_"):
        return None
    self.warn(f"'{name}' is undefined: the program stops if it is called")
    return Ex(f'undefined_function("{name}")', REAL)


def builtin(self, name: str, args: list):
    # functions that are not translated: a call stops the program (their arguments
    # are not translated either)
    if name in _UNTRANSLATED_SOLVERS and self.lookup_var(name)[0] is None:
        return _untranslated_solver(self, name, 1)[0]
    if name in ("ilu", "ichol") and self.lookup_var(name)[0] is None:
        return _untranslated_factor(self, name)
    if name in ("symamd", "colamd", "amd", "symrcm", "colperm") and self.lookup_var(name)[0] is None:
        self.warn(f"{name} is not translated: the program stops if it is called")
        return _ex(f'[error_value("{name}: not supported by the translation")]', vec("real", "row"))
    try:
        return _builtin(self, name, args)
    except TranslateError:
        ex = _undefined_call(self, name)
        if ex is None:
            raise
        return ex
    except IndexError:
        if not args and knows_function(name):
            # Octave fails when the call is made
            self.warn(f"{name} called without arguments: the program stops if the call is made")
            from .translator import Ex
            return Ex(f'invalid_call("{name}")', REAL)
        raise TranslateError(f"{name}: too few arguments") from None


def _builtin(self, name: str, args: list):
    from .translator import P_ADD, P_AND, P_MUL, P_REL, Ex, paren, unknown, NOOP_FUNCS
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
    if name == "quad" and nargs > 5:
        # Octave's quad takes no extra arguments for the function
        self.warn("quad with more than 5 arguments: the program stops if the call is made")
        return _ex('invalid_call("quad")', REAL)
    if name in ("fzero", "fminbnd", "integral", "quad", "quadgk", "quadl", "quadv", "fminsearch",
                "fminunc", "arrayfun", "feval", "fsolve"):
        return _handle_builtin(self, name, args)
    if name == "hist" and 1 <= nargs <= 2:
        fn, argc = _hist_args(self, args)
        tmp = self.temp_for(vec("real", "row"))
        tmp2 = self.temp_for(vec("real", "row"))
        self.pre.append(f"call {fn}({', '.join(argc)}, {tmp}, {tmp2})")
        return _ex(tmp, vec("real", "row"))
    if name in ("fprintf", "printf") and nargs >= 1:
        # n = fprintf(...): the number of bytes written
        a = list(args)
        unit = ""
        if name == "fprintf" and not _is_str(a[0]):
            fx = self.expr(a[0])
            if fx.t.base != "char":
                fid = self.to_int(fx).code
                a = a[1:]
                if fid != "1":
                    unit = f", fid={fid}"
        if not a:
            return _ex("0", INT)
        code = _fmt_call(self, a[0], a[1:])
        tmp = self.temp_for(CHAR)
        self.pre.append(f"{tmp} = sprintf({code})")
        self.pre.append(f"call fputs({tmp}{unit})")
        return _ex(f"len({tmp})", INT)
    if name == "convhull" and nargs == 1:
        p_ = self.to_real(self.to_num(self.expr(args[0])))
        if p_.t.rank != 2:
            raise TranslateError("convhull needs a matrix of points")
        return _ex(f"convhull2({p_.code}(:, 1), {p_.code}(:, 2))", vec("real", "col"))
    if name == "convhulln" and nargs == 1:
        p_ = self.to_real(self.to_num(self.expr(args[0])))
        if not p_.t.known:
            return unknown()
        if p_.t.rank != 2:
            raise TranslateError("convhulln needs a matrix of points")
        return _ex(f"convhulln_m({p_.code})", mat("real"))
    if name == "convhull" and nargs == 2:
        x, y = (self.to_real(self.to_num(self.expr(a))) for a in args)
        x, y = (_ex(f"reshape({e.code}, [size({e.code})])", vec("real", "col"))
                if e.t.rank == 2 else e for e in (x, y))
        if x.t.rank != 1 or y.t.rank != 1:
            raise TranslateError("convhull needs vectors of coordinates")
        return _ex(f"convhull2({x.code}, {y.code})", vec("real", "col"))
    if name == "fread" and 1 <= nargs <= 3:
        fid, n = _fread_args(self, args)
        tmp = self.temp_for(vec("real", "col"))
        cnt = self.temp_for(REAL)
        self.pre.append(f"call fread_sub({fid}, {n}, {tmp}, {cnt})")
        return _ex(tmp, vec("real", "col"))
    if name == "input" and nargs in (1, 2):
        pr = self.expr(args[0])
        if pr.t.base != "char":
            raise TranslateError("input needs a prompt string")
        if nargs == 2:
            if not (_is_str(args[1]) and args[1].value == "s"):
                raise TranslateError("input: only the 's' option is supported")
            return _ex(f"input_str({pr.code})", CHAR)
        return _ex(f"input_num({pr.code})", REAL)
    if name == "imread" and nargs >= 1:
        # images are not read: fails as Octave does for a missing file
        f = self.expr(args[0])
        if f.t.base != "char":
            raise TranslateError("imread needs a file name")
        return _ex(f"imread_stub({f.code})", mat("real"))
    if name in ("bwlabeln", "bwlabel") and nargs in (1, 2):
        x = self.to_real(self.to_num(self.expr(args[0])))
        conn = self.to_int(self.expr(args[1])).code if nargs == 2 else "0"
        if x.t.rank == 3:
            return _ex(f"bwlabel3({x.code}, {conn})", T("real", 3))
        if x.t.rank != 2:
            raise TranslateError(f"{name} needs a matrix")
        return _ex(f"bwlabel2({x.code}, {conn})", mat("real"))
    if name == "bsxfun" and nargs == 3 and isinstance(args[0], A.FuncHandle):
        # bsxfun(@op, a, b): Octave's broadcasting does the same
        ops = {"plus": "+", "minus": "-", "times": ".*", "rdivide": "./", "ldivide": ".\\",
               "power": ".^", "eq": "==", "ne": "~=", "lt": "<", "le": "<=", "gt": ">", "ge": ">=",
               "and": "&", "or": "|"}
        h = args[0].name
        if h in ops:
            return self.expr(A.BinOp(ops[h], args[1], args[2]))
        if h in ("max", "min", "atan2", "hypot", "mod", "rem"):
            return self.expr(A.Index(A.Id(h), [args[1], args[2]]))
        raise TranslateError(f"bsxfun(@{h}, ...) is not supported")
    if name == "bitcmp" and nargs == 2 and _is_str(args[1]):
        # Octave 6's bitcmp takes a number of bits, not a class name
        return _ex('error_value("bitcmp: K must be a scalar integer")', REAL)
    if name == "bitcmp" and nargs == 2:
        # the complement of x in n bits
        x = self.to_real(self.to_num(self.expr(args[0])))
        n = self.to_real(self.to_num(self.expr(args[1])))
        return _ex(f"(2.0_dp**({n.code}) - 1.0_dp - ({x.code}))", x.t)
    if name == "etime" and nargs == 2:
        a, b = (self.to_real(self.to_num(self.expr(x))) for x in args)
        return _ex(f"etime_v({a.code}, {b.code})", REAL)
    if name == "isspace" and nargs == 1:
        x = self.expr(args[0])
        if x.t.base != "char" or x.t.rank != 0:
            raise TranslateError("isspace is supported for a string")
        c = f"char_codes({x.code})"
        return _ex(f"({c} == 32 .or. ({c} >= 9 .and. {c} <= 13))", T("bool", 1, "row"))
    if name == "strjust" and nargs in (1, 2):
        x = self.expr(args[0])
        mode = args[1].value if nargs == 2 and _is_str(args[1]) else "right"
        if x.t.base != "char" or x.t.rank != 0 or mode not in ("left", "right"):
            raise TranslateError("strjust is supported for a string, 'left' or 'right'")
        # leading (trailing) blanks move to the other end
        return _ex(f"{'adjustl' if mode == 'left' else 'adjustr'}({x.code})", CHAR)
    if name == "perms" and nargs == 1:
        v = self.to_real(self.to_num(self.expr(args[0])))
        if v.t.rank == 0:
            v = _ex(f"[{v.code}]", vec("real"))
        return _ex(f"perms_m({v.code})", mat("real"))
    if name == "peaks" and nargs <= 1:
        n = self.to_int(self.expr(args[0])).code if nargs == 1 else "49"
        return _ex(f"peaks_m({n})", mat("real"))
    if name == "nargchk" and nargs >= 3:
        lo, hi, na = (self.to_real(self.to_num(self.expr(a))) for a in args[:3])
        return _ex(f"nargchk_s({lo.code}, {hi.code}, {na.code})", CHAR)
    if name == "sub2ind" and nargs == 3:
        # i + (j - 1) * dims(1), element by element
        d = args[0]
        if isinstance(d, A.Matrix) and len(d.rows) == 1 and len(d.rows[0]) >= 1:
            m = d.rows[0][0]
        else:
            m = A.Index(d, [A.Num("1")])
        e = A.BinOp("+", args[1], A.BinOp(".*", A.BinOp("-", args[2], A.Num("1")), m))
        return self.expr(e)
    if name == "accumarray" and nargs in (2, 3):
        exs = [self.expr(a) for a in args]
        if any(not e.t.known for e in exs):
            return unknown()
        k, v = (self.to_real(self.to_num(e)) for e in exs[:2])
        if k.t.rank == 2 or v.t.rank == 2:
            if self.mode == "emit":
                raise TranslateError("accumarray is supported with a vector of subscripts")
            return _ex("[real(dp) ::]", vec("real", "col"))
        k, v = (_ex(f"[{e.code}]", vec("real")) if e.t.rank == 0 else e for e in (k, v))
        n = "0"
        if nargs == 3:
            sz = args[2]
            if isinstance(sz, A.Matrix) and len(sz.rows) == 1 and len(sz.rows[0]) == 2 \
                    and isinstance(sz.rows[0][1], A.Num) and sz.rows[0][1].text == "1":
                n = self.to_int(self.expr(sz.rows[0][0])).code
            else:
                raise TranslateError("accumarray is supported with a size [n, 1]")
        return _ex(f"accum_sum({k.code}, {v.code}, {n})", vec("real", "col"))
    if name in ("delaunay", "delaunayn", "dsearchn", "dsearch"):
        exs = [self.expr(a) for a in args]
        if any(not e.t.known for e in exs):
            return unknown()
    if name == "delaunay" and nargs == 2:
        x, y = (self.to_real(self.to_num(e)) for e in exs[:2])
        x, y = (_ex(f"reshape({e.code}, [size({e.code})])", vec("real", "col"))
                if e.t.rank == 2 else e for e in (x, y))
        return _ex(f"delaunay2({x.code}, {y.code})", mat("real"))
    if name in ("delaunay", "delaunayn") and nargs == 2 and exs[0].t.rank == 2 \
            and exs[1].t.base in ("cell", "char"):
        # Qhull options (a cell of strings, or a string) are ignored
        return builtin(self, name, args[:1])
    if name in ("delaunay", "delaunayn") and nargs == 1:
        p = self.to_real(self.to_num(exs[0]))
        if p.t.rank != 2:
            raise TranslateError(f"{name} needs a matrix of points")
        return _ex(f"delaunayn_m({p.code})", mat("real"))
    if name == "dsearchn" and nargs in (2, 3):
        x = self.to_real(self.to_num(exs[0]))
        xi = self.to_real(self.to_num(exs[-1]))
        x, xi = (_ex(f"reshape({e.code}, [size({e.code}), 1])", mat("real")) if e.t.rank == 1
                 else _ex(f"reshape([{e.code}], [1, 1])", mat("real")) if e.t.rank == 0 else e
                 for e in (x, xi))
        return _ex(f"dsearchn_m({x.code}, {xi.code})", vec("real", "col"))
    if name == "dsearch" and nargs == 5:
        cols = [self.to_real(self.to_num(exs[i])) for i in (0, 1, 3, 4)]
        cols = [_ex(f"[{c.code}]", vec("real")) if c.t.rank == 0 else
                _ex(f"reshape({c.code}, [size({c.code})])", vec("real")) if c.t.rank == 2 else c
                for c in cols]
        x = f"reshape([{cols[0].code}, {cols[1].code}], [size({cols[0].code}), 2])"
        xi = f"reshape([{cols[2].code}, {cols[3].code}], [size({cols[2].code}), 2])"
        return _ex(f"dsearchn_m({x}, {xi})", vec("real", "col"))
    if name == "warning" and nargs >= 1 and _is_str(args[0]) \
            and args[0].value in ("off", "on", "query"):
        # the saved state: a placeholder, since warnings are not switched here
        return _ex("0.0_dp", REAL)
    if name == "axis" and not args:
        # the limits of the reference runs' stand-in axis.m (no plot is drawn)
        return _ex("[0.0_dp, 1.0_dp, 0.0_dp, 1.0_dp]", T("real", 1, "row"))
    if name in NOOP_FUNCS:
        if name in ("plot", "plot3", "fill", "fill3", "patch", "axes", "figure", "line", "text",
                    "surf", "mesh", "contour", "bar", "scatter", "scatter3", "semilogx", "semilogy",
                    "loglog", "title", "xlabel", "ylabel", "legend", "colorbar", "image",
                    "imagesc", "quiver", "trisurf", "trimesh", "triplot", "subplot", "gca", "gcf",
                    "axis", "hist", "histogram", "area", "stairs", "stem", "errorbar", "polar", "getframe",
                    "pie", "rectangle", "annotation", "light", "colormap", "jet", "hsv",
                    "gray", "contrast", "hot", "cool", "parula", "prism", "bone", "copper", "pink",
                    "uicontrol", "uimenu", "uipanel", "axes", "odeplot", "odephas2", "odephas3"):
            # a graphics handle: drawing is not translated
            return _ex("0.0_dp", REAL)
        raise TranslateError(f"{name} does not return a value")

    # ---- constructors with size arguments
    if name in ("zeros", "ones") and len([a for a in args if not _is_str(a)]) == 3:
        d3 = [self.to_int(self.to_num(self.expr(a))).code for a in args if not _is_str(a)]
        return _ex(f"{name}3({', '.join(d3)})", T("real", 3))
    if name in ("zeros", "ones") and len(args) == 1 and isinstance(args[0], A.Index) \
            and isinstance(args[0].base, A.Id) and args[0].base.name == "size" \
            and len(args[0].args) == 1:
        # zeros(size(A)) with A three-dimensional
        ex = self.expr(args[0].args[0])
        if ex.t.rank == 3:
            v = ex.code
            return _ex(f"{name}3(size({v}, 1), size({v}, 2), size({v}, 3))", T("real", 3))
    if name in ("zeros", "ones") and len(args) == 1 and isinstance(args[0], A.Matrix) \
            and len(args[0].rows) == 1:
        # zeros([size(A), p]): three dimensions known from the literal's parts
        parts = []
        for el in args[0].rows[0]:
            if isinstance(el, A.Index) and isinstance(el.base, A.Id) and el.base.name == "size" \
                    and len(el.args) == 1:
                ex = self.expr(el.args[0])
                if ex.t.rank != 2:
                    parts = None
                    break
                parts += [f"size({ex.code}, 1)", f"size({ex.code}, 2)"]
            else:
                ex = self.expr(el)
                if ex.t.rank != 0:
                    parts = None
                    break
                parts.append(self.to_int(self.to_num(ex)).code)
        if parts is not None and len(parts) == 3:
            return _ex(f"{name}3({', '.join(parts)})", T("real", 3))
    if name in ("zeros", "ones"):
        return _array_ctor(self, name, args, "real", "0.0_dp" if name == "zeros" else "1.0_dp")
    if name in ("rand", "randn") and len(args) == 3 and not any(_is_str(a) for a in args):
        # a 3-D array: Octave fills it in column order, as the reshaped matrix
        self.uses_rng = True
        d3 = [self.to_int(self.to_num(self.expr(a))).code for a in args]
        return _ex(f"reshape({name}({d3[0]}, ({d3[1]}) * ({d3[2]})), [{', '.join(d3)}])",
                   T("real", 3))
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
            if orient == "col":
                return _ex(f"eye({dims[0]}, 1)", mat("real"))
            return _ex(f"eye(1, {dims[0]})", mat("real"))
        return _ex(f"eye({', '.join(dims)})", mat("real"))
    if name == "weekday" and nargs in (1, 2) and not _is_str(args[0]):
        # Octave's weekday.m: mod(d - 733048, 7), 0 meaning 7 (1 is Sunday)
        x = self.to_real(self.to_num(self.expr(args[0])))
        return _ex(f"(modulo(real(floor({x.code}), dp) - 733049.0_dp, 7.0_dp) + 1.0_dp)",
                   T("real", x.t.rank, x.t.orient))
    if name == "datenum" and nargs == 1 and _is_str(args[0]):
        # a literal date: mm/dd/yyyy or yyyy-mm-dd (the day number worked out here)
        import datetime
        m = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*", args[0].value)
        m2 = re.fullmatch(r"\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*", args[0].value)
        try:
            if m:
                d = datetime.date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
            elif m2:
                d = datetime.date(int(m2.group(1)), int(m2.group(2)), int(m2.group(3)))
            else:
                d = None
        except ValueError:
            d = None
        if d is not None:
            return _ex(f"{d.toordinal() + 366}.0_dp", REAL)
    if name == "datenum" and 1 <= nargs <= 6 and not _is_str(args[0]):
        xs = [self.expr(a) for a in args]
        if not all(x.t.known for x in xs):
            return unknown()
        xs = [self.to_real(self.to_num(x)) for x in xs]
        if nargs == 1:
            v = xs[0]
            if v.t.rank == 0:
                return v                          # a date number already
            if v.t.rank == 1:
                return _ex(f"datenum_v({v.code})", REAL)
            raise TranslateError("datenum of a matrix is not supported")
        if any(x.t.rank for x in xs):
            raise TranslateError("datenum with array arguments is not supported")
        parts = [x.code for x in xs] + ["1.0_dp"] * 0
        while len(parts) < 3:
            parts.append("1.0_dp")
        while len(parts) < 6:
            parts.append("0.0_dp")
        return _ex(f"datenum_ymd({', '.join(parts)})", REAL)
    if name == "rgb2gray" and nargs == 1:
        x = self.expr(args[0])
        if not x.t.known:
            return unknown()
        x = self.to_real(self.to_num(x))
        if x.t.rank == 3:
            v = x.code
            return _ex(f"(0.298936021293775_dp * {v}(:, :, 1) + 0.587043074451121_dp * {v}(:, :, 2)"
                       f" + 0.114020904255103_dp * {v}(:, :, 3))", mat("real"))
        return x
    if name == "spconvert" and nargs == 1:
        x = self.expr(args[0])
        if not x.t.known:
            return unknown()
        return _ex(f"spconvert_m({self.as_matrix(self.to_real(self.to_num(x)))})", mat("real"))
    if (name == "pchip" and nargs == 3) or (name == "interp1" and nargs == 4 and _is_str(args[3])
                                             and args[3].value.lower() in ("pchip", "cubic")):
        es = [self.expr(v) for v in args[:3]]
        if any(not e.t.known for e in es):
            return unknown()
        x, y, xi = (self.to_real(self.to_num(e)) for e in es)
        if y.t.rank == 2 or x.t.rank == 2:
            raise TranslateError(f"{name} is supported for vectors")
        xc = xi.code if xi.t.rank == 1 else f"[{xi.code}]" if xi.t.rank == 0 else \
            f"reshape({xi.code}, [size({xi.code})])"
        code = f"pchip_v({_vec_of(self, x)}, {_vec_of(self, y)}, {xc})"
        if xi.t.rank == 0:
            return _ex(f"scalar_of({code})", REAL)
        if xi.t.rank == 2:
            return _ex(f"reshape({code}, shape({xi.code}))", xi.t)
        return _ex(code, xi.t)
    if name == "regexprep" and nargs >= 3:
        sx, px, rx = (self.expr(v) for v in args[:3])
        if not (sx.t.known and px.t.known and rx.t.known):
            return unknown()
        if not all(x.t.base == "char" for x in (sx, px, rx)):
            raise TranslateError("regexprep is supported for a string, a pattern and a replacement")
        once, icase = False, False
        for a in args[3:]:
            if not _is_str(a) or a.value.lower() not in ("once", "ignorecase", "matchcase"):
                raise TranslateError("regexprep: only the 'once' and 'ignorecase' options are supported")
            if a.value.lower() == "once":
                once = True
            elif a.value.lower() == "ignorecase":
                icase = True
        return _ex(f"regexprep_s({sx.code}, {px.code}, {rx.code}, "
                   f"{'.true.' if once else '.false.'}, {'.true.' if icase else '.false.'})", CHAR)
    if name in ("regexp", "regexpi"):
        o = _regexp_options(self, name, args)
        if o is None:
            return unknown()
        scode, pcode, outs, icase, once = o
        return _regexp_output(self, outs[0] if outs else "start", scode, pcode, icase, once)
    if name in ("dec2hex", "bin2dec", "hex2dec", "isdigit", "isletter", "isalpha",
                "rindex", "substr", "postpad", "prepad", "isupper", "islower", "isalnum",
                "ispunct"):
        es = [self.expr(v) for v in args]
        if any(not e.t.known for e in es):
            return unknown()
        if name == "dec2hex" and nargs == 1:
            return _ex(f"dec2hex_s({self.to_real(self.to_num(es[0])).code})", CHAR)
        if name in ("bin2dec", "hex2dec") and nargs == 1 and es[0].t.base == "char" \
                and es[0].t.rank == 0:
            base = 2 if name == "bin2dec" else 16
            return _ex(f"base2dec_s({es[0].code}, {base})", REAL)
        if name in ("isdigit", "isletter", "isalpha", "isupper", "islower", "isalnum",
                    "ispunct") and nargs == 1 and es[0].t.base == "char":
            which = {"isdigit": 1, "isletter": 2, "isalpha": 2, "isupper": 3, "islower": 4,
                     "isalnum": 5, "ispunct": 6}[name]
            return _ex(f"char_class_v({es[0].code}, {which})", T("bool", 1, "row"))
        if name == "rindex" and nargs == 2 and all(e.t.base == "char" for e in es):
            return _ex(f"real(index({es[0].code}, {es[1].code}, back=.true.), dp)", REAL)
        if name == "substr" and nargs in (2, 3) and es[0].t.base == "char":
            off = self.to_int(es[1]).code
            if nargs == 2:
                return _ex(f"{es[0].code}({off}:)", CHAR)
            ln = self.to_int(es[2]).code
            return _ex(f"{es[0].code}({off}:{off} + {ln} - 1)", CHAR)
        if name in ("postpad", "prepad") and nargs in (2, 3):
            x = self.to_real(self.to_num(es[0]))
            if x.t.rank != 1:
                raise TranslateError(f"{name} is supported for vectors")
            c = self.to_real(self.to_num(es[2])).code if nargs == 3 else "0.0_dp"
            return _ex(f"{name}_v({x.code}, {self.to_int(es[1]).code}, {c})", x.t)
        raise TranslateError(f"unsupported use of {name}")
    if name == "ostrsplit" and nargs in (2, 3):
        sx, sep = self.expr(args[0]), self.expr(args[1])
        if not (sx.t.known and sep.t.known):
            return unknown()
        strip = ".false."
        if nargs == 3:
            strip = self.to_bool(self.expr(args[2])).code
        return _ex(f"ostrsplit_c({sx.code}, {sep.code}, {strip})", T("cell", 1, "row", None, CHAR))
    if name == "rot90" and nargs in (1, 2):
        a = self.expr(args[0])
        if not a.t.known:
            return unknown()
        k = 1
        if nargs == 2:
            kn = args[1]
            neg = isinstance(kn, A.UnOp) and kn.op == "-"
            num = kn.operand if neg else kn
            if not (isinstance(num, A.Num) and num.is_int):
                if a.t.rank == 2 and a.t.base in ("real", "int", "bool"):
                    # a number of turns known only at run time
                    kx = self.to_real(self.to_num(self.expr(kn))).code
                    return _ex(f"rot90_m({self.to_real(self.to_num(a)).code}, {kx})", mat("real"))
                raise TranslateError("rot90 needs a literal number of turns")
            k = int(num.text) * (-1 if neg else 1)
        k %= 4
        if k == 0:
            return a
        line = getattr(args[0], "line", 0)
        base = args[0]
        if k == 1:
            node = A.Index(A.Id("flipud", line), [A.Postfix(op=".'", operand=base, line=line)], line)
        elif k == 2:
            node = A.Index(A.Id("fliplr", line), [A.Index(A.Id("flipud", line), [base], line)], line)
        else:
            node = A.Postfix(op=".'", operand=A.Index(A.Id("flipud", line), [base], line), line=line)
        return self.expr(node)
    if name == "factor" and nargs == 1:
        n = self.expr(args[0])
        if not n.t.known:
            return unknown()
        if n.t.rank != 0:
            raise TranslateError("factor of an array is not supported")
        return _ex(f"factor_v({self.to_real(self.to_num(n)).code})", vec("real", "row"))
    if name == "cumtrapz" and nargs in (1, 2):
        es = [self.expr(v) for v in args]
        if any(not e.t.known for e in es):
            return unknown()
        y = self.to_real(self.to_num(es[-1]))
        if y.t.rank != 1:
            raise TranslateError("cumtrapz is supported for vectors")
        x = f"colon(1.0_dp, real(size({y.code}), dp))" if nargs == 1 else \
            _vec_of(self, es[0])
        return _ex(f"cumtrapz_v({x}, {y.code})", y.t)
    if name == "conv" and nargs in (2, 3):
        a, b = self.expr(args[0]), self.expr(args[1])
        if not (a.t.known and b.t.known):
            return unknown()
        shape = "full"
        if nargs == 3:
            if not _is_str(args[2]) or args[2].value.lower() not in ("full", "same", "valid"):
                raise TranslateError("conv: SHAPE must be 'full', 'same' or 'valid'")
            shape = args[2].value.lower()
        ao = a.t.orient if a.t.rank == 1 else None
        bo = b.t.orient if b.t.rank == 1 else None
        if shape == "full":
            if a.t.rank == 0 and b.t.rank == 0:
                o = "row"
            elif a.t.rank == 0:
                o = bo or "row"
            elif b.t.rank == 0:
                o = ao or "row"
            elif ao == bo:
                o = ao or "row"
            else:
                raise TranslateError("conv of a row and a column vector is not supported")
        else:
            o = ao or "row"
        return _ex(f'conv_v({_vec_of(self, a)}, {_vec_of(self, b)}, "{shape}")', vec("real", o))
    if name == "filter" and nargs == 3:
        b, a, x = (self.expr(v) for v in args)
        if not (a.t.known and b.t.known and x.t.known):
            return unknown()
        if x.t.rank == 2:
            raise TranslateError("filter of a matrix is supported only for vectors")
        o = x.t.orient if x.t.rank == 1 else "row"
        code = f"filter_v({_vec_of(self, b)}, {_vec_of(self, a)}, {_vec_of(self, x)})"
        if x.t.rank == 0:
            return _ex(f"scalar_of({code})", REAL)
        return _ex(code, vec("real", o))
    if name == "eval" and nargs == 1:
        # v = eval(text): the value of an expression of numbers (no variables), by the
        # run-time formula evaluator
        tx = self.expr(args[0])
        if tx.t.base == "char":
            return _ex(f"eval_num({tx.code})", REAL)
    if name == "o2f_narrow" and nargs == 1:
        # (from imag_sqrt_program) a complex scalar whose imaginary part is zero
        # becomes real in Octave: its imaginary part is then +0
        x = self.expr(args[0])
        if x.t.known and x.t.base == "complex" and x.t.rank == 0:
            return _ex(f"narrow_z({x.code})", COMPLEX)
        return x
    if name == "get":
        # a graphics property: the reference runs' stand-in (tools/octave_noplot/get.m)
        # gives [], as drawing is not translated
        return _ex("reshape([real(dp) ::], [0, 0])", mat("real"))
    if name == "license":
        # Octave 6: license() names its license; license('test', toolbox) is false
        # except for 'octave'
        if nargs == 0:
            return _ex('"GNU General Public License"', CHAR)
        if nargs == 2 and _is_str(args[0]) and args[0].value == "test":
            yes = _is_str(args[1]) and args[1].value.lower() == "octave"
            return _ex(".true." if yes else ".false.", BOOL)
    if name == "quad2d" and nargs >= 5:
        # quad2d(f, xa, xb, ya, yb): limits for y that are numbers become functions of x
        def limit_fn(k):
            a = args[k]
            if isinstance(a, (A.AnonFunc, A.FuncHandle)):
                return self.handle_arg(a, (REAL,))
            if isinstance(a, A.Id):
                sc, t = self.lookup_var(a.name)
                if sc is not None and t.base == "func":
                    return self.handle_arg(a, (REAL,))
            key = ("quad2d_limit", id(a), id(self.scope))
            node = self.handle_cache.get(key)
            if node is None:
                self.anon_uid += 1
                node = self.handle_cache[key] = A.AnonFunc(params=["x__q2"], body=a, line=a.line,
                                                         uid=self.anon_uid)
            return self.handle_arg(node, (REAL,))
        fproc = self.handle_arg(args[0], (REAL, REAL))
        xa, xb = (self.to_real(self.to_num(self.expr(x))) for x in args[1:3])
        ya, yb = limit_fn(3), limit_fn(4)
        if "?" in (fproc, ya, yb):
            return unknown()
        return _ex(f"quad2d_h({fproc}, {xa.code}, {xb.code}, {ya}, {yb})", REAL)
    if name == "givens" and nargs == 2:
        a, b = (self.to_real(self.to_num(self.expr(x))) for x in args)
        return _ex(f"givens_m({a.code}, {b.code})", mat("real"))
    if name == "planerot" and nargs == 1:
        x = self.to_real(self.to_num(self.expr(args[0])))
        tg = self.temp_for(mat("real"))
        ty = self.temp_for(vec("real", "col"))
        xc = x.code if x.t.rank == 1 else f"reshape({x.code}, [size({x.code})])"
        self.pre.append(f"call planerot_sub({xc}, {tg}, {ty})")
        return _ex(tg, mat("real"))
    if name == "invhilb" and nargs == 1:
        n = self.to_real(self.to_num(self.expr(args[0])))
        return _ex(f"invhilb_m({n.code})", mat("real"))
    if name == "ellipj" and nargs == 2:
        u, m = (self.to_real(self.to_num(self.expr(a))) for a in args)
        if not (u.t.known and m.t.known):
            return unknown()
        rank = max(u.t.rank, m.t.rank)
        if rank > 1 or (u.t.rank and m.t.rank and u.t.orient != m.t.orient):
            raise TranslateError("ellipj is supported for scalars and vectors")
        t = REAL if rank == 0 else (u.t if u.t.rank else m.t)
        return _ex(f"ellipj_sn({u.code}, {m.code})", t)
    if name == "ellipke" and nargs == 1:
        x = self.to_real(self.to_num(self.expr(args[0])))
        if not x.t.known:
            return unknown()
        tk = self.temp_for(vec("real", "row"))
        te = self.temp_for(vec("real", "row"))
        xc = f"[{x.code}]" if x.t.rank == 0 else x.code
        self.pre.append(f"call ellipke_sub({xc}, {tk}, {te})")
        return _ex(f"{tk}(1)", REAL) if x.t.rank == 0 else _ex(tk, x.t)
    if name == "gmres":
        # x = gmres(...): the other outputs go to temporaries
        outs = _gmres_call(self, args, 1)
        if outs[0] == "exprs":
            return outs[1][0]
        _, fn, argc, types = outs
        tmps = [self.temp_for(t) for t in types]
        self.pre.append(f"call {fn}({', '.join(argc + tmps)}, verbose=.true.)")
        return _ex(tmps[0], types[0])
    if name == "deconv" and nargs == 2:
        ys, a = (self.expr(v) for v in args)
        if not (ys.t.known and a.t.known):
            return unknown()
        o = ys.t.orient if ys.t.rank == 1 else "row"
        tq = self.temp_for(vec("real", o))
        tr = self.temp_for(vec("real", o))
        self.pre.append(f"call deconv_v({_vec_of(self, ys)}, {_vec_of(self, a)}, {tq}, {tr})")
        return _ex(tq, vec("real", o))
    if name == "hsv2rgb" and nargs == 1:
        x = self.expr(args[0])
        if not x.t.known:
            return unknown()
        x = self.to_real(self.to_num(x))
        if x.t.rank != 2:
            raise TranslateError("hsv2rgb is supported for an n x 3 matrix")
        return _ex(f"hsv2rgb_m({x.code})", mat("real"))
    if name == "eigs" and 1 <= nargs <= 3:
        # Octave's eigs.m for a small matrix: eig, then the k eigenvalues SIGMA asks
        # for (ARPACK, for larger matrices, is not available here)
        x = self.expr(args[0])
        if not x.t.known:
            return unknown()
        if x.t.base == "complex" or x.t.rank != 2:
            raise TranslateError("eigs is supported for a real matrix only")
        x = self.to_real(self.to_num(x))
        k = self.to_int(self.expr(args[1])).code if nargs >= 2 else "-1"
        code, sig = "lm", "0.0_dp"
        if nargs == 3:
            if _is_str(args[2]):
                code = args[2].value.lower()
                if code not in ("lm", "sm", "la", "sa", "lr", "sr", "li", "si"):
                    raise TranslateError(f"eigs: SIGMA '{args[2].value}' is not supported")
            else:
                code, sig = "nu", self.to_real(self.expr(args[2])).code
        return _ex(f'eigs_small({x.code}, {k}, "{code}", {sig})', vec("complex", "col"))
    if name == "o2f_eig_c" and nargs == 1:
        x = self.expr(args[0])
        if not x.t.known:
            return unknown()
        if x.t.base == "complex":
            return _ex(f"eig_zg({x.code})", vec("complex", "col"))
        x = self.to_real(self.to_num(x))
        return _ex(f"eig_c({self.as_matrix(x)})", vec("complex", "col"))
    if name == "o2f_sqdist" and nargs == 2:
        # sum((A(i,:) - B(j,:)).^2) for every i, j (from a permute/bsxfun idiom)
        a, b = (self.to_real(self.to_num(self.expr(x))) for x in args)
        if not _need([a, b]):
            return unknown()
        return _ex(f"sqdist_m({self.as_matrix(a)}, {self.as_matrix(b)})", mat("real"))
    if name == "o2f_row2col" and nargs == 1:
        # if size(x, 1) == 1, x = x'; end: a vector becomes a column, a matrix is
        # transposed only when it has one row
        x = self.expr(args[0])
        if not x.t.known:
            return unknown()
        if x.t.rank == 0 or x.t.base == "char":
            return x
        if x.t.rank == 1:
            return _ex(x.code, T(x.t.base, 1, "col"), x.prec)
        x = self.to_real(self.to_num(x))
        return _ex(f"row2col_m({x.code})", mat("real"))
    if name == "o2f_scalar_of" and nargs == 1:
        # internal: the one value of a one-element array (for handles that must
        # return a scalar)
        x = self.expr(args[0])
        if not x.t.known:
            return unknown()
        x = self.to_real(self.to_num(x))
        if x.t.rank == 0:
            return x
        return _ex(f"scalar_of({x.code})", REAL)
    if name == "pinv" and nargs == 1:
        x = self.to_real(self.to_num(self.expr(args[0])))
        if not _need([x]):
            return unknown()
        return _ex(f"pinv_m({self.as_matrix(x)})", mat("real"))
    if name == "expint" and nargs == 1:
        x = self.to_real(self.to_num(self.expr(args[0])))
        if not _need([x]):
            return unknown()
        return _ex(f"expint_e1({x.code})", x.t)
    if name == "betainc" and nargs == 3:
        x, a, b = (self.to_real(self.to_num(self.expr(v))) for v in args)
        if not _need([x, a, b]):
            return unknown()
        r = max((x, a, b), key=lambda v: v.t.rank)
        return _ex(f"betainc_r({x.code}, {a.code}, {b.code})", r.t)
    if name == "besselk" and nargs == 2:
        nu, x = (self.to_real(self.to_num(self.expr(a))) for a in args)
        if not _need([nu, x]):
            return unknown()
        if nu.t.rank != 0:
            raise TranslateError("besselk with an array of orders is not supported")
        return _ex(f"besselk_nu({nu.code}, {x.code})", x.t)
    if name == "besseli" and nargs == 2:
        nu, x = (self.to_real(self.to_num(self.expr(a))) for a in args)
        if not _need([nu, x]):
            return unknown()
        if nu.t.rank != 0:
            raise TranslateError("besseli with an array of orders is not supported")
        return _ex(f"besseli_nu({nu.code}, {x.code})", x.t)
    if name in ("besselj", "bessely") and nargs == 2:
        nu, x = self.expr(args[0]), self.expr(args[1])
        if x.t.base == "complex" and x.t.rank <= 1:
            # complex with a zero imaginary part is real in Octave
            x = _ex(f"narrow_real({x.code})", T("real", x.t.rank, x.t.orient))
        x = self.to_real(self.to_num(x))
        if not _need([nu, x]):
            return unknown()
        if nu.t.rank != 0:
            raise TranslateError(f"{name} with an array of orders is not supported")
        if nu.t.base == "real" and name == "besselj":
            return _ex(f"besselj_nu({nu.code}, {x.code})", x.t)
        if nu.t.base == "real":
            # an integer order is required by the Fortran intrinsics
            n = f"order_int({nu.code})"
        else:
            n = self.to_int(nu).code
        fn = "bessel_jn" if name == "besselj" else "bessel_yn"
        return _ex(f"{fn}({n}, {x.code})", x.t)
    if name == "odeset":
        # odeset('RelTol', r, 'AbsTol', a, 'MaxStep', m, 'InitialStep', h): those four,
        # as a vector (NaN where not given); other options are ignored
        keys = {"reltol": 0, "abstol": 1, "maxstep": 2, "initialstep": 3}
        vals = ["nan"] * 4
        ignored = []
        for k in range(0, nargs - 1, 2):
            if not _is_str(args[k]):
                ignored.append("?")
                continue
            key = args[k].value.lower()
            if key in keys:
                vals[keys[key]] = self.to_real(self.to_num(self.expr(args[k + 1]))).code
            else:
                ignored.append(args[k].value)
        if ignored:
            self.warn(f"odeset options ignored: {', '.join(ignored)}")
        return _ex(f"[{', '.join(vals)}]", vec("real", "row"))
    if name == "optimset" and nargs == 0:
        return _ex("0", INT)        # default options
    if name == "optimset":
        # optimset([old,] 'TolX', t, 'TolFun', f, 'MaxIter', m, 'MaxFunEvals', n): those
        # four as a vector (NaN where not given); other options are ignored
        keys = {"tolx": 0, "tolfun": 1, "maxiter": 2, "maxfunevals": 3}
        k0 = 0
        base = None
        if nargs % 2 == 1:
            k0 = 1
            if not _is_str(args[0]):
                b = self.expr(args[0])
                if b.t.known and b.t.rank == 1:
                    base = self.to_real(b).code
        vals = [f"{base}({i + 1})" if base else "nan" for i in range(4)]
        ignored = []
        for k in range(k0, nargs - 1, 2):
            if not _is_str(args[k]):
                ignored.append("?")
                continue
            key = args[k].value.lower()
            if key in keys:
                vals[keys[key]] = self.to_real(self.to_num(self.expr(args[k + 1]))).code
            else:
                ignored.append(args[k].value)
        if ignored:
            self.warn(f"optimset options ignored: {', '.join(ignored)}")
        return _ex(f"[{', '.join(vals)}]", vec("real", "row"))
    if name in ODE_SOLVERS and nargs >= 3 and "deval" not in self.functions:
        # sol = ode45(...): a solution structure, which Octave 6 can only pass to deval,
        # a function it does not have (the program stops there)
        self.warn(f"sol = {name}(...) is a placeholder: only deval uses it, which Octave 6 lacks")
        return _ex("0.0_dp", REAL)
    if name in ODE_SOLVERS:
        raise TranslateError(f"{name} is supported as [t, y] = {name}(f, tspan, y0)")
    if name == "randperm" and nargs in (1, 2):
        self.uses_rng = True
        n = self.to_int(self.expr(args[0])).code
        m = f", {self.to_int(self.expr(args[1])).code}" if nargs == 2 else ""
        return _ex(f"randperm({n}{m})", vec("int", "row"))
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

    if name == "cat" and nargs >= 3 and isinstance(args[0], A.Num) and args[0].text == "3":
        # pages stacked along the third dimension
        parts = [self.to_real(self.to_num(e)) for e in [self.expr(a) for a in args[1:]]]
        mats = []
        for p_ in parts:
            if p_.t.rank == 3:
                raise TranslateError("cat(3, ...) of 3-D arrays is not supported")
            mats.append(_ex(self.as_matrix(p_), mat("real")))
        first = mats[0].code
        flat = ", ".join(f"reshape({m.code}, [size({m.code})])" for m in mats)
        return _ex(f"reshape([{flat}], [size({first}, 1), size({first}, 2), {len(mats)}])",
                   T("real", 3))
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
    if name == "toc" and nargs == 1:
        return _ex(f"toc_id({self.to_real(self.to_num(self.expr(args[0]))).code})", REAL)
    if name == "toc":
        return _ex("toc()", REAL)
    if name == "tic":
        return _ex("tic_id()", REAL)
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
    if name == "version" and nargs == 1 and _is_str(args[0]) and args[0].value == "-release":
        return _ex('""', CHAR)          # Octave has no MATLAB release name
    if name == "version" and nargs == 0:
        return _ex('"6.2.0"', CHAR)
    if name == "nargin" or name == "nargout":
        raise TranslateError(f"{name} used outside a function")
    if name == "linspace":
        exs = [self.expr(a) for a in args]
        if not _need(exs):
            return unknown()
        exs = [self.range_bound(self.to_num(x)) for x in exs]    # scalars (first elements)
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

    # a reduction of a matrix without a dimension works along its first dimension
    # that is not 1 (a matrix of one row is reduced along the row): the matrix is
    # passed transposed when it has one row, and a result of its shape transposed back
    if name in ("norm", "length", "numel", "isempty") and nargs == 1 \
            and not isinstance(args[0], A.Pre):
        from .translator import Ex
        x = self.expr(args[0])
        if x.t.known and x.t.rank == 2 and x.t.orient == "vec" and name == "norm":
            # a matrix known to be a row or a column: the vector 2-norm
            return _builtin(self, name, [A.Pre(Ex(f"reshape({x.code}, [size({x.code})])",
                                                  T(x.t.base, 1, "col")))])
    if name == "sum" and nargs in (1, 2) and self.is_sparse_node(args[0]) \
            and (nargs == 1 or isinstance(args[1], A.Num) and args[1].text in ("1", "2")):
        # the sum of a sparse matrix is a sparse row (or column)
        self.sparse_ok(args[0])
        x = self.expr(args[0])
        if x.t.base == "sparse":
            return _ex(f"sp_sum({x.code}, {args[1].text if nargs == 2 else '1'})", SPARSE)
        args = [A.Pre(x)] + list(args[1:])
        nargs = len(args)
    if name in _FIRST_DIM_REDUCE | _FIRST_DIM_SHAPED and nargs == 1 \
            and not isinstance(args[0], A.Pre):
        from .translator import Ex
        x = self.expr(args[0])
        if x.t.known and x.t.rank == 2 and x.t.base in ("int", "real", "bool"):
            if not re.fullmatch(r"\w+", x.code):
                tmp = self.temp_for(x.t)
                self.pre.append(f"{tmp} = {x.code}")
                x = Ex(tmp, x.t)
            if x.t.orient == "vec" and name in _FIRST_DIM_REDUCE:
                # a matrix known to be a row or a column: reduced as a vector
                flat = Ex(f"reshape({x.code}, [size({x.code})])", T(x.t.base, 1, "col"))
                return _builtin(self, name, [A.Pre(flat)])
            r = _builtin(self, name, [A.Pre(Ex(f"first_dim({x.code})", x.t))])
            if name in _FIRST_DIM_SHAPED and r.t.known and r.t.rank == 2:
                return Ex(f"first_dim_back({r.code}, {x.code})", r.t)
            return r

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

    if any(x.t.base == "complex" for x in exs) and name in ("round", "fix", "floor", "ceil") \
            and nargs == 1:
        # each part is rounded
        fn = {"round": "anint", "fix": "aint", "floor": "floor_r", "ceil": "ceil_r"}[name]
        x = exs[0]
        return _ex(f"cmplx({fn}(real({x.code})), {fn}(aimag({x.code})), kind=dp)", x.t)
    if any(x.t.base == "complex" for x in exs) and name in ("std", "var") and nargs == 1 \
            and exs[0].t.rank == 1:
        # the variance of complex data uses |x - mean|^2
        x = exs[0]
        v = (f"sum(abs({x.code} - sum({x.code}) / size({x.code}))**2) / "
             f"max(size({x.code}) - 1, 1)")
        return _ex(f"sqrt({v})" if name == "std" else v, REAL)
    if name == "eig" and nargs == 1 and exs[0].t.base == "complex" and exs[0].t.rank == 2:
        # a complex matrix that is real or Hermitian: real eigenvalues
        return _ex(f"eig_herm({exs[0].code})", vec("real", "col"))
    if name == "sign" and nargs == 1 and exs[0].t.base == "complex":
        # z / abs(z), and 0 for 0
        z = exs[0]
        return _ex(f"merge({z.code} / merge(1.0_dp, abs({z.code}), abs({z.code}) == 0.0_dp), "
                   f"(0.0_dp, 0.0_dp), abs({z.code}) /= 0.0_dp)", z.t)
    if name == "diag" and nargs in (1, 2) and exs[0].t.base == "complex" and exs[0].t.rank >= 1:
        # the real and imaginary parts separately
        z = exs[0]
        k = f", {self.to_int(exs[1]).code}" if nargs == 2 else ""
        t = mat("complex") if z.t.rank == 1 else vec("complex", "col")
        return _ex(f"cmplx(diag(real({z.code}){k}), diag(aimag({z.code}){k}), kind=dp)", t)
    if any(x.t.base == "complex" for x in exs) and name not in ELEMENTAL_REAL \
            and name not in COMPLEX_OK:
        if not knows_function(name):
            # neither Octave nor the program has it: Octave fails when it is reached
            self.warn(f"'{name}' is undefined: the program stops if it is called")
            return _ex(f'undefined_function("{name}")', REAL)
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
                fn = {"exp": "exp_z87", "log": "log_z87", "sin": "sin_z87",
                      "cos": "cos_z87"}.get(name, name)
                return _ex(f"{fn}({xc.code})", xc.t)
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
            return _ex(f"log2_oct({x.code})", T(base, x.t.rank, x.t.orient))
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
    if name in ("round", "fix") and nargs > 1:
        # Octave 6's round and fix take one argument (print_usage)
        self.warn(f"{name} with two arguments: the program stops if the call is made")
        return _ex(f'invalid_call("{name}")', REAL)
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
        if a.t.base == "int" and b.t.base == "int" and b.lit is not None and b.lit == "0":
            # mod(x, 0) is x and rem(x, 0) NaN in Octave
            if name == "mod":
                return a
            return _ex("nan" if a.t.rank == 0 else f"({self.to_real(a).code}) * nan", T("real", a.t.rank, a.t.orient))
        if a.t.base == "real" or b.t.base == "real":
            # Octave's mod and rem of reals (a quotient within eps of an integer gives 0)
            fn = "mod_oct" if name == "mod" else "rem_oct"
            a, b = self.to_real(a), self.to_real(b)
        if a.t.rank and b.t.rank and a.t.orient != b.t.orient:
            a, b, _ = self.broadcast(a, b, "+")
        t = a.t if a.t.rank >= b.t.rank else b.t
        return _ex(f"{fn}({a.code}, {b.code})", T(a.t.base, t.rank, t.orient))
    if name in ("atan2", "hypot"):
        a, b = self.to_real(self.to_num(exs[0])), self.to_real(self.to_num(exs[1]))
        t = a.t if a.t.rank >= b.t.rank else b.t
        fn = "x87_atan2" if name == "atan2" else name
        return _ex(f"{fn}({a.code}, {b.code})", T("real", t.rank, t.orient))
    if name == "nthroot":
        a, b = self.to_real(exs[0]), self.to_real(exs[1])
        return _ex(f"nthroot({a.code}, {b.code})", T("real", a.t.rank, a.t.orient))
    if name in ("gcd", "lcm"):
        a, b = self.to_int(exs[0]), self.to_int(exs[1])
        t = a.t if a.t.rank >= b.t.rank else b.t
        return _ex(f"{name}({a.code}, {b.code})", T("int", t.rank, t.orient))
    if name == "nchoosek" and nargs == 2 and (
            isinstance(args[0], A.Matrix) and sum(len(r) for r in args[0].rows) >= 2
            or isinstance(args[0], A.Range)):
        # a literal vector: its combinations, one per row
        v = self.to_real(self.to_num(exs[0]))
        if v.t.rank == 2:
            v = _ex(f"reshape({v.code}, [size({v.code})])", vec("real", "row"))
        return _ex(f"nchoosek_rows({v.code}, {self.to_int(exs[1]).code})", mat("real"))
    if name in ("null", "orth") and nargs == 1:
        x = self.to_real(self.to_num(exs[0]))
        if x.t.rank == 1:
            x = _ex(self.as_matrix(x), mat("real"))
        elif x.t.rank == 0:
            x = _ex(f"reshape([{x.code}], [1, 1])", mat("real"))
        return _ex(f"{name}_m({x.code})", mat("real"))
    if name == "vecnorm" and nargs == 1:
        x = self.to_real(self.to_num(exs[0]))
        if x.t.rank == 0:
            return _ex(f"abs({x.code})", REAL)
        if x.t.rank == 1:
            return _ex(f"sqrt(sum({x.code}**2))", REAL)
        return _ex(f"sqrt(sum({x.code}**2, dim=1))", vec("real", "row"))
    if name == "vecnorm" and nargs in (2, 3):
        # vecnorm(X, p, dim) with p 1, 2 or Inf and a literal dim
        pa = args[1]
        if isinstance(pa, A.Num) and pa.text in ("1", "2"):
            p = pa.text
        elif isinstance(pa, A.Id) and pa.name in ("Inf", "inf"):
            p = "inf"
        else:
            raise TranslateError("vecnorm is supported with p = 1, 2 or Inf")
        x = self.to_real(self.to_num(exs[0]))
        if nargs == 3:
            if not (isinstance(args[2], A.Num) and args[2].text in ("1", "2")):
                raise TranslateError("vecnorm needs a literal dimension 1 or 2")
            dim = int(args[2].text)
        else:
            dim = 2 if x.t.rank == 1 and x.t.orient == "row" else 1
        def red(c, d=None):
            ds = f", dim={d}" if d else ""
            return {"1": f"sum(abs({c}){ds})", "2": f"sqrt(sum(({c})**2{ds}))",
                    "inf": f"maxval(abs({c}){ds})"}[p]
        if x.t.rank == 0:
            return _ex(f"abs({x.code})", REAL)
        if x.t.rank == 1:
            # along the vector's length: one value; across it: the absolute values
            along = (dim == 1) == (x.t.orient != "row")
            return _ex(red(x.code), REAL) if along else _ex(f"abs({x.code})", x.t)
        return _ex(red(x.code, dim), vec("real", "row" if dim == 1 else "col"))
    if name == "idivide" and nargs in (2, 3):
        op = "fix"
        if nargs == 3:
            if not _is_str(args[2]) or args[2].value.lower() not in ("fix", "round", "floor", "ceil"):
                raise TranslateError("idivide needs 'fix', 'round', 'floor' or 'ceil'")
            op = args[2].value.lower()
        a, b = (self.to_real(self.to_num(e)) for e in exs[:2])
        fn = {"fix": "aint", "round": "anint", "floor": "floor_r", "ceil": "ceil_r"}[op]
        rank = max(a.t.rank, b.t.rank)
        t = T("real", rank, (a if a.t.rank else b).t.orient) if rank else REAL
        return _ex(f"{fn}({paren(a, P_MUL)} / {paren(b, P_MUL + 1)})", t)
    if name == "interp2" and nargs in (3, 4, 5, 6):
        # bilinear interpolation (Octave's default "linear")
        a = list(args)
        if _is_str(a[-1]):
            if a[-1].value.lower() != "linear":
                raise TranslateError(f"interp2: only the 'linear' method is supported")
            a = a[:-1]
        es = [self.expr(x) for x in a]
        if any(not e.t.known for e in es):
            return unknown()
        es = [self.to_real(self.to_num(e)) for e in es]
        if len(es) == 3:
            z, xi, yi = es
            xs = _ex(f"colon(1.0_dp, real(size({z.code}, 2), dp))", vec("real"))
            ys = _ex(f"colon(1.0_dp, real(size({z.code}, 1), dp))", vec("real"))
        elif len(es) == 5:
            xg, yg, z, xi, yi = es
            xs = _ex(f"{xg.code}(1, :)", vec("real")) if xg.t.rank == 2 else xg
            ys = _ex(f"{yg.code}(:, 1)", vec("real")) if yg.t.rank == 2 else yg
        else:
            raise TranslateError("interp2: give (Z, XI, YI) or (X, Y, Z, XI, YI)")
        if z.t.rank != 2:
            raise TranslateError("interp2 needs a matrix of values")
        if xi.t.rank == 0 and yi.t.rank == 0:
            return _ex(f"scalar_of(interp2_pts({xs.code}, {ys.code}, {z.code}, [{xi.code}], [{yi.code}]))", REAL)
        if xi.t.rank == 1 and yi.t.rank == 1 and xi.t.orient != yi.t.orient:
            if xi.t.orient == "row":
                return _ex(f"interp2_grid({xs.code}, {ys.code}, {z.code}, {xi.code}, {yi.code})", mat("real"))
            return _ex(f"transpose(interp2_grid({xs.code}, {ys.code}, {z.code}, {yi.code}, {xi.code}))", mat("real"))
        if xi.t.rank == 1 and yi.t.rank == 1:
            return _ex(f"interp2_pts({xs.code}, {ys.code}, {z.code}, {xi.code}, {yi.code})", xi.t)
        if xi.t.rank == 2 and yi.t.rank == 2:
            return _ex(f"reshape(interp2_pts({xs.code}, {ys.code}, {z.code}, reshape({xi.code}, "
                       f"[size({xi.code})]), reshape({yi.code}, [size({yi.code})])), shape({xi.code}))",
                       mat("real"))
        raise TranslateError("interp2: XI and YI must have the same shape")
    if name == "nchoosek":
        e0 = exs[0]
        if e0.t.rank == 1 and e0.t.base in ("int", "real"):
            # a one-element vector is a scalar (a longer one would list combinations)
            e0 = _ex(f"scalar_of({self.to_real(e0).code})", REAL)
        e1 = exs[1]
        if e1.t.rank == 1 and e1.t.base in ("int", "real"):
            e1 = _ex(f"scalar_of({self.to_real(e1).code})", REAL)
        a, b = self.to_int(e0), self.to_int(e1)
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
            x = self.to_real(x)
        elif x.t.base == "char":
            x = self.to_real(self.to_num(x))
        if name == "single" and x.t.base == "int":
            x = self.to_real(x)
        if name == "single" and x.t.base == "real":
            # values held in double precision, rounded to single precision here
            return _ex(f"real(real({x.code}, kind(1.0e0)), dp)", x.t)
        return x
    if name == "logical":
        return self.to_bool(exs[0])
    if name == "o2f_dbl" and nargs == 1:
        # internal: a real value (integer-class arithmetic is done in double)
        x = self.expr(args[0])
        if not x.t.known:
            return unknown()
        return self.to_real(self.to_num(x))
    if name == "o2f_sat" and nargs == 3:
        # internal: Octave's integer-class arithmetic rounds and saturates
        x = self.to_real(self.to_num(self.expr(args[0])))
        lo, hi = (self.to_real(self.expr(a)).code for a in args[1:])
        return _ex(f"min({hi}, max({lo}, anint({x.code})))", T("real", x.t.rank, x.t.orient))
    if name in ("int8", "int16", "int32", "uint8", "uint16") and exs[0].t.base != "char":
        lo, hi = {"int8": ("-128", "127"), "uint8": ("0", "255"),
                  "int16": ("-32768", "32767"), "uint16": ("0", "65535"),
                  "int32": ("(-2147483647 - 1)", "2147483647")}[name]
        x = self.to_num(exs[0])
        if x.t.base == "int":
            if name == "int32":
                return x
            return _ex(f"min({hi}, max({lo}, {x.code}))", x.t)
        x = self.to_real(x)
        lor = "-2147483648.0_dp" if name == "int32" else f"{lo}.0_dp"
        return _ex(f"nint(min({hi}.0_dp, max({lor}, {x.code})))",
                   T("int", x.t.rank, x.t.orient))
    if name in ("int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64"):
        x = self.to_num(exs[0])
        if x.t.base == "int":
            return x
        if name in ("int64", "uint32", "uint64"):
            # may not fit in 32 bits: a rounded double
            return _ex(f"anint({self.to_real(x).code})", T("real", x.t.rank, x.t.orient))
        return _ex(f"nint({x.code})", T("int", x.t.rank, x.t.orient))
    if name == "char":
        if exs[0].t.base == "char" and nargs == 1:
            return exs[0]
        a0 = args[0]
        if nargs == 1 and exs[0].t.base == "cell" and isinstance(a0, A.Index) \
                and len(a0.args) == 1:
            # char(c(k)) of a cell of strings: its one string, as c{k}
            sub = self.expr(a0.args[0])
            if sub.t.rank == 0:
                return self.expr(A.CellIndex(a0.base, a0.args, line=a0.line))
        if nargs > 1 and all(x.t.base == "char" and x.t.rank == 0 for x in exs):
            # char(s1, s2, ...): rows padded with blanks
            return self.char_matrix(exs, [[a] for a in args])
        x = self.to_int(self.to_num(exs[0]))
        if x.t.rank == 1 and nargs == 1:
            return _ex(f"codes_to_char({x.code})", CHAR)
        if x.t.rank:
            raise TranslateError("char of a matrix (a character matrix) is not supported")
        from .types import CHAR1
        return _ex(f"achar({x.code})", CHAR1)
    if name in ("max", "min") and any(x.t.base == "complex" for x in exs):
        x = exs[0]
        if nargs != 1 or x.t.rank != 1:
            raise TranslateError(f"{name} of complex values is supported for one vector only")
        # the element of largest (smallest) absolute value
        return _ex(f"{name}_z({x.code})", T("complex"))
    if name in ("max", "min"):
        return _maxmin(self, name, args, exs)[0]
    if name == "mean" and exs[0].t.rank == 3:
        dim = _reduce_dim(self, args)
        x = self.to_real(self.to_num(exs[0]))
        d = 3 if dim == 3 else 1
        if dim not in (None, 1, 3):
            raise TranslateError("mean of a 3-D array needs the dimension 1 or 3")
        return _ex(f"(sum({x.code}, {d}) / size({x.code}, {d}))", mat("real"))
    if name in ("sum", "prod") and exs[0].t.rank == 3:
        dim = _reduce_dim(self, args)
        x = self.to_real(self.to_num(exs[0]))
        fn = "sum" if name == "sum" else "product"
        if dim == 3:
            return _ex(f"{fn}({x.code}, 3)", mat("real"))
        if dim in (None, 1):
            # along the first dimension: Octave's 1-by-n-by-p result, held as the
            # n-by-p matrix (the leading singleton dropped)
            return _ex(f"{fn}({x.code}, 1)", mat("real"))
        raise TranslateError(f"{name} of a 3-D array needs the dimension 1 or 3")
    if name in ("permute", "ipermute") and nargs == 2:
        # a literal permutation of the dimensions, keeping the rank
        x, pnode = exs[0], args[1]
        perm = None
        if isinstance(pnode, A.Matrix) and len(pnode.rows) == 1 and \
                all(isinstance(v, A.Num) and v.is_int for v in pnode.rows[0]):
            perm = [int(v.text) for v in pnode.rows[0]]
        if perm is None or sorted(perm) != list(range(1, len(perm) + 1)):
            raise TranslateError(f"{name} needs a literal permutation such as [2 1 3]")
        if name == "ipermute":
            inv = [0] * len(perm)
            for k, q in enumerate(perm):
                inv[q - 1] = k + 1
            perm = inv
        rank = max(x.t.rank, 2) if x.t.rank != 3 else 3
        if len(perm) > rank and all(q == k + 1 for k, q in enumerate(perm[rank:], start=rank)):
            perm = perm[:rank]          # trailing singleton dimensions stay in place
        if len(perm) != rank:
            raise TranslateError(f"{name} that changes the number of dimensions is not supported")
        if x.t.rank == 0 or perm == list(range(1, rank + 1)):
            return x
        if rank == 2:
            if x.t.rank == 1:
                o = "col" if x.t.orient == "row" else "row"
                return _ex(x.code, T(x.t.base, 1, o))
            return _ex(f"transpose({x.code})", x.t)
        inv = [0] * 3
        for k, q in enumerate(perm):
            inv[q - 1] = k + 1
        shape = ", ".join(f"size({x.code}, {q})" for q in perm)
        return _ex(f"reshape({x.code}, [{shape}], order=[{', '.join(map(str, inv))}])", x.t)
    if name == "squeeze" and nargs == 1:
        return exs[0]
    if name in ("sum", "prod"):
        x = exs[0]
        dim = _reduce_dim(self, args)
        if x.t.base == "bool":
            if name == "sum":
                return _columnwise(self, x, dim, lambda c: f"count({c})", "int",
                                   lambda c, d: f"count({c}, {d})")
            x = self.to_num(x)
        fn = "sum" if name == "sum" else "product"
        if x.t.rank == 2 and dim is None and x.t.base in ("real", "int"):
            # column sums; a 0x0 matrix gives 0 (1 for prod), as in Octave
            x = self.to_real(x)
            return _ex(f"{'sum' if name == 'sum' else 'prod'}_columns({x.code})", vec("real", "row"))
        return _columnwise(self, x, dim, lambda c: f"{fn}({c})", x.t.base,
                           lambda c, d: f"{fn}({c}, {d})")
    if name in ("any", "all"):
        x = self.to_bool(exs[0])
        dim = _reduce_dim(self, args)
        return _columnwise(self, x, dim, lambda c: f"{name}({c})", "bool",
                           lambda c, d: f"{name}({c}, {d})")
    if name == "nnz":
        x = self.to_bool(exs[0])
        if x.t.rank == 0:
            return _ex(f"merge(1, 0, {x.code})", INT)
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
        dim = _reduce_dim(self, args)
        if dim is not None and x.t.rank == 2 and dim == 2:
            # along the rows
            return _ex(f"transpose({name}(transpose({x.code})))", x.t)
        if dim is not None and x.t.rank == 1 and (dim == 2) != (x.t.orient == "row"):
            return x           # along a dimension of length 1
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
    if name in ("length", "numel") and exs[0].t.base == "empty":
        return _ex("0", INT)        # [] (an empty argument, say)
    if name in ("numel",):
        x = exs[0]
        if x.t.base == "char" and x.t.rank == 2:
            return _ex(f"size({x.code}) * len({x.code})", INT)
        if x.t.base == "char":
            return _ex(f"len({x.code})", INT)
        if x.t.rank == 0:
            return _ex("1", INT)
        return _ex(f"size({x.code})", INT)
    if name in ("length", "numel") and exs[0].t.base == "empty":
        return _ex("0", INT)        # [] (an empty argument, say)
    if name == "length":
        x = exs[0]
        if x.t.base == "char" and x.t.rank == 2:
            # a character matrix: the larger of its rows and columns
            return _ex(f"merge(max(size({x.code}), len({x.code})), 0, size({x.code}) > 0)", INT)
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
    if name == "size" and exs[0].t.base == "empty":
        if nargs == 2:
            return _ex("0", INT)
        return _ex("[0, 0]", vec("int"))
    if name == "size" and isinstance(args[0], A.Id) and self.scope.kind == "func" \
            and args[0].name in self.scope.persistents and exs[0].t.rank == 0:
        # a persistent variable is [] (size 0 0) until it is first set
        flag = self.persistent_flag(args[0].name)
        if nargs == 1:
            return _ex(f"merge([1, 1], [0, 0], {flag})", vec("int", "row"))
        return _ex(f"merge(1, 0, {flag})", INT)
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
            m = _min_max_source(self, args[0])
            if m is not None and x.t.base in ("int", "real"):
                # x = min(v) of an empty v is [] in Octave; minval/maxval give -+huge
                sign = "" if m == "min" else "-"
                return _ex(f"({x.code} == {sign}huge({x.code}))", BOOL, P_REL)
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
        if a.t.rank == 2 or b.t.rank == 2:
            # sums of products down the columns (dim 1) or along the rows (dim 2)
            if "complex" in (a.t.base, b.t.base):
                raise TranslateError("dot of complex matrices is not supported")
            a, b = self.to_real(a), self.to_real(b)
            d = 1
            if nargs == 3:
                if not isinstance(args[2], A.Num) or args[2].text not in ("1", "2"):
                    raise TranslateError("dot: the dimension must be 1 or 2")
                d = int(args[2].text)
            if d == 1 and a.t.rank == 2 and b.t.rank == 2:
                # Octave's ddot3: BLAS ddot down each column
                return _ex(f"dot_cols({a.code}, {b.code})", vec("real", "row"))
            return _ex(f"sum({a.code} * {b.code}, dim={d})",
                       vec("real", "row" if d == 1 else "col"))
        if a.t.base == "real" and b.t.base == "real":
            return _ex(f"blas_dot({a.code}, {b.code})", REAL)
        return _ex(f"dot_product({a.code}, {b.code})", T(a.t.base))
    if name == "cross" and nargs in (2, 3) and all(x.t.rank == 2 for x in exs[:2]):
        a, b = (self.to_real(self.to_num(x)) for x in exs[:2])
        d = self.to_int(exs[2]).code if nargs == 3 else "0"
        return _ex(f"cross_m({a.code}, {b.code}, {d})", mat("real"))
    if name == "cross":
        a, b = self.to_real(exs[0]), self.to_real(exs[1])
        return _ex(f"cross({a.code}, {b.code})", a.t)
    if name == "kron":
        a, b = self.to_real(exs[0]), self.to_real(exs[1])
        return _ex(f"kron({self.as_matrix(a)}, {self.as_matrix(b)})", mat("real"))
    if name == "norm" and exs[0].t.base == "complex":
        z = exs[0]
        p = args[1] if nargs > 1 else None
        if p is not None and _is_str(p) and p.value == "fro" or p is not None and z.t.rank == 1 \
                and isinstance(p, A.Num) and p.text == "2":
            return _ex(f"norm_oct(reshape(abs({z.code}), [size({z.code})]))", REAL)
        if z.t.rank == 2 and isinstance(p, A.Num) and p.text == "1":
            return _ex(f"maxval(sum(abs({z.code}), 1))", REAL)
        if z.t.rank == 2 and (isinstance(p, A.Id) and p.name in ("Inf", "inf")
                              or _is_str(p) and p.value == "inf"):
            return _ex(f"maxval(sum(abs({z.code}), 2))", REAL)
        if z.t.rank == 2 and (p is None or isinstance(p, A.Num) and p.text == "2"):
            # the largest singular value: sqrt of the largest eigenvalue of Z'*Z
            return _ex(f"norm2_z({z.code})", REAL)
        if z.t.rank == 1 and nargs == 2:
            # a vector p-norm depends only on the moduli
            line = getattr(args[0], "line", 0)
            return self.expr(A.Index(base=A.Id("norm", line), args=[
                A.Index(base=A.Id("abs", line), args=[args[0]], line=line), args[1]], line=line))
        if nargs > 1 or exs[0].t.rank == 2:
            raise TranslateError("only the 2-norm of a complex vector is supported")
        if exs[0].t.rank == 0:
            return _ex(f"abs({exs[0].code})", REAL)
        return _ex(f"norm_oct(abs({exs[0].code}))", REAL)
    if name == "norm":
        x = self.to_real(self.to_num(exs[0]))
        p = args[1] if nargs > 1 else None
        if x.t.rank == 0 and (p is None or isinstance(p, (A.Num, A.Id)) or _is_str(p)):
            return _ex(f"abs({x.code})", REAL)        # every norm of a scalar
        if x.t.rank <= 1:
            if p is None or (isinstance(p, A.Num) and p.text == "2"):
                return _ex(f"norm_oct({x.code})" if x.t.rank else f"abs({x.code})", REAL)
            if isinstance(p, A.Num) and p.text == "1":
                return _ex(f"sum(abs({x.code}))", REAL)
            if isinstance(p, A.Id) and p.name in ("Inf", "inf") or _is_str(p) and p.value == "inf":
                return _ex(f"maxval(abs({x.code}))", REAL)
            if _is_str(p) and p.value == "fro":
                return _ex(f"norm_oct({x.code})", REAL)
            xv = x.code if x.t.rank else f"[{x.code}]"
            if exs[1].t.base == "char":
                return _ex(f"norm_s(reshape({xv}, [size({xv}), 1]), {exs[1].code})", REAL)
            pe = self.to_real(exs[1])
            return _ex(f"norm_p(reshape({xv}, [size({xv}), 1]), {pe.code})", REAL)
        if p is None or (isinstance(p, A.Num) and p.text == "2"):
            return _ex(f"norm_mat({x.code})", REAL)
        if _is_str(p) and p.value == "fro":
            return _ex(f"norm_oct(reshape({x.code}, [size({x.code})]))", REAL)
        if isinstance(p, A.Num) and p.text == "1":
            return _ex(f"maxval(sum(abs({x.code}), 1))", REAL)
        if isinstance(p, A.Id) and p.name in ("Inf", "inf") or _is_str(p) and p.value == "inf":
            return _ex(f"maxval(sum(abs({x.code}), 2))", REAL)
        if not isinstance(p, A.Str) and exs[1].t.base == "char":
            return _ex(f"norm_s({x.code}, {exs[1].code})", REAL)
        if not isinstance(p, A.Str) and exs[1].t.rank == 0 and exs[1].t.base in ("int", "real"):
            # p known at run time: a vector p-norm when x is a row or a column
            return _ex(f"norm_p({x.code}, {self.to_real(exs[1]).code})", REAL)
        raise TranslateError("unsupported matrix norm")
    if name in ("det", "inv", "trace") and exs[0].t.base == "complex":
        x = exs[0]
        if x.t.rank != 2:
            raise TranslateError(f"{name} of a complex scalar or vector")
        return _ex(f"{name}({x.code})", mat("complex") if name == "inv" else COMPLEX)
    if name == "cond" and nargs == 2 and not (isinstance(args[1], A.Num) and args[1].text == "2"):
        # cond(A, p) = norm(A, p) * norm(inv(A), p)
        a, p_ = args
        e = A.BinOp("*", A.Index(A.Id("norm", 0), [a, p_], 0),
                    A.Index(A.Id("norm", 0), [A.Index(A.Id("inv", 0), [a], 0), p_], 0), 0)
        return self.expr(e)
    if name == "expm" and nargs == 1 and exs[0].t.base == "complex":
        x = exs[0]
        if x.t.rank == 0:
            return _ex(f"exp_z87({x.code})", COMPLEX)
        if x.t.rank != 2:
            raise TranslateError("expm of a vector")
        return _ex(f"expm_z({x.code})", mat("complex"))
    if name in ("det", "inv", "trace", "chol", "matrix_rank", "rank", "cond", "pinv", "expm"):
        x = self.to_real(self.to_num(exs[0]))
        if x.t.rank == 0:
            return {"det": x, "trace": x, "inv": _ex(f"1.0_dp / {paren(x, P_MUL + 1)}", REAL, P_MUL),
                    "expm": _ex(f"x87_exp({x.code})", REAL)}.get(name, x)
        if x.t.rank != 2:
            raise TranslateError(f"{name} of a vector")
        if name == "expm":
            return _ex(f"expm_m({x.code})", mat("real"))
        if name == "pinv":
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
    if name == "error" and nargs == 1 and _is_str(args[0]):
        # error('...') where a value is expected (an anonymous function's body): it
        # stops the program when evaluated
        from .translator import fortran_string
        return _ex(f"error_value({fortran_string(args[0].value)})", REAL)
    if name == "hilb" and nargs == 1:
        return _ex(f"hilb_m({self.to_int(exs[0]).code})", mat("real"))
    if name == "magic" and nargs == 1:
        return _ex(f"magic({self.to_int(exs[0]).code})", mat("real"))
    if name == "tsearch" and nargs == 5:
        x_, y_, t_, xi_, yi_ = (self.to_real(self.to_num(e)) for e in exs[:5])
        vs = [e.code if e.t.rank == 1 else f"[{e.code}]" if e.t.rank == 0
              else f"reshape({e.code}, [size({e.code})])" for e in (x_, y_, xi_, yi_)]
        tm = t_.code if t_.t.rank == 2 else self.as_matrix(t_)
        return _ex(f"tsearch_m({vs[0]}, {vs[1]}, {tm}, {vs[2]}, {vs[3]})", vec("real", "col"))
    if name == "tsearchn" and nargs == 3:
        x_, t_, xi_ = (self.to_real(self.to_num(e)) for e in exs[:3])
        mats = [e.code if e.t.rank == 2 else self.as_matrix(e) for e in (x_, t_, xi_)]
        return _ex(f"tsearchn_m({mats[0]}, {mats[1]}, {mats[2]})", vec("real", "col"))
    if name == "pow2" and nargs in (1, 2):
        # pow2(x) = 2.^x, pow2(f, e) = f .* 2.^e
        line = getattr(args[0], "line", 0)
        if nargs == 1:
            return self.expr(A.BinOp(op=".^", left=A.Num("2", line), right=args[0], line=line))
        # pow2(f, e): ldexp (std::ldexp(f, int(e)) in Octave)
        f_, e_ = (self.to_real(self.to_num(e)) for e in exs[:2])
        rank = max(f_.t.rank, e_.t.rank)
        rt = f_.t if f_.t.rank == rank else e_.t
        return _ex(f"scale({f_.code}, int({e_.code}))", T("real", rank, rt.orient))
    if name == "bitshift" and nargs == 3:
        # bitshift(a, n, N): the result keeps its low N bits
        if _is_str(args[2]):
            self.warn("bitshift with a class name: Octave stops at the call")
            return _ex('error_value("bitshift: N must be a scalar integer")', REAL)
        a, b, nb = (self.to_num(e) for e in exs[:3])
        rank = max(a.t.rank, b.t.rank)
        rt = a.t if a.t.rank == rank else b.t
        code = (f"real(iand(ishft(int({a.code}, int64), int({b.code})), "
                f"ishft(1_int64, int({nb.code})) - 1_int64), dp)")
        return _ex(code, T("real", rank, rt.orient))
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
        if x.t.base in ("int", "bool"):
            x = self.to_real(self.to_num(x))       # the runtime flips real matrices
        return _ex(f"{fn}({x.code})", x.t)
    if name == "circshift":
        x = exs[0]
        k = self.to_int(exs[1])
        if x.t.rank == 2 and k.t.rank == 1 and nargs == 2:
            # circshift(A, [r c]): rows by r, then columns by c
            a1 = args[1]
            if isinstance(a1, A.Matrix) and len(a1.rows) == 1 and len(a1.rows[0]) == 2:
                r, c = (self.to_int(self.to_num(self.expr(v))).code for v in a1.rows[0])
            else:
                kv = self.temp_for(vec("int"))
                self.pre.append(f"{kv} = {k.code}")
                r, c = f"{kv}(1)", f"{kv}(2)"
            return _ex(f"cshift(cshift({x.code}, -({r}), 1), -({c}), 2)", x.t)
        if x.t.rank == 1 and k.t.rank == 1:
            # a vector shifted by [r c]: the shift along its own direction
            a1 = args[1]
            idx = 1 if x.t.orient == "col" else 2
            kv = self.temp_for(vec("int"))
            self.pre.append(f"{kv} = {k.code}")
            return _ex(f"cshift({x.code}, -({kv}({idx})))", x.t)
        if x.t.rank == 1:
            return _ex(f"cshift({x.code}, -({k.code}))", x.t)
        d = _reduce_dim(self, args, 2) or 1
        return _ex(f"cshift({x.code}, -({k.code}), {d})", x.t)
    if name == "reshape" and (nargs == 4 or nargs == 2 and isinstance(args[1], A.Matrix)
                              and len(args[1].rows) == 1 and len(args[1].rows[0]) == 3):
        # three dimensions: a 3-D array (real)
        x = self.to_real(self.to_num(exs[0]))
        dims = args[1:4] if nargs == 4 else args[1].rows[0]
        if any(isinstance(d, A.Matrix) and not d.rows for d in dims):
            raise TranslateError("reshape to 3-D with [] is not supported")
        src = x.code if x.t.rank else f"[{x.code}]"
        if x.t.rank >= 2:
            src = f"reshape({x.code}, [size({x.code})])"
        dc = ", ".join(self.to_int(self.expr(d)).code for d in dims)
        return _ex(f"reshape({src}, [{dc}])", T("real", 3))
    if name == "reshape":
        # (a logical array stays logical, as in Octave)
        x = exs[0] if exs[0].t.base == "bool" else self.to_num(exs[0])
        if nargs == 2:
            a = args[1]
            inner = a.args[0] if isinstance(a, A.Index) and isinstance(a.base, A.Id) \
                and a.base.name == "size" and len(a.args) == 1 else a
            if not isinstance(a, A.Matrix) and not self.expr(inner).t.known:
                return unknown()
            if isinstance(a, A.Matrix) and len(a.rows) == 1 and len(a.rows[0]) == 2:
                dims = a.rows[0]
            elif isinstance(a, A.Index) and isinstance(a.base, A.Id) and a.base.name == "size" \
                    and len(a.args) == 1 and (self.expr(a.args[0]).t.rank in (1, 2)
                                              or self.expr(a.args[0]).t.base == "empty"):
                # reshape(x, size(A)) with A a matrix or a vector
                dims = [A.Index(A.Id("size", 0), [a.args[0], A.Num("1", 0)], 0),
                        A.Index(A.Id("size", 0), [a.args[0], A.Num("2", 0)], 0)]
            elif isinstance(a, A.Id) and self.expr(a).t.rank == 1:
                # reshape(x, d) with d a vector of two dimensions
                dims = [A.Index(A.Id(a.name, 0), [A.Num("1", 0)], 0),
                        A.Index(A.Id(a.name, 0), [A.Num("2", 0)], 0)]
            else:
                raise TranslateError("reshape needs two dimensions")
        else:
            dims = args[1:3]
        src = x.code if x.t.rank else f"[{x.code}]"

        def one(n):
            return isinstance(n, A.Num) and n.text == "1"

        def empty(n):
            return isinstance(n, A.Matrix) and not any(n.rows)
        if empty(dims[0]) and empty(dims[1]):
            raise TranslateError("reshape: only one dimension can be []")
        if empty(dims[0]) or empty(dims[1]):
            # [] stands for the size the other dimension leaves
            other = dims[1] if empty(dims[0]) else dims[0]
            if one(other):
                if empty(dims[0]):
                    return _ex(f"reshape({src}, [size({src})])", T(x.t.base, 1, "col"))
                return _ex(f"reshape({src}, [size({src})])", T(x.t.base, 1, "row"))
            oc = self.to_int(self.expr(other)).code
            if empty(dims[0]):
                return _ex(f"reshape({src}, [size({src}) / ({oc}), {oc}])", mat(x.t.base))
            return _ex(f"reshape({src}, [{oc}, size({src}) / ({oc})])", mat(x.t.base))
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
            x = self.to_real(x)
            if nargs > 1 and isinstance(args[1], A.Num) and args[1].text == "2":
                # each row is sorted
                return _ex(f"transpose(sort_columns(transpose({x.code}){', descend=.true.' if desc else ''}))",
                           mat("real"))
            # each column is sorted
            return _ex(f"sort_columns({x.code}{', descend=.true.' if desc else ''})", mat("real"))
        x = self.to_real(x) if x.t.base not in ("int", "complex") else x
        return _ex(f"sort({x.code}{', descend=.true.' if desc else ''})", x.t)
    if name == "find":
        x = self.to_bool(exs[0])
        n = f", {self.to_int(exs[1]).code}" if nargs > 1 else ""
        if x.t.rank == 0:
            return _ex(f"find([{x.code}]{n})", vec("int"))
        if x.t.rank in (2, 3):
            return _ex(f"find(reshape({x.code}, [size({x.code})]){n})", vec("int", "col"))
        return _ex(f"find({x.code}{n})", T("int", 1, x.t.orient))
    if name == "diff":
        x = self.to_num(exs[0])
        if nargs == 2 and x.t.rank == 1:
            k = self.to_int(self.to_num(exs[1])).code
            return _ex(f"diff_k({self.to_real(x).code}, {k})", T("real", 1, x.t.orient))
        if nargs == 2 and x.t.rank == 2 and isinstance(args[1], A.Num) \
                and args[1].text.isdigit() and 1 <= int(args[1].text) <= 4:
            # diff(X, k) of a matrix: k differences along its first dimension
            y = self.to_real(x) if x.t.base in ("int", "bool") else x
            code = y.code
            for _ in range(int(args[1].text)):
                code = f"diff({code})"
            return _ex(code, y.t)
        if nargs > 1:
            raise TranslateError("diff with an order argument is not supported")
        if x.t.rank == 0:
            return _ex("[real(dp) ::]", vec("real"))
        if x.t.rank == 2 and x.t.base in ("int", "bool"):
            x = self.to_real(x)         # (the matrix difference is of reals)
        return _ex(f"diff({x.code})", x.t)
    if name == "unique" and any(_is_str(a) and a.value == "rows" for a in args[1:]) \
            and exs[0].t.rank == 2:
        # distinct rows, sorted
        x = self.to_real(self.to_num(exs[0]))
        u = self.temp_for(mat("real"))
        i = self.temp_for(vec("real", "col"))
        j = self.temp_for(vec("real", "col"))
        self.pre.append(f"call unique_rows_sub({x.code}, {u}, {i}, {j})")
        return _ex(u, mat("real"))
    if name == "unique":
        x = self.to_num(exs[0])
        t = x.t if x.t.rank == 1 else T(x.t.base, 1, "col")
        src = x.code if x.t.rank == 1 else f"reshape({x.code}, [size({x.code})])"
        return _ex(f"unique({src})", t)
    if name == "ismember" and exs[0].t.base == "cell" and exs[1].t.base == "char" \
            and exs[1].t.rank == 0:
        # ismember(cells, 'word'): each cell compared with the word
        return _ex(f"strcmp({exs[0].code}, {exs[1].code})", T("bool", 1, exs[0].t.orient or "row"))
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
    if name == "setdiff" and nargs == 3 and _is_str(args[2]) and args[2].value == "rows":
        # rows of A that are not rows of B, sorted and distinct
        a, b = (self.to_real(self.to_num(e)) for e in exs[:2])
        a, b = (_ex(self.as_matrix(e), mat("real")) for e in (a, b))
        return _ex(f"setdiff_rows({a.code}, {b.code})", mat("real"))
    if name in ("setdiff", "intersect", "union", "setxor") and nargs == 2:
        a, b = self.coerce_pair(exs[0], exs[1])
        a, b = self.to_real(a), self.to_real(b)
        # scalars and matrices are vectors here
        a, b = (_ex(f"[{x.code}]", vec("real")) if x.t.rank == 0 else
                _ex(f"reshape({x.code}, [size({x.code})])", vec("real", "col"))
                if x.t.rank == 2 else x for x in (a, b))
        if name == "setxor":
            return _ex(f"setdiff(union({a.code}, {b.code}), intersect({a.code}, {b.code}))",
                       vec("real", a.t.orient or "row"))
        return _ex(f"{name}({a.code}, {b.code})", vec("real", a.t.orient or "row"))
    if name == "trapz":
        if nargs == 1:
            return _ex(f"trapz({self.to_real(exs[0]).code})", REAL)
        x, y = self.to_real(exs[0]), self.to_real(exs[1])
        xc = x.code if x.t.rank != 2 else f"reshape({x.code}, [size({x.code})])"
        yc = y.code if y.t.rank != 2 else f"reshape({y.code}, [size({y.code})])"
        # a one-column y (held as a matrix): its integral
        return _ex(f"trapz({xc}, {yc})", REAL)
    if name == "polyval":
        p, x = self.to_real(exs[0]), self.to_real(exs[1])
        return _ex(f"polyval({p.code}, {x.code})", T("real", x.t.rank, x.t.orient))
    if name == "polyfit":
        x, y, n = self.to_real(exs[0]), self.to_real(exs[1]), self.to_int(exs[2])
        return _ex(f"polyfit({x.code}, {y.code}, {n.code})", vec("real"))
    if name == "interp1" and nargs > 3 and _is_str(args[3]) and args[3].value in ("spline", "*spline"):
        x, y, xi = (self.to_real(self.to_num(e)) for e in exs[:3])
        xc = xi.code if xi.t.rank == 1 else f"[{xi.code}]"
        code = f"interp1_spline({x.code}, {y.code}, {xc})"
        return _ex(code if xi.t.rank == 1 else f"sum({code})", T("real", xi.t.rank, xi.t.orient))
    if name == "spline" and nargs == 3:
        x, y, xi = (self.to_real(self.to_num(e)) for e in exs[:3])
        if xi.t.rank == 2 or y.t.rank == 2:
            raise TranslateError("spline of matrices is not supported")
        xc = xi.code if xi.t.rank == 1 else f"[{xi.code}]"
        code = f"spline_eval({x.code}, {y.code}, {xc})"
        return _ex(code if xi.t.rank == 1 else f"sum({code})", T("real", xi.t.rank, xi.t.orient))
    if name == "interp1" and nargs == 5 and _is_str(args[3]) \
            and args[3].value.lower() == "linear":
        # interp1(x, y, xi, 'linear', 'extrap' or a value)
        x, y, xi = (self.to_real(self.to_num(e)) for e in exs[:3])
        if y.t.rank == 2 or x.t.rank != 1:
            raise TranslateError("interp1 with extrapolation is supported for vectors")
        xc = xi.code if xi.t.rank == 1 else f"[{xi.code}]" if xi.t.rank == 0 else \
            f"reshape({xi.code}, [size({xi.code})])"
        if _is_str(args[4]):
            if args[4].value.lower() != "extrap":
                raise TranslateError("interp1: the fifth argument must be 'extrap' or a value")
            code = f"interp1_extrap({x.code}, {y.code}, {xc})"
        else:
            v = self.to_real(self.to_num(exs[4]))
            code = f"interp1_value({x.code}, {y.code}, {xc}, {v.code})"
        if xi.t.rank == 0:
            return _ex(f"scalar_of({code})", REAL)
        if xi.t.rank == 2:
            return _ex(f"reshape({code}, shape({xi.code}))", xi.t)
        return _ex(code, xi.t)
    if name == "interp1":
        if nargs > 3 and not (_is_str(args[3]) and args[3].value == "linear"):
            raise TranslateError("only linear and spline interp1 are supported")
        x, y, xi = (self.to_real(e) for e in exs[:3])
        if x.t.rank == 2:
            # x a one-row or one-column matrix (a variable that is a row and a column):
            # its values, and y taken as a vector of values too
            x = _ex(f"reshape({x.code}, [size({x.code})])", vec("real", "col"))
            if y.t.rank == 2:
                y = _ex(f"reshape({y.code}, [size({y.code})])", vec("real", "col"))
        if y.t.rank == 2:
            # each column of y
            if xi.t.rank == 0:
                return _ex(f"interp1({x.code}, {y.code}, {xi.code})", vec("real", "row"))
            if xi.t.rank == 1:
                return _ex(f"interp1({x.code}, {y.code}, {xi.code})", mat("real"))
        return _ex(f"interp1({x.code}, {y.code}, {xi.code})", T("real", xi.t.rank, xi.t.orient))
    if name == "meshgrid":
        raise TranslateError("meshgrid needs two outputs: [X, Y] = meshgrid(x, y)")
    # sparse matrices: a sparse value (stored by columns) where it is used as one,
    # else the full matrix
    if name in ("sparse", "spalloc", "spzeros") and nargs in (2, 3) and name != "sparse" \
            or name == "sparse" and nargs == 2:
        m, n = (self.to_int(self.to_num(x)).code for x in exs[:2])
        return _ex(f"sp_zeros({m}, {n})", SPARSE)
    if name == "sparse" and nargs == 1 and exs[0].t.base == "complex":
        return exs[0]
    if name == "sparse" and nargs == 1:
        x = self.to_real(self.to_num(exs[0]))
        full = x.code if x.t.rank == 2 else (f"{'col_mat' if x.t.orient == 'col' else 'row_mat'}"
                                             f"({x.code})" if x.t.rank == 1
                                             else f"reshape([{x.code}], [1, 1])")
        return _ex(f"sp_from_full({full})", SPARSE)
    if name == "sparse" and nargs in (3, 5, 6) and exs[2].t.base != "complex":
        def rvec(x):
            if x.t.base == "empty":
                return "[real(dp) ::]"
            x = self.to_real(self.to_num(x))
            if x.t.rank == 2:
                return f"reshape({x.code}, [size({x.code})])"
            return x.code if x.t.rank == 1 else f"[{x.code}]"
        ic, jc, vc = (rvec(x) for x in exs[:3])
        if nargs >= 5:
            m, n = (self.to_int(self.to_num(x)).code for x in exs[3:5])
        else:
            m, n = f"nint(maxval({ic}))", f"nint(maxval({jc}))"
        return _ex(f"sp_build({ic}, {jc}, {vc}, {m}, {n})", SPARSE)
    if name == "sparse" and nargs in (3, 5, 6):
        iv, jv, vv = (self.to_num(x) for x in exs[:3])
        def vecof(x, conv):
            x = conv(x)
            if x.t.rank == 2:
                return f"reshape({x.code}, [size({x.code})])"
            return x.code if x.t.rank == 1 else f"[{x.code}]"
        ic, jc = vecof(iv, self.to_int), vecof(jv, self.to_int)
        cplx = vv.t.base == "complex"
        vc = vecof(vv, self.to_complex if cplx else self.to_real)
        dims = ""
        if nargs >= 5:
            dims = f", {self.to_int(self.to_num(exs[3])).code}, {self.to_int(self.to_num(exs[4])).code}"
        return _ex(f"sparse_build{'_z' if cplx else ''}({ic}, {jc}, {vc}{dims})",
                   mat("complex" if cplx else "real"))
    if name in ("full", "spfun") and nargs == 1:
        return exs[0]
    if name == "issparse" and nargs == 1:
        return _ex(".false.", BOOL)
    if name == "speye":
        rank, orient, dims = _dims_from_args(self, args)
        if rank == 0:
            return _ex("sp_eye(1, 1)", SPARSE)
        if len(dims) == 1:
            dims = dims * 2
        return _ex(f"sp_eye({', '.join(dims)})", SPARSE)
    if name == "spdiags" and nargs == 4:
        b = self.to_real(self.to_num(exs[0]))
        d = self.to_int(self.to_num(exs[1]))
        bc = b.code if b.t.rank == 2 else (f"col_mat({b.code})" if b.t.rank == 1
                                           else f"reshape([{b.code}], [1, 1])")
        dc = d.code if d.t.rank == 1 else f"[{d.code}]"
        m, n = (self.to_int(self.to_num(x)).code for x in exs[2:4])
        return _ex(f"spdiags_build({bc}, {dc}, {m}, {n})", mat("real"))
    if name == "eps" and nargs == 1 and not _is_str(args[0]):
        x = self.to_real(self.to_num(exs[0]))
        return _ex(f"eps_of({x.code})", x.t)
    if name == "eps" and nargs == 0:
        return _ex("epsilon(1.0_dp)", REAL)
    if name in ("strncmp", "strncmpi") and nargs == 3:
        a, b = exs[0], exs[1]
        if a.t.base != "char" or b.t.base != "char":
            raise TranslateError(f"{name} of non-character data is not supported")
        n = self.to_int(self.to_num(exs[2])).code
        fn = "strncmp_s" if name == "strncmp" else "strncmpi_s"
        return _ex(f"{fn}({a.code}, {b.code}, {n})", BOOL)
    if name == "strtok" and nargs in (1, 2):
        d = exs[1].code if nargs == 2 else "char(32)//char(9)//char(10)//char(11)//char(12)//char(13)//char(0)"
        t1, t2 = self.temp_for(CHAR), self.temp_for(CHAR)
        self.pre.append(f"call strtok_sub({exs[0].code}, {d}, {t1}, {t2})")
        return _ex(t1, CHAR)
    if name == "beta" and nargs == 2:
        a, b = self.coerce_pair(self.to_real(self.to_num(exs[0])), self.to_real(self.to_num(exs[1])))
        a, b, st = self.broadcast(a, b, "+")
        return _ex(f"x87_exp(lgamma_oct({a.code}) + lgamma_oct({b.code}) - lgamma_oct({a.code} + {b.code}))",
                   T("real", st.rank, st.orient))
    if name == "str2func" and nargs >= 1:
        if exs[0].t.base != "char":
            raise TranslateError("str2func needs a string")
        # a formula such as '@(x) x.^2' is compiled and evaluated at run time
        from .types import FORMULA
        return _ex(exs[0].code, FORMULA, exs[0].prec)
    if name in ("system", "unix", "dos") and nargs >= 1:
        # status = system(cmd): the command's exit status
        return _ex(f"run_command({exs[0].code})", INT)
    if name == "vectorize" and nargs == 1 and exs[0].t.base == "char":
        return _ex(f"vectorize_str({exs[0].code})", CHAR)
    if name == "inpolygon" and nargs == 4:
        xs = [self.to_real(self.to_num(e)) for e in exs]
        def flat(x):
            return x.code if x.t.rank == 1 else f"[{x.code}]" if x.t.rank == 0 else \
                f"reshape({x.code}, [size({x.code})])"
        code = f"inpolygon_v({', '.join(flat(x) for x in xs)})"
        x = xs[0]
        if x.t.rank == 0:
            return _ex(f"any({code})", BOOL)
        return _ex(code, T("bool", 1, x.t.orient if x.t.rank == 1 else "col"))
    if name == "isfile" and nargs == 1:
        return _ex(f"exist_file({exs[0].code}) == 2", BOOL, P_REL)
    if name == "fileparts" and nargs == 1:
        d, n, e = (self.temp_for(CHAR) for _ in range(3))
        self.pre.append(f"call fileparts_sub({exs[0].code}, {d}, {n}, {e})")
        return _ex(d, CHAR)
    if name == "xor" and nargs == 2:
        a, b = self.to_bool(exs[0]), self.to_bool(exs[1])
        a, b, st = self.broadcast(a, b, "+")
        return _ex(f"{paren(a, P_AND + 1)} .neqv. {paren(b, P_AND + 1)}",
                   T("bool", st.rank, st.orient), 0)
    if name == "realmin" and (nargs == 0 or nargs == 1 and _is_str(args[0])
                              and args[0].value == "double"):
        return _ex("tiny(1.0_dp)", REAL)
    if name == "realmax" and (nargs == 0 or nargs == 1 and _is_str(args[0])
                              and args[0].value == "double"):
        return _ex("huge(1.0_dp)", REAL)
    if name == "ndims" and nargs == 1:
        return _ex("3" if exs[0].t.rank == 3 else "2", T("int", 0))
    if name == "isstring" and nargs == 1:
        return _ex(".false.", T("bool", 0))      # Octave 6: no string class
    if name == "string" and nargs == 1 and exs[0].t.base == "char":
        # only reached after isstring(), which is false: the text unchanged
        return exs[0]
    if name == "toeplitz" and nargs in (1, 2):
        c = self.to_real(self.to_num(exs[0]))
        c = _ex(f"[{c.code}]", vec("real")) if c.t.rank == 0 else c
        if nargs == 1:
            return _ex(f"toeplitz({c.code}, {c.code})", mat("real"))
        r = self.to_real(self.to_num(exs[1]))
        r = _ex(f"[{r.code}]", vec("real")) if r.t.rank == 0 else r
        return _ex(f"toeplitz({c.code}, {r.code})", mat("real"))
    if name == "wilkinson" and nargs == 1:
        return _ex(f"wilkinson({self.to_int(exs[0]).code})", mat("real"))
    if name == "rcond" and nargs == 1 and exs[0].t.base != "complex":
        a = self.to_real(self.to_num(exs[0]))
        if a.t.rank == 0:
            return _ex(f"rcond_m(reshape([{a.code}], [1, 1]))", REAL)
        return _ex(f"rcond_m({a.code})", REAL)
    if name == "humps" and nargs == 1:
        x = self.to_real(self.to_num(exs[0]))
        return _ex(f"(1.0_dp / (({x.code} - 0.3_dp)**2 + 0.01_dp) + 1.0_dp / (({x.code} - "
                   f"0.9_dp)**2 + 0.04_dp) - 6.0_dp)", x.t)
    if name == "nonzeros" and nargs == 1 and exs[0].t.base != "complex":
        x = self.to_real(self.to_num(exs[0]))
        if x.t.rank == 0:
            return _ex(f"pack([{x.code}], [{x.code}] /= 0.0_dp)", vec("real", "col"))
        return _ex(f"pack({x.code}, {x.code} /= 0.0_dp)", vec("real", "col"))
    if name == "poly" and nargs == 1 and exs[0].t.base == "complex" and exs[0].t.rank <= 1:
        z = exs[0]
        zc = z.code if z.t.rank == 1 else f"[{z.code}]"
        return _ex(f"poly_zc({zc})", T("complex", 1, "row"))
    if name == "poly" and nargs == 1 and exs[0].t.base != "complex":
        x = self.to_real(self.to_num(exs[0]))
        if x.t.rank == 2:
            # poly(A): the characteristic polynomial from eig(A); real for a real A
            e = self.expr(A.Index(A.Id("eig", 0), [args[0]], 0))
            if e.t.base == "complex":
                return _ex(f"poly_zr({e.code})", vec("real", "row"))
            if not e.t.known:
                return unknown()
            return _ex(f"poly_v({self.to_real(e).code})", vec("real", "row"))
        if x.t.rank == 0:
            x = _ex(f"[{x.code}]", vec("real"))
        return _ex(f"poly_v({x.code})", vec("real", "row"))
    if name == "vander" and nargs in (1, 2):
        x = self.to_real(self.to_num(exs[0]))
        n = f", {self.to_int(exs[1]).code}" if nargs == 2 else ""
        return _ex(f"vander({x.code}{n})", mat("real"))
    if name == "sortrows" and nargs in (1, 2):
        a, cols = _sortrows_args(self, args)
        tmp = self.temp_for(mat("real"))
        itmp = self.temp_for(vec("int", "col"))
        self.pre.append(f"call sortrows_sub({a}, {cols}, {tmp}, {itmp})")
        return _ex(tmp, mat("real"))

    if name == "histc" and nargs == 2:
        # n = histc(x, edges): the counts of [n, idx] = histc(x, edges)
        x, e = (self.to_real(self.to_num(v)) for v in exs[:2])
        xc = x.code if x.t.rank == 1 else f"[{x.code}]" if x.t.rank == 0 else \
            f"reshape({x.code}, [size({x.code})])"
        # the counts take the orientation of x (of the edges when x is a scalar)
        no = (x.t.orient if x.t.rank == 1 else e.t.orient) or "row"
        tn = self.temp_for(T("real", 1, no))
        ti = self.temp_for(T("real", 1, x.t.orient or "row"))
        self.pre.append(f"call histc_sub({xc}, {e.code}, {tn}, {ti})")
        return _ex(tn, T("real", 1, no))

    # ---- strings
    if name in ("num2str", "int2str"):
        x = exs[0]
        if x.t.base == "char":
            return x
        if x.t.base == "complex":
            if x.t.rank or nargs > 1:
                raise TranslateError("num2str of a complex array is not supported")
            a0 = args[0]
            if isinstance(a0, A.Index) and isinstance(a0.base, A.Id) and a0.base.name == "complex":
                return _ex(f"num2str({x.code})", CHAR)
            # Octave narrows a complex value with zero imaginary part to real
            return _ex(f"num2str_zn({x.code})", CHAR)
        x = self.to_num(x)
        if name == "int2str":
            x = self.to_real(x)
            x = _ex(f"anint({x.code})", x.t)
        if nargs > 1:
            if exs[1].t.base == "char":
                # Octave's num2str.m: strtrim(sprintf(fmt, x))
                return _ex(f"trim(adjustl(sprintf({exs[1].code}, [oarg({x.code})])))", CHAR)
            return _ex(f"num2str({x.code}, {self.to_int(exs[1]).code})", CHAR)
        if x.t.rank == 2:
            # a character matrix, one row per row of x (as Octave's num2str)
            from .types import CHARMAT
            return _ex(f"num2str_mat({self.to_real(x).code})", CHARMAT)
        return _ex(f"num2str({x.code})", CHAR)
    if name == "mat2str" and exs[0].t.base == "bool":
        # logical values are written true/false
        x = exs[0]
        if x.t.rank == 0:
            return _ex(f'trim(merge("true ", "false", {x.code}))', CHAR)
        if x.t.rank == 1:
            sep = ";" if x.t.orient == "col" else " "
            return _ex(f'mat2str_bool({x.code}, "{sep}")', CHAR)
    if name == "mat2str":
        x = self.to_num(exs[0])
        prec = f", {self.to_int(exs[1]).code}" if nargs > 1 else ""
        if x.t.rank == 1 and x.t.orient == "col":
            return _ex(f"mat2str(col_mat({self.to_real(x).code}){prec})", CHAR)
        return _ex(f"mat2str({self.to_real(x).code}{prec})", CHAR)
    if name in ("upper", "lower", "toupper", "tolower") and exs[0].t.base == "cell":
        # a cell array of strings: each string
        fn = "upper" if name in ("upper", "toupper") else "lower"
        line = getattr(args[0], "line", 0)
        return self.cellfun([A.FuncHandle(name=fn, line=line), args[0],
                             A.Str("UniformOutput", line), A.Id("false", line)])
    if name in ("upper", "lower", "toupper", "tolower") and exs[0].t.base != "char":
        return exs[0]          # numbers are returned unchanged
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
            if x.t.base == "empty":
                continue            # [] adds nothing
            if x.t.base in ("int", "real") and x.t.rank == 0:
                parts.append(f"achar({self.to_int(x).code})")     # a character code
                continue
            if x.t.base in ("int", "real") and x.t.rank == 1:
                parts.append(f"codes_to_char({self.to_int(x).code})")
                continue
            if x.t.base != "char":
                raise TranslateError("strcat of non-character data")
            parts.append(f"trim({x.code})")
        return _ex(" // ".join(parts) if parts else '""', CHAR, 5)
    if name in ("strcmp", "strcmpi") and len(exs) == 2 \
            and any(x.t.base in ("int", "real", "bool", "complex") for x in exs):
        # a number is not a string: strcmp is false
        return _ex(".false.", BOOL)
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
    if name == "str2double" and exs[0].t.base in ("int", "real", "bool") and exs[0].t.rank == 0:
        return _ex("nan", REAL)            # str2double of a number is NaN
    if name == "str2num" and exs[0].t.base in ("int", "real", "bool"):
        return _ex('error_value("str2num: S must be a string or string array")', REAL)
    if name == "str2num" and _is_str(args[0]) and not re.fullmatch(
            r"\s*[-+]?(\d+\.?\d*|\.\d+)([eEdD][-+]?\d+)?\s*", args[0].value):
        # str2num of a literal: Octave evaluates the text as an expression
        from .parser import parse
        try:
            prog = parse(f"o2f_str2num_value = [{args[0].value}];\n")
            node = prog.body[0].expr
        except Exception:
            return _ex("nan", REAL)
        return self.expr(node)
    if name in ("str2num", "str2double"):
        return _ex(f"str2double({exs[0].code})", REAL)
    if name == "blanks":
        return _ex(f'repeat(" ", {self.to_int(exs[0]).code})', CHAR)
    if name == "dec2bin":
        return _ex(f"dec2bin({self.to_int(exs[0]).code})", CHAR)
    if name in ("fflush", "stdout", "stderr"):
        return _ex("1" if name != "stderr" else "2", INT)
    if not knows_function(name):
        # neither Octave nor the program has it: Octave fails only if the call is
        # reached, and so does the translation
        self.warn(f"'{name}' is undefined: the program stops if it is called")
        return _ex(f'undefined_function("{name}")', REAL)
    raise TranslateError(f"unsupported function '{name}'")


def _size_vec(self, x) -> str:
    t = x.t
    if t.rank == 3:
        # Octave drops a trailing singleton dimension: size(zeros(9, 9, 1)) is [9 9]
        return f"size3_oct({x.code})" if t.base == "real" else f"shape({x.code})"
    if t.base == "char" and t.rank == 2:
        return f"[size({x.code}), len({x.code})]"
    if t.base == "char":
        return f"[1, len({x.code})]"
    if t.rank == 0:
        return "[1, 1]"
    if t.rank == 1:
        return f"[1, size({x.code})]" if t.orient == "row" else f"[size({x.code}), 1]"
    return f"shape({x.code})"


def _size_dim(self, x, d: int):
    t = x.t
    if t.rank == 3:
        return _ex(f"size({x.code}, {d})" if d <= 3 else "1", INT)
    if t.base == "char" and t.rank == 2:
        return _ex(f"size({x.code})" if d == 1 else f"len({x.code})" if d == 2 else "1", INT)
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


ODE_SOLVERS = ("ode45", "ode23", "ode15s", "ode23s", "ode113")


def _ode_solver(self, name, args, nout):
    """[t, y] = ode45(f, tspan, y0[, options]): options are ignored."""
    from .translator import unknown
    if nout != 2:
        raise TranslateError(f"{name} is supported as [t, y] = {name}(f, tspan, y0)")
    if len(args) < 3:
        raise TranslateError(f"{name} needs a function, a time span and an initial value")
    ts = self.expr(args[1])
    y0 = self.expr(args[2])
    if not _need([ts, y0]):
        return ("exprs", [unknown()] * nout)
    ts = self.to_real(self.to_num(ts))
    y0 = self.to_num(y0)
    if y0.t.base != "complex" and y0.t.rank <= 1:
        # a real initial value with a derivative that is complex: complex solutions
        self.last_handle_result = None
        proc = self.handle_arg(args[0], (REAL, REAL) if y0.t.rank == 0
                               else (REAL, vec("real", "col")), result_rank=y0.t.rank)
        res = self.last_handle_result
        if proc != "?" and res is not None and res.known and res.base == "complex":
            y0 = _ex(f"cmplx({self.to_real(y0).code}, kind=dp)", T("complex", y0.t.rank, y0.t.orient))
    if y0.t.base == "complex":
        # a complex initial value: the complex solver (a scalar as a one-element vector)
        if ts.t.rank == 2:
            ts = _ex(f"reshape({ts.code}, [size({ts.code})])", vec("real", "row"))
        if y0.t.rank == 0:
            # a scalar: the scalar complex solver
            yc = y0.code
            proc = self.handle_arg(args[0], (REAL, COMPLEX), result_rank=0)
        else:
            yc = y0.code if y0.t.rank == 1 else f"reshape({y0.code}, [size({y0.code})])"
            proc = self.handle_arg(args[0], (REAL, vec("complex", "col")), result_rank=1)
        if proc == "?":
            return ("exprs", [unknown()] * nout)
        method = "ode45" if name in ("ode45", "ode113") else "ode23"
        opts = "[real(dp) ::]"
        if len(args) >= 4:
            o = self.expr(args[3])
            if o.t.known and o.t.base == "real" and o.t.rank == 1:
                opts = o.code
        self.pre.append(f"call ode_options({opts})")
        return ("call", "ode_solve", [proc, ts.code, yc, f'"{method}"'],
                [vec("real", "col"), mat("complex")])
    y0 = self.to_real(y0)
    if ts.t.rank == 2:
        # a one-row or one-column matrix (a variable that is a row and a column)
        ts = _ex(f"reshape({ts.code}, [size({ts.code})])", vec("real", "row"))
    if ts.t.rank != 1:
        raise TranslateError(f"{name}: the time span must be a vector")
    if y0.t.rank == 2:
        # Octave uses y0(:)
        y0 = _ex(f"reshape({y0.code}, [size({y0.code})])", vec("real", "col"))
    if y0.t.rank == 1:
        argtypes, code = (REAL, vec("real", "col")), y0.code
    else:
        argtypes, code = (REAL, REAL), y0.code
    proc = self.handle_arg(args[0], argtypes, result_rank=y0.t.rank)
    if proc == "?":
        return ("exprs", [unknown()] * nout)
    method = "ode45" if name in ("ode45", "ode113") else "ode23"
    if name in ("ode15s", "ode23s"):
        self.warn(f"{name} is replaced by the explicit solver ode23")
    opts = "[real(dp) ::]"
    if len(args) >= 4:
        o = self.expr(args[3])
        if o.t.known and o.t.base == "real" and o.t.rank == 1:
            opts = o.code
    self.pre.append(f"call ode_options({opts})")
    return ("call", "ode_solve", [proc, ts.code, code, f'"{method}"'],
            [vec("real", "col"), mat("real")])


def _hist_args(self, args):
    y = self.to_real(self.to_num(self.expr(args[0])))
    if y.t.rank == 2:
        raise TranslateError("hist of a matrix is not supported")
    if y.t.rank == 0:
        y = _ex(f"[{y.code}]", vec("real"))
    nb, centers = "10", "[real(dp) ::]"
    if len(args) == 2:
        b = self.expr(args[1])
        if b.t.rank == 0:
            nb = self.to_int(b).code
        else:
            centers = self.to_real(self.to_num(b)).code
    return "hist_sub", [y.code, nb, centers]


def _sortrows_args(self, args):
    a = self.to_real(self.to_num(self.expr(args[0])))
    if a.t.rank == 1:
        a = _ex(f"{'col_mat' if a.t.orient == 'col' else 'row_mat'}({a.code})", mat("real"))
    elif a.t.rank == 0:
        a = _ex(f"reshape([{a.code}], [1, 1])", mat("real"))
    if len(args) > 1:
        c = self.to_int(self.to_num(self.expr(args[1])))
        cols = c.code if c.t.rank else f"[{c.code}]"
    else:
        cols = "[integer ::]"
    return a.code, cols


def _regexp_options(self, name, args):
    """(string code, pattern code, outputs, ignorecase, once) of regexp/regexpi; the
    outputs are 'start', 'end', 'match' or 'split' in the order asked."""
    if len(args) < 2:
        raise TranslateError(f"{name} needs a string and a pattern")
    sx, px = self.expr(args[0]), self.expr(args[1])
    if not (sx.t.known and px.t.known):
        return None
    if sx.t.base != "char" or px.t.base != "char":
        raise TranslateError(f"{name} is supported for a string and a pattern")
    icase = name == "regexpi"
    once = False
    outs = []
    for a in args[2:]:
        if not _is_str(a):
            raise TranslateError(f"{name}: options must be literal strings")
        v = a.value.lower()
        if v == "once":
            once = True
        elif v == "ignorecase":
            icase = True
        elif v == "matchcase":
            icase = False
        elif v in ("start", "end", "match", "split", "tokens"):
            outs.append(v)
        else:
            raise TranslateError(f"{name}: the '{a.value}' output or option is not supported")
    return sx.code, px.code, outs, icase, once


def _regexp_output(self, kind, scode, pcode, icase, once):
    ic = ".true." if icase else ".false."
    oc = ".true." if once else ".false."
    if kind in ("start", "end"):
        w = 1 if kind == "start" else 2
        return _ex(f"regexp_pos({scode}, {pcode}, {w}, {ic}, {oc})", vec("real", "row"))
    if kind == "match":
        if once:
            return _ex(f"regexp_match1({scode}, {pcode}, {ic})", CHAR)
        return _ex(f"regexp_match({scode}, {pcode}, {ic})", T("cell", 1, "row", None, CHAR))
    if kind == "tokens":
        if not once:
            # a cell array (one per match) of cell arrays of strings
            return _ex(f"regexp_tokens({scode}, {pcode}, {ic})",
                       T("cell", 1, "row", None, T("cell", 1, "row", None, CHAR)))
        return _ex(f"regexp_tokens1({scode}, {pcode}, {ic})", T("cell", 1, "row", None, CHAR))
    if once:
        raise TranslateError("regexp: 'split' with 'once' is not supported")
    return _ex(f"regexp_split({scode}, {pcode}, {ic})", T("cell", 1, "row", None, CHAR))


def _vec_of(self, e) -> str:
    """Code of a real vector from a scalar, vector or (one-row/column) matrix."""
    e = self.to_real(self.to_num(e))
    if e.t.rank == 0:
        return f"[{e.code}]"
    if e.t.rank == 2:
        return f"reshape({e.code}, [size({e.code})])"
    return e.code


def _gmres_call(self, args, nout):
    """[x, flag, relres, iter, resvec] = gmres(A, b, restart, tol, maxit, [], [], x0)."""
    from .translator import unknown
    def empty(i):
        return i >= len(args) or isinstance(args[i], A.Matrix) and not args[i].rows
    if 2 <= len(args) <= 8 and not (empty(5) and empty(6)):
        # preconditioned gmres is not translated: a call stops the program
        return ("exprs", _untranslated_solver(self, "gmres", nout))
    if not 2 <= len(args) <= 8:
        raise TranslateError("gmres needs between 2 and 8 arguments")
    self.sparse_ok(args[0])
    a = self.expr(args[0])
    bx = self.expr(args[1])
    if not _need([a, bx]):
        return ("exprs", [unknown()] * nout)
    def rvec(x):
        x = self.to_real(self.to_num(x))
        return x.code if x.t.rank == 1 else f"reshape({x.code}, [size({x.code})])" if x.t.rank == 2 \
            else f"[{x.code}]"
    restart = "0" if empty(2) else self.to_int(self.expr(args[2])).code
    tol = "-1.0_dp" if empty(3) else self.to_real(self.to_num(self.expr(args[3]))).code
    maxit = "0" if empty(4) else self.to_int(self.expr(args[4])).code
    x0 = "[real(dp) ::]" if empty(7) else rvec(self.expr(args[7]))
    if a.t.base == "sparse":
        fn, ac = "gmres_sp", a.code
    else:
        fn, ac = "gmres_d", self.as_matrix(self.to_real(self.to_num(a)))
    return ("call", fn, [ac, rvec(bx), restart, tol, maxit, x0],
            [vec("real", "col"), REAL, REAL, vec("real", "row"), vec("real", "col")])


def _ellipke_scalar(self, x, nout):
    """[k, e] = ellipke(m) of a scalar m: through the vector routine."""
    tk = self.temp_for(vec("real", "row"))
    te = self.temp_for(vec("real", "row"))
    self.pre.append(f"call ellipke_sub([{x.code}], {tk}, {te})")
    return ("exprs", [_ex(f"{tk}(1)", REAL), _ex(f"{te}(1)", REAL)][:max(nout, 1)])


def builtin_multi(self, name: str, args: list, nout: int):
    try:
        return _builtin_multi(self, name, args, nout)
    except TranslateError:
        ex = _undefined_call(self, name)
        if ex is None:
            raise
        return ("exprs", [ex] * nout)


# Krylov solvers that are not translated: a call stops the program (with a message)
_UNTRANSLATED_SOLVERS = {"pcg", "bicg", "bicgstab", "cgs", "pcr", "qmr", "tfqmr"}


def _untranslated_solver(self, name: str, nout: int):
    self.warn(f"{name} is not translated: the program stops if it is called")
    stop = f'error_value("{name}: not supported by the translation")'
    types = [vec("real", "col"), REAL, REAL, REAL, vec("real", "col")]
    return [_ex(f"[{stop}]" if t.rank else stop, t) for t in types[:nout]]


def _untranslated_factor(self, name: str):
    self.warn(f"{name} is not translated: the program stops if it is called")
    return _ex(f'reshape([error_value("{name}: not supported by the translation")], [1, 1])',
               mat("real"))


def _builtin_multi(self, name: str, args: list, nout: int):
    from .translator import Ex, unknown
    if name in _UNTRANSLATED_SOLVERS and 1 <= nout <= 5:
        return ("exprs", _untranslated_solver(self, name, nout))
    if name in ("ilu", "ichol") and 1 <= nout <= 3:
        return ("exprs", [_untranslated_factor(self, name)] * nout)
    if name == "o2f_spline_unmkpp" and 1 <= nout <= 4:
        # [breaks, coefs, pieces, order] = unmkpp(spline(x, y))
        x, y = (self.to_real(self.to_num(self.expr(a))) for a in args)
        if not (x.t.known and y.t.known):
            return ("exprs", [unknown()] * nout)
        flat = [_ex(f"reshape({e.code}, [size({e.code})])", vec("real", "col"))
                if e.t.rank == 2 else e for e in (x, y)]
        return ("call", "spline_unmkpp", [flat[0].code, flat[1].code],
                [vec("real", "row"), mat("real"), INT, INT][:nout])
    if name == "gmres" and nout >= 2:
        return _gmres_call(self, args, nout)
    if name in ("max", "min") and len(args) == 1 and not isinstance(args[0], A.Pre):
        # [m, i] = max(X) of a matrix: along its first dimension that is not 1
        x = self.expr(args[0])
        if x.t.known and x.t.rank == 2 and x.t.base in ("int", "real", "bool"):
            if not re.fullmatch(r"\w+", x.code):
                tmp = self.temp_for(x.t)
                self.pre.append(f"{tmp} = {x.code}")
                x = Ex(tmp, x.t)
            if x.t.orient == "vec":
                flat = Ex(f"reshape({x.code}, [size({x.code})])", T(x.t.base, 1, "col"))
                return builtin_multi(self, name, [A.Pre(flat)], nout)
            return builtin_multi(self, name, [A.Pre(Ex(f"first_dim({x.code})", x.t))], nout)
    if name in ODE_SOLVERS:
        return _ode_solver(self, name, args, nout)
    if name == "hist" and 1 <= len(args) <= 2 and nout <= 2:
        return ("call", *_hist_args(self, args), [vec("real", "row"), vec("real", "row")])
    if name in ("regexp", "regexpi") and nout >= 2:
        o = _regexp_options(self, name, args)
        if o is None:
            return ("exprs", [unknown()] * nout)
        scode, pcode, outs, icase, once = o
        if not outs:
            outs = ["start", "end"]
        if len(outs) < nout:
            raise TranslateError(f"{name}: name each output wanted ('start', 'end', 'match', 'split')")
        return ("exprs", [_regexp_output(self, k, scode, pcode, icase, once) for k in outs[:nout]])
    if name == "deconv" and len(args) == 2 and nout <= 2:
        ys, a = (self.expr(x) for x in args)
        if not _need([ys, a]):
            return ("exprs", [unknown()] * nout)
        yv, av = (_vec_of(self, e) for e in (ys, a))
        o = ys.t.orient if ys.t.rank == 1 else "row"
        return ("call", "deconv_v", [yv, av], [vec("real", o), vec("real", o)])
    if name == "fscanf" and 2 <= len(args) <= 3 and nout == 2:
        fx = [self.expr(a) for a in args]
        if not _need(fx):
            return ("exprs", [unknown()] * nout)
        if _is_str(args[1]) and any(c in args[1].value for c in ("%s", "%c", "%[")):
            raise TranslateError("fscanf: only numeric conversions are supported")
        one = ("call", "fscanf_sub", [self.to_int(fx[0]).code, fx[1].code, "-1"],
               [vec("real", "col"), REAL])
        if len(args) == 2:
            return one
        if fx[2].t.rank == 0 and not (isinstance(args[2], A.Id) and args[2].name in ("Inf", "inf")):
            return ("call", "fscanf_sub", [self.to_int(fx[0]).code, fx[1].code,
                                           self.to_int(fx[2]).code], [vec("real", "col"), REAL])
        size = args[2]
        if isinstance(size, A.Matrix) and len(size.rows) == 1 and len(size.rows[0]) == 2:
            m = self.to_int(self.expr(size.rows[0][0])).code
            return ("call", "fscanf_sub_m", [self.to_int(fx[0]).code, fx[1].code, m],
                    [mat("real"), REAL])
        return one
    if name == "sscanf" and len(args) in (2, 3) and 2 <= nout <= 4:
        exs = [self.expr(a) for a in args]
        if not _need(exs):
            return ("exprs", [unknown()] * nout)
        if _is_str(args[1]) and any(c in args[1].value for c in ("%s", "%c", "%[")):
            raise TranslateError("sscanf: only numeric conversions are supported")
        if exs[0].t.base != "char" or exs[1].t.base != "char":
            raise TranslateError("sscanf needs a string and a format")
        lim = ["-1"]
        if len(args) == 3:
            if exs[2].t.rank != 0:
                raise TranslateError("sscanf: only a scalar size is supported")
            lim = [self.to_int(exs[2]).code]
        return ("call", "sscanf_sub", [exs[0].code, exs[1].code] + lim,
                [vec("real", "col"), REAL, CHAR, REAL])
    if name in ("contour", "contourf", "contour3", "contourc", "frame2im", "getframe"):
        # drawing is not translated: placeholder values for the contour matrix and
        # the graphics handle
        return ("exprs", [_ex("0.0_dp", REAL) for _ in range(nout)])
    if name == "fread" and 1 <= len(args) <= 3 and nout == 2:
        fid, n = _fread_args(self, args)
        return ("call", "fread_sub", [fid, n], [vec("real", "col"), REAL])
    if name == "log2" and len(args) == 1 and nout == 2:
        # [f, e] = log2(x): x = f * 2^e with 0.5 <= |f| < 1
        x = self.to_real(self.to_num(self.expr(args[0])))
        if x.t.rank != 0:
            raise TranslateError("[f, e] = log2(x) is supported for scalars")
        return ("call", "log2_sub", [x.code], [REAL, REAL])
    if name == "ind2sub" and len(args) == 2 and nout == 2:
        # i = mod(ind - 1, m) + 1, j = floor((ind - 1) / m) + 1
        d = args[0]
        if isinstance(d, A.Matrix) and len(d.rows) == 1 and len(d.rows[0]) >= 1:
            m = d.rows[0][0]
        else:
            m = A.Index(d, [A.Num("1")])
        k = A.BinOp("-", args[1], A.Num("1"))
        i = A.BinOp("+", A.Index(A.Id("mod"), [k, m]), A.Num("1"))
        j = A.BinOp("+", A.Index(A.Id("floor"), [A.BinOp("./", k, m)]), A.Num("1"))
        return ("exprs", [self.expr(i), self.expr(j)])
    if name == "gradient" and len(args) in (1, 2, 3) and nout == 2:
        exs = [self.expr(a) for a in args]
        if not _need(exs):
            return ("exprs", [unknown()] * nout)
        z = self.to_real(self.to_num(exs[0]))
        if z.t.rank != 2:
            raise TranslateError("[gx, gy] = gradient(z) is supported for matrices")
        sp = [self.to_real(self.to_num(e)) for e in exs[1:]]
        if any(e.t.rank != 0 for e in sp):
            raise TranslateError("gradient: only scalar spacings are supported")
        hx = sp[0].code if sp else "1.0_dp"
        hy = sp[-1].code if sp else "1.0_dp"
        return ("call", "gradient2", [z.code, hx, hy], [mat("real"), mat("real")])
    if name == "fminbnd" and nout in (3, 4):
        first = _handle_builtin(self, name, args[:4])
        if not first.t.known:
            return ("exprs", [unknown()] * nout)
        fcall = first.code.split("(", 1)
        outs = [first.t, REAL, REAL] + ([REAL] if nout == 4 else [])
        fn = "fminbnd_sub4" if nout == 4 else "fminbnd_sub3"
        return ("call", fn, _split_top_args(fcall[1][:-1]), outs)
    if name == "quad" and nout == 2:
        # [q, ier] = quad(...): QUADPACK's error code is 0 when it succeeds
        first = _handle_builtin(self, name, args)
        return ("exprs", [first, _ex("0.0_dp", REAL)])
    if name == "fsolve" and nout in (2, 3):
        first = _handle_builtin(self, name, args)
        if not first.t.known:
            return ("exprs", [unknown()] * nout)
        fcall = first.code.split("(", 1)
        if fcall[0] == "fsolve" and first.t.rank == 1:
            outs = [first.t, first.t, REAL]
            return ("call", "fsolve_sub_v", _split_top_args(fcall[1][:-1]), outs[:3])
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
        if x.t.rank == 3:
            v = x.code
            if nout == 2:
                # [m, n] = size(A) of a 3-D A: n holds the remaining dimensions
                return ("exprs", [_ex(f"size({v}, 1)", INT), _ex(f"size({v}, 2) * size({v}, 3)", INT)])
            outs = [_ex(f"size({v}, {d})", INT) for d in (1, 2, 3)]
        else:
            outs = [_size_dim(self, x, 1), _size_dim(self, x, 2)]
        for _ in range(len(outs), nout):
            outs.append(_ex("1", INT))
        return ("exprs", outs[:nout])
    if name == "weekday" and nout == 2 and len(exs) in (1, 2) and exs[0].t.rank == 0 \
            and not _is_str(args[0]):
        if len(args) == 2 and not _is_str(args[1]):
            raise TranslateError("weekday needs a literal format ('short' or 'long')")
        long_ = ".true." if len(args) == 2 and args[1].value.lower() == "long" else ".false."
        n = self.builtin("weekday", args[:1])
        return ("exprs", [n, _ex(f"weekday_name(nint({n.code}), {long_})", CHAR)])
    if name in ("max", "min") and len(exs) == 1 and exs[0].t.base == "complex" \
            and exs[0].t.rank == 1 and nout == 2:
        x = exs[0]
        big = ".true." if name == "max" else ".false."
        return ("exprs", [_ex(f"{name}_z({x.code})", T("complex")),
                          _ex(f"maxmin_zi({x.code}, {big})", INT)])
    if name in ("max", "min"):
        return ("exprs", _maxmin(self, name, args, exs, nout))
    if name == "sort":
        x = self.to_num(exs[0])
        desc = any(_is_str(a) and a.value.lower() == "descend" for a in args[1:])
        if x.t.rank == 2 and x.t.base != "complex" and not any(
                not _is_str(a) for a in args[1:]):
            argc = [self.to_real(x).code] + ([".true."] if desc else [".false."])
            return ("call", "sort_index", argc, [mat("real"), T("int", 2)])
        if x.t.rank != 1:
            raise TranslateError("[s, i] = sort(x) is supported for vectors only")
        if x.t.base != "complex":
            x = self.to_real(x)
        argc = [x.code] + ([".true."] if desc else [".false."])
        return ("call", "sort_index", argc, [x.t, T("int", 1, x.t.orient)])
    if name == "eig" and len(exs) == 1 and exs[0].t.base == "complex" and exs[0].t.rank == 2:
        # [V, D] = eig(A) of a complex matrix: LAPACK's zgeev
        return ("call", "eig_zvec", [exs[0].code], [mat("complex"), mat("complex")])
    if name == "eig":
        x = self.to_real(self.to_num(exs[0]))
        xc = x.code if x.t.rank == 2 else self.as_matrix(x)
        return ("call", "eig_sym", [xc], [mat("real"), mat("real")])
    if name == "svd" and len(exs) >= 1:
        x = self.to_real(self.to_num(exs[0]))
        econ = "1" if len(args) > 1 else "0"
        return ("call", "svd_sub", [x.code, econ], [mat("real")] * 3)
    if name == "gallery" and args and _is_str(args[0]) and args[0].value == "house" and nout > 2:
        # Octave 6's gallery('house', x) returns [v, beta] only
        return ("exprs", [Ex('error_value("some elements undefined in return list")', REAL)] * nout)
    if name == "planerot" and len(exs) == 1 and exs[0].t.base != "complex":
        x = self.to_real(self.to_num(exs[0]))
        xc = x.code if x.t.rank == 1 else f"reshape({x.code}, [size({x.code})])"
        return ("call", "planerot_sub", [xc], [mat("real"), vec("real", "col")])
    if name == "ellipj" and len(exs) == 2 and all(x.t.base != "complex" for x in exs):
        u, m = (self.to_real(self.to_num(x)) for x in exs)
        rank = max(u.t.rank, m.t.rank)
        if rank <= 1 and not (u.t.rank and m.t.rank and u.t.orient != m.t.orient):
            t = REAL if rank == 0 else (u.t if u.t.rank else m.t)
            outs = [self.temp_for(t) for _ in range(3)]
            if rank:
                for o in outs:
                    self.pre.append(f"{o} = 0.0_dp * ({u.code}) * ({m.code})")
            self.pre.append(f"call ellipj_one({u.code}, {m.code}, {', '.join(outs)})")
            return ("exprs", [_ex(o, t) for o in outs][:max(nout, 1)])
    if name == "ellipke" and len(exs) == 1 and exs[0].t.base != "complex":
        x = self.to_real(self.to_num(exs[0]))
        if x.t.rank == 0:
            return _ellipke_scalar(self, x, nout)
        if x.t.rank == 1:
            return ("call", "ellipke_sub", [x.code], [x.t, x.t])
    if name == "hess" and len(exs) == 1 and exs[0].t.base != "complex":
        x = self.to_real(self.to_num(exs[0]))
        return ("call", "hess_sub", [self.as_matrix(x)], [mat("real"), mat("real")])
    if name == "histc" and len(exs) == 2:
        x, e = (self.to_real(self.to_num(v)) for v in exs)
        if x.t.rank == 0:
            return ("call", "histc_sub1", [x.code, e.code], [T("real", 1, "col"), REAL])
        xc = x.code if x.t.rank == 1 else f"[{x.code}]" if x.t.rank == 0 else \
            f"reshape({x.code}, [size({x.code})])"
        no = (x.t.orient if x.t.rank == 1 else e.t.orient) or "row"
        return ("call", "histc_sub", [xc, e.code], [T("real", 1, no),
                                                    T("real", 1, x.t.orient or "row")])
    if name == "rref" and len(exs) == 1:
        x = self.to_real(self.to_num(exs[0]))
        return ("call", "rref_sub", [x.code], [mat("real"), vec("real", "row")])
    if name == "gcd" and len(exs) == 2 and nout >= 2:
        a, b = (self.to_real(self.to_num(v)) for v in exs)
        if a.t.rank <= 1 and b.t.rank <= 1 and (a.t.rank or b.t.rank):
            v = a if a.t.rank else b
            ac = a.code if a.t.rank else f"[{a.code}]"
            bc = b.code if b.t.rank else f"[{b.code}]"
            vt = T("real", 1, v.t.orient)
            return ("call", "gcd_ext_v", [ac, bc], [vt, vt, vt])
        if a.t.rank or b.t.rank:
            raise TranslateError("[g, c, d] = gcd(a, b) is supported for scalars only")
        return ("call", "gcd_ext", [a.code, b.code], [REAL, REAL, REAL])
    if name == "ismember" and len(exs) == 2 and len(args) == 3 and _is_str(args[2]) \
            and args[2].value == "rows":
        a, s_ = (self.to_real(self.to_num(v)) for v in exs)
        a, s_ = (_ex(f"reshape([{v.code}], [1, size([{v.code}])])", mat("real"))
                 if v.t.rank < 2 else v for v in (a, s_))
        return ("call", "ismember_rows", [a.code, s_.code],
                [T("bool", 1, "col"), T("real", 1, "col")])
    if name == "ismember" and len(exs) == 2 and exs[1].t.base != "cell" and exs[0].t.base != "char":
        a, s_ = (self.to_real(self.to_num(v)) for v in exs)
        ac = a.code if a.t.rank else f"[{a.code}]"
        sc_ = s_.code if s_.t.rank == 1 else f"[{s_.code}]" if s_.t.rank == 0 else \
            f"reshape({s_.code}, [size({s_.code})])"
        bt = T("bool", a.t.rank, a.t.orient) if a.t.rank == 1 else BOOL
        lt = T("real", a.t.rank, a.t.orient) if a.t.rank == 1 else REAL
        if a.t.rank == 0:
            return ("call", "ismember_loc_s", [a.code, sc_], [BOOL, REAL])
        return ("call", "ismember_loc", [ac, sc_], [bt, lt])
    if name == "lu" and len(exs) == 1:
        x = self.to_real(self.to_num(exs[0]))
        x = _ex(self.as_matrix(x), mat("real"))       # a vector is a one-row (column) matrix
        return ("call", "lu_sub", [x.code, str(nout)], [mat("real")] * 3)
    if name == "qr" and nout == 3 and len(exs) in (1, 2):
        # [Q, R, P] = qr(A [, 'vector']): column pivoting
        x = self.to_real(self.to_num(exs[0]))
        x = _ex(self.as_matrix(x), mat("real"))
        as_vec = len(args) == 2 and _is_str(args[1]) and args[1].value in ("vector", "0") \
            or len(args) == 2 and isinstance(args[1], A.Num) and args[1].text == "0"
        econ = len(args) == 2 and isinstance(args[1], A.Num) and args[1].text == "0"
        return ("call", "qrp_sub", [x.code, "1" if as_vec else "0", "1" if econ else "0"],
                [mat("real"), mat("real"), mat("real")])
    if name == "qr" and len(exs) == 1:
        x = self.to_real(self.to_num(exs[0]))
        x = _ex(self.as_matrix(x), mat("real"))       # a vector is a one-row (column) matrix
        return ("call", "qr_sub", [x.code], [mat("real"), mat("real")])
    if name == "chol" and len(exs) == 1:
        x = self.to_real(self.to_num(exs[0]))
        x = _ex(self.as_matrix(x), mat("real"))       # a vector is a one-row (column) matrix
        return ("call", "chol_sub", [x.code], [mat("real"), REAL])
    if name == "unique" and len(exs) == 1 and any(_is_str(a) and a.value == "rows" for a in args):
        x = self.to_real(self.to_num(exs[0]))
        if x.t.rank == 1:
            x = _ex(f"{'col_mat' if x.t.orient == 'col' else 'row_mat'}({x.code})", mat("real"))
        return ("call", "unique_rows_sub", [x.code], [mat("real"), vec("real", "col"),
                                                      vec("real", "col")])
    if name == "unique" and len(exs) == 1:
        x = self.to_real(self.to_num(exs[0]))
        if x.t.rank == 2:
            # a matrix: its elements in column order, the results as columns
            return ("call", "unique_sub", [f"reshape({x.code}, [size({x.code})])"],
                    [vec("real", "col"), T("int", 1, "col"), T("int", 1, "col")])
        if x.t.rank != 1:
            raise TranslateError("[u, i, j] = unique(x) is supported for vectors only")
        return ("call", "unique_sub", [x.code], [x.t, T("int", 1, "col"), T("int", 1, "col")])
    if name == "find" and nout in (2, 3) and len(exs) == 1:
        x = exs[0]
        if x.t.rank == 0:
            x = _ex(f"reshape([{x.code}], [1, 1])", mat(x.t.base))
        elif x.t.rank != 2:
            x = _ex(f"{'col_mat' if x.t.orient == 'col' else 'row_mat'}({x.code})", mat(x.t.base))
        if x.t.base == "bool":
            x = _ex(f"merge(1.0_dp, 0.0_dp, {x.code})", mat("real"))
        if x.t.base == "complex":
            # positions of the nonzero entries, and the complex values in that order
            z = x.code
            if not re.fullmatch(r"\w+", z):
                tz = self.temp_for(mat("complex"))
                self.pre.append(f"{tz} = {z}")
                z = tz
            r = self.temp_for(vec("int", "col"))
            c = self.temp_for(vec("int", "col"))
            v = self.temp_for(vec("real", "col"))
            self.pre.append(f"call find_rc(merge(1.0_dp, 0.0_dp, {z} /= (0.0_dp, 0.0_dp)), {r}, {c}, {v})")
            outs = [_ex(r, vec("int", "col")), _ex(c, vec("int", "col")),
                    _ex(f"pack({z}, {z} /= (0.0_dp, 0.0_dp))", vec("complex", "col"))]
            return ("exprs", outs[:nout])
        x = self.to_real(x)
        return ("call", "find_rc", [x.code], [vec("int", "col"), vec("int", "col"),
                                             vec("real", "col")])
    if name in ("meshgrid", "ndgrid") and len(exs) == 3 and nout == 3:
        x, y, z = (self.to_real(self.to_num(v)) for v in exs)
        x, y, z = (Ex(f"reshape({v.code}, [size({v.code})])", vec("real", "col"))
                   if v.t.rank == 2 else v for v in (x, y, z))
        nx, ny, nz = (f"size({v.code})" for v in (x, y, z))
        t3 = T("real", 3)
        if name == "ndgrid":
            return ("exprs", [_ex(f"spread(spread({x.code}, 2, {ny}), 3, {nz})", t3),
                              _ex(f"spread(spread({y.code}, 1, {nx}), 3, {nz})", t3),
                              _ex(f"spread(spread({z.code}, 1, {nx}), 2, {ny})", t3)])
        return ("exprs", [_ex(f"spread(spread({x.code}, 1, {ny}), 3, {nz})", t3),
                          _ex(f"spread(spread({y.code}, 2, {nx}), 3, {nz})", t3),
                          _ex(f"spread(spread({z.code}, 1, {ny}), 2, {nx})", t3)])
    if name == "meshgrid":
        x = self.to_real(exs[0])
        y = self.to_real(exs[1]) if len(exs) > 1 else x
        return ("exprs", [_ex(f"spread({x.code}, 1, size({y.code}))", mat("real")),
                          _ex(f"spread({y.code}, 2, size({x.code}))", mat("real"))])
    if name == "ndgrid":
        x = self.to_real(exs[0])
        y = self.to_real(exs[1]) if len(exs) > 1 else x
        return ("exprs", [_ex(f"spread({x.code}, 2, size({y.code}))", mat("real")),
                          _ex(f"spread({y.code}, 1, size({x.code}))", mat("real"))])
    if name == "strtok" and 1 <= len(args) <= 2:
        xs = [self.expr(a) for a in args]
        d = xs[1].code if len(xs) == 2 else \
            "char(32)//char(9)//char(10)//char(11)//char(12)//char(13)//char(0)"
        return ("call", "strtok_sub", [xs[0].code, d], [CHAR, CHAR])
    if name == "sphere" and len(args) <= 1:
        n = self.to_int(self.expr(args[0])).code if args else "20"
        return ("call", "sphere_sub", [n], [mat("real")] * 3)
    if name == "inpolygon" and len(args) == 4 and nout == 2:
        xs = [self.to_real(self.to_num(self.expr(a))) for a in args]
        def flat(x):
            return x.code if x.t.rank == 1 else f"[{x.code}]" if x.t.rank == 0 else \
                f"reshape({x.code}, [size({x.code})])"
        o = T("bool", 1, xs[0].t.orient if xs[0].t.rank == 1 else "col")
        return ("call", "inpolygon_sub", [flat(x) for x in xs], [o, o])
    if name == "fileparts" and len(args) == 1:
        return ("call", "fileparts_sub", [self.expr(args[0]).code], [CHAR, CHAR, CHAR])
    if name == "sortrows":
        a, cols = _sortrows_args(self, args)
        return ("call", "sortrows_sub", [a, cols], [mat("real"), vec("int", "col")])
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
    if not knows_function(name):
        self.warn(f"'{name}' is undefined: the program stops if it is called")
        return ("exprs", [_ex(f'undefined_function("{name}")', REAL)] * nout)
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
        if isinstance(fnode, A.Id):
            sc, t = self.lookup_var(fnode.name)
            if sc is not None and t.base in ("real", "int", "bool", "empty", "char"):
                # a number (often [] for "no function", tested before the call):
                # Octave stops if the call is made
                self.warn("feval of a value that is not a function: the program stops "
                          "if the call is made")
                return Ex('error_value("feval: FUNC must be a string or function handle")', REAL)
        raise TranslateError("feval needs a function handle or name")
    if name == "arrayfun" and len(rest) == 3 and _is_str(rest[1]) \
            and rest[1].value.lower() == "uniformoutput" and not isinstance(rest[0], A.Str):
        # arrayfun(f, x, 'UniformOutput', u): cellfun over num2cell(x)
        cells = A.Index(A.Id("num2cell", 0), [rest[0]], 0)
        return self.expr(A.Index(A.Id("cellfun", 0), [fnode, cells, rest[1], rest[2]], 0))
    if name == "arrayfun":
        if not rest or any(isinstance(a, A.Str) for a in rest):
            raise TranslateError("arrayfun is supported with array arguments only")
        vs = [self.expr(a) for a in rest]
        if any(not v.t.known for v in vs):
            return unknown()
        # a scalar is one element
        vs = [_ex(f"[{v.code}]", T(v.t.base, 1, "row")) if v.t.rank == 0 and v.t.base in
              ("int", "real", "bool", "complex") else v for v in vs]
        if any(v.t.rank != 1 for v in vs):
            raise TranslateError("arrayfun is supported for vectors only")
        ets = tuple(normalize_arg(v.t.elem()) for v in vs)
        proc = self.handle_arg(fnode, ets)
        if proc == "?":
            return unknown()
        spec = _last_spec(self, fnode, ets)
        if spec is None or not spec.result.known:
            return unknown()
        if self.mode == "emit":
            k = self.scope.new_temp("i", INT)
        else:
            k = "i_"
        arrs = []
        for v in vs:
            arr = v.code
            if not arr.isidentifier():
                arr = self.temp_for(v.t)
                self.pre.append(f"{arr} = {v.code}")
            arrs.append(arr)
        elems = ", ".join(self.actual_arg(Ex(f"{a}({k})", v.t.elem()), et)
                          for a, v, et in zip(arrs, vs, ets))
        rt = spec.result
        return _ex(f"[({proc}({elems}), {k} = 1, size({arrs[0]}))]", T(rt.base, 1, vs[0].t.orient))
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
        if name == "fminbnd":
            # optimset's TolX, MaxIter, MaxFunEvals for this call (or the defaults)
            o = exs[2] if len(exs) > 2 else None
            oc = self.to_real(o).code if o is not None and o.t.rank == 1 else "[real(dp) ::]"
            self.pre.append(f"call optim_options({oc})")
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
