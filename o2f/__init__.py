"""o2f: translate a subset of Octave/MATLAB to modern Fortran."""

from __future__ import annotations

import os
import re
from pathlib import Path

from . import ast as A
from .fortran_lines import wrap_source
from .rewrite import clone_string_params, literal_rewrites, propagate_string_params, split_program
from .lexer import OctaveSyntaxError
from .parser import parse
from .translator import TranslateError, Translator, walk_nodes

__all__ = ["translate_file", "translate_source", "OctaveSyntaxError", "TranslateError",
           "RUNTIME_PATH"]
__version__ = "0.1.0"

def _find_runtime() -> Path:
    """runtime/octave_rt.f90 of a source checkout, or the copy installed with the
    package (o2f/runtime)."""
    here = Path(__file__).resolve().parent
    for p in (here.parent / "runtime" / "octave_rt.f90", here / "runtime" / "octave_rt.f90"):
        if p.is_file():
            return p
    return here.parent / "runtime" / "octave_rt.f90"


RUNTIME_PATH = _find_runtime()


def _called_names(prog: A.Program) -> set[str]:
    names = set()
    for node in walk_nodes(prog.body):
        if isinstance(node, A.Id):
            names.add(node.name)
        elif isinstance(node, A.FuncHandle):
            names.add(node.name)
    for f in prog.functions.values():
        for node in walk_nodes(f.body):
            if isinstance(node, A.Id):
                names.add(node.name)
            elif isinstance(node, A.FuncHandle):
                names.add(node.name)
    for node in walk_nodes([prog.body] + [f.body for f in prog.functions.values()]):
        if isinstance(node, A.Command) and node.words:
            names.add(node.words[0])        # command syntax: f a b
    return names | _string_function_names(prog)


# builtins whose first argument may name a function by a string
_FUNCTION_ARG_BUILTINS = {"feval", "str2func", "ode45", "ode23", "ode113", "ode15s", "ode23s",
                          "fzero", "fminsearch", "fminbnd", "fminunc", "fsolve", "lsqnonlin",
                          "quad", "quadl", "quadv", "quadgk", "integral", "integral2",
                          "integral3", "dblquad", "triplequad", "arrayfun", "cellfun", "fplot",
                          "ezplot", "lsode", "deval"}


def _string_function_names(prog: A.Program) -> set[str]:
    """Names given by string literals where a function may be named: the first
    argument of feval, ode45, fzero, ... and the arguments of the program's own
    functions (which may feval them)."""
    names = set()
    for node in walk_nodes([prog.body] + [f.body for f in prog.functions.values()]):
        if not (isinstance(node, A.Index) and isinstance(node.base, A.Id)):
            continue
        if node.base.name in _FUNCTION_ARG_BUILTINS:
            args = node.args[:1]
        elif node.base.name in prog.functions:
            args = node.args
        else:
            continue
        for a in args:
            if isinstance(a, A.Str) and re.fullmatch(r"[A-Za-z]\w*", a.value.strip()):
                names.add(a.value.strip())
    return names


def _addpath_dirs(prog: A.Program, base: Path, nodes=None) -> list[Path]:
    """Existing directories named by addpath with literal arguments (in ``nodes``,
    by default the whole program)."""
    words: list[str] = []
    if nodes is None:
        nodes = [prog.body] + [f.body for f in prog.functions.values()]
    for node in walk_nodes(nodes):
        if isinstance(node, A.Index) and isinstance(node.base, A.Id) \
                and node.base.name == "addpath":
            words += [a.value for a in node.args if isinstance(a, A.Str)]
        elif isinstance(node, A.Command) and node.words and node.words[0] == "addpath":
            words += list(node.words[1:])
    out = []
    for w in words:
        for part in w.split(os.pathsep if os.pathsep in w else "\0"):
            if part.startswith("-"):
                continue
            d = (base / part).resolve() if not os.path.isabs(part) else Path(part)
            if d.is_dir():
                out.append(d)
    return out


def _is_script_call(st, name: str) -> bool:
    if isinstance(st, A.ExprStmt):
        e = st.expr
        return (isinstance(e, A.Id) and e.name == name
                or isinstance(e, A.Index) and isinstance(e.base, A.Id) and e.base.name == name
                and not e.args)
    return isinstance(st, A.Command) and st.words == [name]


def _is_script_paren_call(st, name: str) -> bool:
    """name(args) of a script: Octave rejects arguments ("invalid call to script")."""
    return isinstance(st, A.ExprStmt) and isinstance(st.expr, A.Index) \
        and isinstance(st.expr.base, A.Id) and st.expr.base.name == name and bool(st.expr.args)


def _inline_script(stmts: list, name: str, script) -> tuple[list, bool]:
    """Replace the statements ``name`` (a script call) in ``stmts`` by the script's
    body; ``script`` is (body, path)."""
    import copy
    body, path = script
    out = []
    found = False
    for st in stmts:
        if _is_script_call(st, name):
            out.extend(copy.deepcopy(body))
            found = True
            continue
        if _is_script_paren_call(st, name):
            out.append(A.ExprStmt(A.Index(A.Id("error", st.line),
                                          [A.Str(f"invalid call to script {path}", st.line)],
                                          st.line), printed=False, line=st.line))
            found = True
            continue
        if isinstance(st, A.If):
            new = []
            for c, b in st.clauses:
                b2, f = _inline_script(b, name, script)
                found |= f
                new.append((c, b2))
            st.clauses = new
            if st.else_body:
                st.else_body, f = _inline_script(st.else_body, name, script)
                found |= f
        elif isinstance(st, A.Switch):
            new = []
            for c, b in st.cases:
                b2, f = _inline_script(b, name, script)
                found |= f
                new.append((c, b2))
            st.cases = new
            if st.otherwise:
                st.otherwise, f = _inline_script(st.otherwise, name, script)
                found |= f
        elif isinstance(st, (A.For, A.While, A.DoUntil, A.TryCatch)):
            st.body, f = _inline_script(st.body, name, script)
            found |= f
            if isinstance(st, A.TryCatch):
                st.catch_body, f = _inline_script(st.catch_body, name, script)
                found |= f
        out.append(st)
    return out, found


def _apply_scripts(prog: A.Program, scripts: dict) -> bool:
    """Inline the known scripts wherever they are called (scripts may call scripts)."""
    any_call = False
    for _ in range(20):
        changed = False
        for name, body in scripts.items():
            prog.body, f = _inline_script(prog.body, name, body)
            changed |= f
            for fn in prog.functions.values():
                fn.body, f = _inline_script(fn.body, name, body)
                changed |= f
        any_call |= changed
        if not changed:
            break
    return any_call


def _function_file_sig(name: str, prog: A.Program, search_dirs: list, cache: dict):
    """(number of parameters, number of outputs, has varargin) of function ``name``."""
    if name in cache:
        return cache[name]
    sig = None
    f = prog.functions.get(name)
    if f is None:
        for d in search_dirs:
            p = d / f"{name}.m"
            if p.is_file() and f"{name}.m" in os.listdir(d):     # the exact case
                try:
                    sub = parse(p.read_text(encoding="utf-8", errors="replace"))
                except OctaveSyntaxError:
                    break
                if sub.functions and not sub.body:
                    f = next(iter(sub.functions.values()))
                break
    if f is not None:
        sig = (len(f.params), len(f.outputs), "varargin" in f.params)
    cache[name] = sig
    return sig


def _replace_node(root, old, new) -> None:
    """Replace node ``old`` (by identity) by ``new`` within ``root``."""
    for n in walk_nodes([root]):
        for k, v in vars(n).items():
            if v is old:
                setattr(n, k, new)
            elif isinstance(v, list):
                for i, x in enumerate(v):
                    if x is old:
                        v[i] = new


def _feval_name_rewrite(prog: A.Program, search_dirs: list) -> None:
    """[a, b] = feval(name, ...) with name a variable holding text: an if-chain
    calling, by name, the program's functions named in its string literals."""
    nodes = [prog.body] + [f.body for f in prog.functions.values()]
    strings = sorted({n.value for n in walk_nodes(nodes) if isinstance(n, A.Str)
                      and re.fullmatch(r"[A-Za-z]\w*", n.value)})
    if not strings:
        return
    cache: dict = {}
    handle_params = set()        # (function, position) passed a function handle somewhere
    for n in walk_nodes(nodes):
        if isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.base.name in prog.functions:
            for k, a in enumerate(n.args):
                if isinstance(a, (A.FuncHandle, A.AnonFunc)):
                    handle_params.add((n.base.name, k))
    changed = True
    while changed:
        # a handle parameter passed on to another function makes that one's too
        changed = False
        for f in prog.functions.values():
            hp = {f.params[j] for (nm, j) in handle_params if nm == f.name and j < len(f.params)}
            if not hp:
                continue
            for n in walk_nodes(f.body):
                if isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.base.name in prog.functions:
                    for k, a in enumerate(n.args):
                        if isinstance(a, A.Id) and a.name in hp and (n.base.name, k) not in handle_params:
                            handle_params.add((n.base.name, k))
                            changed = True

    counter = []

    def rewrite(stmts, fn):
        out = []
        for st in stmts:
            for v in vars(st).values():
                if isinstance(v, list) and v and all(isinstance(x, A.Node) for x in v):
                    v[:] = rewrite(v, fn)
                elif isinstance(v, list):
                    for x in v:
                        if isinstance(x, tuple) and len(x) == 2 and isinstance(x[1], list):
                            x[1][:] = rewrite(x[1], fn)
            e = getattr(st, "expr", None)
            if isinstance(st, (A.Assign, A.ExprStmt)) and e is not None and not (
                    isinstance(e, A.Index) and isinstance(e.base, A.Id) and e.base.name == "feval"):
                # feval(name, ...) inside an expression: through a temporary
                for sub in list(walk_nodes([e])):
                    if isinstance(sub, A.Index) and isinstance(sub.base, A.Id) \
                            and sub.base.name == "feval" and sub.args \
                            and isinstance(sub.args[0], A.Id):
                        tmp = f"feval_value_{len(counter)}"
                        trial = rewrite([A.Assign([A.Id(tmp, st.line)], sub, False, line=st.line)], fn)
                        if isinstance(trial[0], A.If):
                            counter.append(tmp)
                            out.extend(trial)
                            _replace_node(st, sub, A.Id(tmp, st.line))
            if isinstance(st, A.Assign) and st.op == "=" and isinstance(e, A.Index) \
                    and isinstance(e.base, A.Id) and e.base.name == "feval" and e.args \
                    and isinstance(e.args[0], A.Id):
                var = e.args[0].name
                body = fn.body if fn is not None else prog.body
                handle = any(isinstance(n, A.Assign) and any(isinstance(t, A.Id) and t.name == var
                                                              for t in n.targets)
                             and isinstance(n.expr, (A.FuncHandle, A.AnonFunc))
                             for n in walk_nodes(body))
                if fn is not None and var in fn.params \
                        and (fn.name, fn.params.index(var)) in handle_params:
                    handle = True
                nout, nargs = len(st.targets), len(e.args) - 1
                cands = []
                if not handle:
                    for nm in strings:
                        sig = _function_file_sig(nm, prog, search_dirs, cache)
                        if sig and sig[1] >= nout and (sig[0] >= nargs or sig[2]):
                            cands.append(nm)
                if cands:
                    clauses = [(A.Index(A.Id("strcmp", st.line), [A.Id(var, st.line), A.Str(nm, st.line)],
                                        st.line),
                                [A.Assign(st.targets, A.Index(A.Id(nm, st.line), e.args[1:], st.line),
                                          st.printed, line=st.line)])
                               for nm in cands]
                    err = A.ExprStmt(A.Index(A.Id("error", st.line),
                                             [A.Str("feval: function not found", st.line)], st.line),
                                     False, line=st.line)
                    out.append(A.If(clauses, [err], line=st.line))
                    continue
            out.append(st)
        return out

    prog.body[:] = rewrite(prog.body, None)
    for f in prog.functions.values():
        f.body[:] = rewrite(f.body, f)


def _qualify_path_calls(prog: A.Program, search_dirs: list) -> None:
    """A name defined by files in more than one added directory: which file Octave
    calls depends on the path at the time of the call.  A function that adds one
    directory (addpath) calls the file of that directory, and a function loaded
    from a directory calls its neighbours there: such calls get a name of their own
    (prog.o2f_qualified maps it to the file)."""
    if not search_dirs:
        return
    main = search_dirs[0].resolve()
    quals = getattr(prog, "o2f_qualified", None)
    if quals is None:
        quals = prog.o2f_qualified = {}
    others = [d.resolve() for d in search_dirs[1:]]
    for f in list(prog.functions.values()):
        adds = {d.resolve() for d in _addpath_dirs(prog, search_dirs[0], [f.body])}
        home = next(iter(adds)) if len(adds) == 1 else getattr(f, "o2f_dir", None)
        if home is None or home == main:
            continue
        local = set(f.params) | set(f.outputs) | {
            t.name for n in walk_nodes(f.body) if isinstance(n, A.Assign)
            for t in n.targets if isinstance(t, A.Id)}
        for nd in walk_nodes(f.body):
            if not isinstance(nd, (A.Id, A.FuncHandle)) or nd.name in local \
                    or nd.name in quals:
                continue
            name = nd.name
            if (main / f"{name}.m").is_file() or not (home / f"{name}.m").is_file():
                continue           # the current directory comes first; or not in home
            if not any((d / f"{name}.m").is_file() for d in others if d != home):
                continue
            tag = re.sub(r"\W", "_", home.name)
            q = f"{name}_o2f_{tag}"[:45]
            quals[q] = home / f"{name}.m"
            nd.name = q


def load_function_files(prog: A.Program, search_dirs: list[Path]) -> list[Path]:
    """Add functions defined in NAME.m files of ``search_dirs`` that the
    program refers to (transitively).  Returns the files loaded."""
    loaded: list[Path] = []
    seen: set[str] = set()
    scripts: dict[str, list] = {}
    search_dirs = list(search_dirs)
    while True:
        # addpath('../lib') names more directories, relative to the script's
        if search_dirs:
            for d in _addpath_dirs(prog, search_dirs[0]):
                if d not in search_dirs and d.resolve() not in {x.resolve() for x in search_dirs}:
                    search_dirs.append(d)
        _feval_name_rewrite(prog, search_dirs)
        _qualify_path_calls(prog, search_dirs)
        quals = getattr(prog, "o2f_qualified", {})
        wanted = [n for n in sorted(_called_names(prog))
                  if n not in prog.functions and n not in seen]
        added = False
        for name in wanted:
            seen.add(name)
            cands = [quals[name]] if name in quals else [d / f"{name}.m" for d in search_dirs]
            for p in cands:
                d = p.parent
                if p.is_file():
                    text = p.read_text(encoding="utf-8", errors="replace")
                    try:
                        sub = parse(text)
                    except OctaveSyntaxError:
                        # Octave parses a function file when it is first called: one
                        # never called may hold any text
                        broken = getattr(prog, "unparsable_files", {})
                        broken[name] = str(p.resolve())
                        prog.unparsable_files = broken
                        break
                    for f_ in sub.functions.values():
                        f_.src_lines = text.splitlines()
                        f_.o2f_dir = d.resolve()
                    if not sub.functions and name in _string_function_names(prog) \
                            and name not in (_called_names(prog) - _string_function_names(prog)):
                        break           # named by a string only: a script is not meant
                    if not sub.functions:
                        # a script (perhaps empty): its statements run where it is
                        # called, in the caller's workspace
                        scripts[name] = (sub.body, str(p.resolve()))
                        if _apply_scripts(prog, scripts):
                            loaded.append(p)
                            added = True
                            break
                        continue
                    if not sub.functions or sub.body:
                        continue        # a script with functions: not supported
                    first = next(iter(sub.functions.values()))
                    # another directory on the path with a file of this name: which one
                    # Octave calls depends on the path at the time of the call
                    if name not in quals and any((d2 / f"{name}.m").is_file() for d2 in search_dirs
                                                 if d2.resolve() != d.resolve()):
                        ambiguous = getattr(prog, "ambiguous_names", set())
                        ambiguous.add(name)
                        prog.ambiguous_names = ambiguous
                    if first.name != name:
                        # Octave calls the first function by the file's name
                        first.name = name
                        sub.functions = {name: first, **{k: v for k, v in sub.functions.items()
                                                         if v is not first}}
                    # subfunctions are private to their file: rename those whose names
                    # another file or function also defines
                    for fname in list(sub.functions)[1:]:
                        if fname in prog.functions or any((d2 / f"{fname}.m").is_file()
                                                          for d2 in search_dirs):
                            new = f"{name}_{fname}"
                            if len(new) > 45:
                                # within Fortran's 63 characters, leaving room for suffixes
                                base_, k_ = new[:40], 1
                                while f"{base_}_{k_}" in prog.functions \
                                        or f"{base_}_{k_}" in sub.functions:
                                    k_ += 1
                                new = f"{base_}_{k_}"
                            for g in sub.functions.values():
                                for nd in walk_nodes(g.body):
                                    if isinstance(nd, (A.Id, A.FuncHandle)) and nd.name == fname:
                                        nd.name = new
                            sf = sub.functions.pop(fname)
                            sf.name = new
                            sub.functions[new] = sf
                    for fname, f in sub.functions.items():
                        prog.functions.setdefault(fname, f)
                    _apply_scripts(prog, scripts)
                    loaded.append(p)
                    added = True
                    break
        if not added:
            return loaded


def _formula_dispatch(prog: A.Program, search_dirs: list) -> None:
    """str2func of strings made at run time can call the program's own functions
    of one argument, when their names appear in string literals: add a function
    calling them by name and register it with the runtime."""
    nodes = [prog.body] + [f.body for f in prog.functions.values()]
    uses = any(isinstance(n, A.Index) and isinstance(n.base, A.Id)
               and n.base.name == "str2func" and n.args and not isinstance(n.args[0], A.Str)
               for n in walk_nodes(nodes))
    if not uses:
        return
    names = set()
    for n in walk_nodes(nodes):
        if isinstance(n, A.Str):
            names.update(re.findall(r"([A-Za-z]\w*)\s*\(", n.value))
    found = []
    for nm in sorted(names):
        f = prog.functions.get(nm)
        if f is None:
            for d in search_dirs:
                p = d / f"{nm}.m"
                if p.is_file():
                    sub = parse(p.read_text(encoding="utf-8", errors="replace"))
                    if sub.functions and not sub.body:
                        for fname, g in sub.functions.items():
                            prog.functions.setdefault(fname, g)
                        f = prog.functions.get(nm)
                    break
        if f is not None and len(f.params) in (1, 2) and len(f.outputs) >= 1:
            found.append((nm, len(f.params)))
    if not found:
        return
    reg_src = ""
    for arity in (1, 2):
        names_k = [nm for nm, a in found if a == arity]
        if not names_k:
            continue
        params = "x" if arity == 1 else "x, x2"
        fn = f"o2f_formula_dispatch{arity}"
        lines = [f"function y = {fn}(fname__, {params})", "  y = 0;"]
        for k, nm in enumerate(names_k):
            lines.append(f"  {'if' if k == 0 else 'elseif'} strcmp(fname__, '{nm}')")
            lines.append(f"    y = {nm}({params});")
        lines += ["  end", "end"]
        prog.functions.update(parse("\n".join(lines) + "\n").functions)
        reg_src += f"o2f_formula_register(@{fn}{', 2' if arity == 2 else ''});\n"
    prog.body = parse(reg_src).body + prog.body
    load_function_files(prog, search_dirs)


_EVENTS_SRC = """function [t, y, te, ye, ie] = o2f_events_{ev}(t, y)
  % Octave's ode_event_handler applied at the output points of ode45/ode23
  te = zeros(0, 1);
  ye = zeros(0, size(y, 2));
  ie = zeros(0, 1);
  [evtold, term, dirn] = {ev}(t(1), y(1, :)');
  evtold = evtold(:)';
  first = true;
  for k = 2:length(t)
    [evt, term, dirn] = {ev}(t(k), y(k, :)');
    evt = evt(:)';
    term = term(:)';
    dirn = dirn(:)';
    signum = (sign(evtold) ~= sign(evt));
    if (any(signum))
      idx = find(signum & (dirn == 0 | dirn == sign(evt)));
      if (~isempty(idx))
        stop = false;
        if (~first)
          stop = any(term(idx));
        end
        i1 = idx(1);
        tnew = t(k) - evt(i1) * (t(k) - t(k-1)) / (evt(i1) - evtold(i1));
        ynew = y(k, :) - (t(k) - tnew) * (y(k, :) - y(k-1, :)) / (t(k) - t(k-1));
        te = [te; tnew];
        ye = [ye; ynew];
        ie = [ie; i1];
        if (stop)
          t = [t(1:k-1); tnew];
          y = [y(1:k-1, :); ynew];
          return
        end
      end
    end
    first = false;
    evtold = evt;
  end
end
"""


_POLYFIT_SRC = """function [p, s, mu] = o2f_polyfit{n}(x, y, n)
  if ({n} > 2)
    mu = [mean(x), std(x)];
    x = (x - mu(1)) / mu(2);
  end
  l = numel (x);
  xc = x(:);
  yc = y(:);
  v = vander (xc, n+1);
  [q, r, k] = qr (v, 0);
  p = r \\ (q' * yc);
  p(k) = p;
  yf = v * p;
  s.yf = reshape (yf, rows (y), columns (y));
  s.X = v;
  s.R = r;
  C = inv (r.' * r);
  s.C = C(k, k);
  s.df = l - n - 1;
  s.normr = norm (yf - yc);
  p = p.';
end
"""


_EIGS_SRC = """function [V, D] = o2f_eigs2(A, k, sigma)
  [V0, D0] = eig (A);
  d = diag (D0);
  if (ischar (sigma))
    switch (lower (sigma))
      case 'lm'
        [~, idx] = sort (abs (d), 'descend');
      case 'sm'
        [~, idx] = sort (abs (d), 'ascend');
      case {'la', 'lr'}
        [~, idx] = sort (real (d), 'descend');
      case {'sa', 'sr'}
        [~, idx] = sort (real (d), 'ascend');
      case 'li'
        [~, idx] = sort (imag (d), 'descend');
      case 'si'
        [~, idx] = sort (imag (d), 'ascend');
      otherwise
        error ('eigs: unrecognized value for SIGMA: %s', sigma);
    end
  else
    [~, idx] = sort (abs (d - sigma));
  end
  k = min (k, numel (d));
  V = V0(:, idx(1:k));
  D = diag (d(idx(1:k)));
end
"""


_EIGS_C_SRC = _EIGS_SRC.replace("o2f_eigs2", "o2f_eigs2_c").replace(
    "[V0, D0] = eig (A);", "[V0, D0] = eig (complex (A));")


def _only_magnitudes(body, names) -> bool:
    """Every use of these variables is inside abs, norm, real or imag (so complex
    values serve as well as real ones), and there is at least one."""
    inside = set()
    for n in walk_nodes(body):
        if isinstance(n, A.Index) and isinstance(n.base, A.Id) \
                and n.base.name in ("abs", "norm", "real", "imag") and n.args:
            for m in walk_nodes(n.args[0]):
                inside.add(id(m))
    uses = [n for n in walk_nodes(body) if isinstance(n, A.Id) and n.name in names]
    targets = {id(t) for n in walk_nodes(body) if isinstance(n, A.Assign) for t in n.targets}
    uses = [n for n in uses if id(n) not in targets]
    return bool(uses) and all(id(n) in inside for n in uses)


_WATHEN_SRC = """function A = o2f_wathen (nx, ny, k)
  e1 = [ 6  -6   2  -8
        -6  32  -6  20
         2  -6   6  -6
        -8  20  -6  32 ];
  e2 = [ 3  -8   2  -6
        -8  16  -8  20
         2  -8   3  -8
        -6  20  -8  16 ];
  e = [ e1  e2
        e2' e1] / 45;
  n = 3*nx*ny + 2*nx + 2*ny + 1;
  A = zeros (n, n);
  rho = 100 * rand (nx, ny);
  nn = zeros (8, 1);
  for j = 1:ny
    for i = 1:nx
      nn(1) = 3*j*nx + 2*i + 2*j + 1;
      nn(2) = nn(1) - 1;
      nn(3) = nn(2) - 1;
      nn(4) = (3*j - 1) * nx + 2*j + i - 1;
      nn(5) = 3 * (j-1) * nx + 2*i + 2*j - 3;
      nn(6) = nn(5) + 1;
      nn(7) = nn(6) + 1;
      nn(8) = nn(4) + 1;
      em = e * rho(i,j);
      for krow = 1:8
        for kcol = 1:8
          A(nn(krow),nn(kcol)) = A(nn(krow),nn(kcol)) + em(krow,kcol);
        end
      end
    end
  end
  if (k)
    A = diag (diag (A)) \\ A;
  end
end
"""


def _gallery_rewrite(prog: A.Program) -> None:
    """gallery('wathen', nx, ny[, k]): the code of Octave's gallery.m (a full matrix
    in place of a sparse one)."""
    made = False

    def visit(node):
        nonlocal made
        for n in walk_nodes(node):
            if isinstance(n, A.Index) and isinstance(n.base, A.Id) and n.base.name == "gallery" \
                    and len(n.args) in (3, 4) and isinstance(n.args[0], A.Str) \
                    and n.args[0].value.lower() == "wathen":
                args = list(n.args[1:])
                if len(args) < 3:
                    args.append(A.Num("0", n.line))
                n.base = A.Id("o2f_wathen", n.line)
                n.args = args
                if not made and "o2f_wathen" not in prog.functions:
                    prog.functions.update(parse(_WATHEN_SRC).functions)
                    made = True
    visit(prog.body)
    for f in list(prog.functions.values()):
        visit(f.body)


def _eigs_rewrite(prog: A.Program) -> None:
    """[V, D] = eigs(A [, k [, sigma]]): as Octave's eigs.m does for small problems,
    eig followed by the selection of k eigenpairs by sigma (ARPACK, which Octave
    uses for larger ones, is not available)."""
    made = set()

    def visit(node):
        for n in walk_nodes(node):
            if isinstance(n, A.Assign) and len(n.targets) == 2 \
                    and isinstance(n.expr, A.Index) and isinstance(n.expr.base, A.Id) \
                    and n.expr.base.name == "eigs" and 1 <= len(n.expr.args) <= 3:
                args = list(n.expr.args)
                if len(args) < 2:
                    args.append(A.Num("6", n.line))
                if len(args) < 3:
                    args.append(A.Str("lm", n.line))
                names = {t.name for t in n.targets if isinstance(t, A.Id)}
                # a nonsymmetric matrix may have complex eigenvalues: complex results
                # where they are used only through their magnitudes or parts
                fn, src = ("o2f_eigs2_c", _EIGS_C_SRC) if _only_magnitudes(node, names) \
                    else ("o2f_eigs2", _EIGS_SRC)
                n.expr = A.Index(A.Id(fn, n.line), args, n.line)
                if fn not in made and fn not in prog.functions:
                    prog.functions.update(parse(src).functions)
                    made.add(fn)
    visit(prog.body)
    for f in list(prog.functions.values()):
        visit(f.body)


def _cwd_rmpath_rewrite(prog: A.Program, main: Path) -> None:
    """rmpath of the program's own directory (rmpath('../here')): Octave then no
    longer finds the functions of that directory ("undefined") until an addpath
    of it.  The runtime keeps the state of the path."""
    main = main.resolve()

    def own(args):
        for a in args:
            if isinstance(a, A.Str) and not a.value.startswith("-"):
                d = (main / a.value).resolve() if not os.path.isabs(a.value) else Path(a.value)
                if d == main:
                    return True
        return False
    bodies = [prog.body] + [f.body for f in prog.functions.values()]
    found = False
    for node in walk_nodes(bodies):
        if isinstance(node, A.Index) and isinstance(node.base, A.Id) \
                and node.base.name == "rmpath" and own(node.args):
            found = True
    if not found:
        return

    def visit(stmts):
        out = []
        for st in stmts:
            for v in vars(st).values():
                if isinstance(v, list) and v and all(isinstance(x, A.Node) for x in v):
                    v[:] = visit(v)
                elif isinstance(v, list):
                    for x in v:
                        if isinstance(x, tuple) and len(x) == 2 and isinstance(x[1], list):
                            x[1][:] = visit(x[1])
            out.append(st)
            if isinstance(st, A.ExprStmt) and isinstance(st.expr, A.Index) \
                    and isinstance(st.expr.base, A.Id) and st.expr.base.name in ("addpath", "rmpath") \
                    and own(st.expr.args):
                on = "1" if st.expr.base.name == "addpath" else "0"
                out.append(A.ExprStmt(A.Index(A.Id("o2f_cwd_path", st.line), [A.Num(on, st.line)],
                                              st.line), printed=False, line=st.line))
        return out
    prog.body[:] = visit(prog.body)
    k = 0
    for name, f in prog.functions.items():
        f.body[:] = visit(f.body)
        d = getattr(f, "o2f_dir", None)
        if d is None or d != main or name == getattr(prog, "entry_function", None):
            continue
        src = getattr(f, "src_lines", None)
        if not (main / f"{name}.m").is_file():
            continue          # a subfunction (private to its file)
        k += 1
        f.body.insert(0, A.ExprStmt(A.Index(A.Id("o2f_cwd_enter", 0), [A.Num(str(k), 0), A.Str(name)], 0),
                                    printed=False, line=0))


def _inline_rewrite(prog: A.Program) -> None:
    """inline('expr', 'x', 'y') (the old string form of an anonymous function, with
    its argument names given): @(x, y) expr."""
    def conv(node):
        if isinstance(node, A.Index) and isinstance(node.base, A.Id) and node.base.name == "inline" \
                and len(node.args) >= 2 and all(isinstance(a, A.Str) for a in node.args):
            names = [a.value.strip() for a in node.args[1:]]
            if all(re.fullmatch(r"[A-Za-z]\w*", n) for n in names):
                body = node.args[0].value
                if "p" in names:
                    # Octave 6.2's inline cannot evaluate a function of an argument named
                    # p ("'p' undefined"): a call stops there, as in Octave
                    body = "error(\"'p' undefined\")"
                try:
                    sub = parse(f"o2f_inline_tmp = @({', '.join(names)}) {body};")
                except OctaveSyntaxError:
                    return node
                anon = sub.body[0].expr
                return anon
        for k, v in vars(node).items():
            if isinstance(v, A.Node):
                setattr(node, k, conv(v))
            elif isinstance(v, list):
                v[:] = [conv(x) if isinstance(x, A.Node) else
                        tuple(conv(y) if isinstance(y, A.Node) else
                              [conv(z) if isinstance(z, A.Node) else z for z in y] if isinstance(y, list) else y
                              for y in x) if isinstance(x, tuple) else x
                        for x in v]
        return node
    for st in prog.body:
        conv(st)
    for f in prog.functions.values():
        for st in f.body:
            conv(st)


def _polyfit_rewrite(prog: A.Program) -> None:
    """[p, S] = polyfit(x, y, n) and [p, S, mu] = polyfit(...): a function following
    Octave's polyfit.m (pivoted QR; S with yf, X, R, C, df and normr)."""
    made = set()

    def visit(node):
        for n in walk_nodes(node):
            if isinstance(n, A.Assign) and len(n.targets) in (2, 3) \
                    and isinstance(n.expr, A.Index) and isinstance(n.expr.base, A.Id) \
                    and n.expr.base.name == "polyfit" and len(n.expr.args) == 3:
                k = len(n.targets)
                fn = f"o2f_polyfit{k}"
                n.expr.base = A.Id(fn, n.line)
                if fn not in made:
                    src = _POLYFIT_SRC.replace("{n}", str(k))
                    if k == 2:
                        src = src.replace("[p, s, mu] =", "[p, s] =")
                    prog.functions.update(parse(src).functions)
                    made.add(fn)
    visit(prog.body)
    for f in list(prog.functions.values()):
        visit(f.body)


def _ode_events_rewrite(prog: A.Program) -> None:
    """opts = odeset('Events', @ev); [t, y, te, ye, ie] = ode45(f, tspan, y0, opts):
    the solution, then Octave's event handling at its output points (a generated
    function)."""
    made = set()

    def visit(body):
        events = {}
        out = []
        for st in body:
            if isinstance(st, A.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], A.Id) \
                    and isinstance(st.expr, A.Index) and isinstance(st.expr.base, A.Id) \
                    and st.expr.base.name == "odeset" and len(st.expr.args) == 2 \
                    and isinstance(st.expr.args[0], A.Str) and st.expr.args[0].value.lower() == "events" \
                    and isinstance(st.expr.args[1], A.FuncHandle):
                events[st.targets[0].name] = st.expr.args[1].name
                out.append(st)
                continue
            if isinstance(st, A.Assign) and len(st.targets) == 5 and isinstance(st.expr, A.Index) \
                    and isinstance(st.expr.base, A.Id) and st.expr.base.name in ("ode45", "ode23") \
                    and len(st.expr.args) == 4 and isinstance(st.expr.args[3], A.Id) \
                    and st.expr.args[3].name in events and all(isinstance(t, A.Id) for t in st.targets):
                ev = events[st.expr.args[3].name]
                tv, yv = st.targets[0], st.targets[1]
                solve = A.Assign([A.Id(tv.name, st.line), A.Id(yv.name, st.line)],
                                 A.Index(st.expr.base, st.expr.args[:3], st.line), True, line=st.line)
                solve.printed = False
                fn = f"o2f_events_{ev}"
                post = A.Assign([A.Id(t.name, st.line) for t in st.targets],
                                A.Index(A.Id(fn, st.line), [A.Id(tv.name, st.line), A.Id(yv.name, st.line)],
                                        st.line), False, line=st.line)
                out.extend([solve, post])
                if fn not in made and fn not in prog.functions:
                    prog.functions.update(parse(_EVENTS_SRC.replace("{ev}", ev)).functions)
                    made.add(fn)
                continue
            out.append(st)
        return out

    prog.body[:] = visit(prog.body)
    for f in list(prog.functions.values()):
        f.body[:] = visit(f.body)


def _check_placeholders(code: str) -> None:
    """A '?' left in the code (outside strings and comments) marks an expression whose
    type was never found: fail here, cleanly, rather than in the compiler."""
    for line in code.splitlines():
        out, q = [], None
        for ch in line:
            if q:
                if ch == q:
                    q = None
                continue
            if ch in "'\"":
                q = ch
                continue
            if ch == "!":
                break
            out.append(ch)
        if "?" in "".join(out):
            raise TranslateError("internal: an expression whose type could not be determined: "
                                 + line.strip()[:100])


def translate_source(src: str, name: str = "main", search_dirs=None) -> tuple[str, list[str]]:
    """Translate Octave source text; returns (fortran_source, warnings)."""
    prog = parse(src)
    lines = src.splitlines()
    for f in prog.functions.values():
        f.src_lines = lines
    prog.entry_function = None
    if not prog.body and prog.functions:
        # a function file run as a program (octave NAME.m): call its first function
        first = next(iter(prog.functions.values()))
        # Octave runs it without arguments (its parameters are then not set)
        prog.body = [A.ExprStmt(A.Id(first.name), printed=False)]
        prog.entry_function = first.name
    literal_rewrites(prog)
    if search_dirs:
        load_function_files(prog, [Path(d) for d in search_dirs])
    _ode_events_rewrite(prog)
    _polyfit_rewrite(prog)
    _inline_rewrite(prog)
    _eigs_rewrite(prog)
    _gallery_rewrite(prog)
    if search_dirs:
        load_function_files(prog, [Path(d) for d in search_dirs])
    if propagate_string_params(prog):
        literal_rewrites(prog)
        if search_dirs:
            load_function_files(prog, [Path(d) for d in search_dirs])
    if clone_string_params(prog):
        literal_rewrites(prog)
        if search_dirs:
            load_function_files(prog, [Path(d) for d in search_dirs])
    if search_dirs:
        _cwd_rmpath_rewrite(prog, Path(search_dirs[0]))
        _formula_dispatch(prog, [Path(d) for d in search_dirs])
    if not prog.body:
        raise TranslateError("no script statements: the functions are specialized from their "
                             "call sites, so translate a script that calls them")
    split_program(prog)
    if name in prog.functions:
        name = name + "_main"    # the program unit may not share a procedure's name
    tr = Translator(prog, name=name)
    code = tr.translate()
    _check_placeholders(code)
    header = ("! Fortran translation of " + name + ".m generated by o2f (octave-to-fortran)\n")
    return header + wrap_source(code), tr.warnings


def translate_file(path, search_dirs=None) -> tuple[str, list[str]]:
    path = Path(path)
    src = path.read_text(encoding="utf-8", errors="replace")
    dirs = [path.resolve().parent] + [Path(d) for d in (search_dirs or [])]
    name = re.sub(r"\W", "_", path.stem)
    return translate_source(src, name=name, search_dirs=dirs)
