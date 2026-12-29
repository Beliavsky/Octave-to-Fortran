#!/usr/bin/env python3
"""Translate John Burkardt's Octave codes and compare them with Octave.

    python tools/burkardt_corpus.py                  # the default set of libraries
    python tools/burkardt_corpus.py bisection rk4    # chosen libraries
    python tools/burkardt_corpus.py --all            # every library (about 1400; hours)
    python tools/burkardt_corpus.py --dir DIR --no-fetch --jobs 8

For each library NAME, the files of
https://people.sc.fsu.edu/~jburkardt/m_src/NAME/ and of NAME_test/ are
downloaded into DIR/NAME (default build/burkardt).  NAME_test.m is translated
(in a subprocess, with a time limit), compiled, run, and its output compared
with Octave's.  Octave's output is cached in DIR/NAME/octave.out; when the
outputs differ, Octave is run a second time (octave2.out) to tell whether the
test prints random numbers or timings.  Timestamps, version strings, Octave's
warnings and the text after an error message are ignored.

Octave runs with tools/octave_noplot first on its path (no-op stand-ins for the
plotting functions, which the translator also treats as no-ops), so nothing is
drawn; --plots runs Octave unchanged.  --results FILE saves each library's status
(JSON); --compare-with FILE prints only the libraries whose status changed since
that earlier run (a regression check).

Each library gets one line:

  MATCH        the same output
  ERROR-MATCH  the same output up to an error that stops both programs
  RANDOM       Octave's two runs differ (random numbers, timings)
  OCTAVE-UNDEF Octave stops at a function it lacks; the translation agrees up to there
  MATCH-ALT, ERROR-MATCH-ALT, RANDOM-ALT, DIFF-ALT  the same, with --octave-alt
  DIFF         the first differing line
  OCTAVE-TIMEOUT, COMPILE, TRANSLATE, NO-TEST
  FETCH-FAILED nothing could be downloaded (run again)
"""

from __future__ import annotations

import argparse
import collections
import difflib
import re
import os
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from xo2f import compile_runtime, find_octave, octave_command  # noqa: E402

SITE = "https://people.sc.fsu.edu/~jburkardt/"
COLLECTION = "m_src"       # octave_src was taken off the site in 2026; m_src has the same layout
BASE = SITE + COLLECTION + "/"
DEFAULT = """
asa005 asa032 asa091 asa103 asa109 asa241 atbash bellman_ford bisection change_dynamic
chebyshev_series collatz collatz_recursive continued_fraction cycle_brent cycle_floyd dijkstra
doomsday e_spigot euclid fibonacci_spiral fresnel golden_section knapsack_dynamic legendre_rule
levenshtein_distance luhn_code magic_matrix matrix_chain_dynamic middle_square partition_greedy
pi_spigot prime_factors rk4 rot13 simplex_coordinates sine_integral toeplitz_cholesky toms178
toms443 van_der_corput zero_brent weekday backward_euler midpoint nonlin_newton opt_golden
diff_center norm_l2 rnglib arneodo_ode chen_ode axon_ode artery_pde double_well_ode
quasiperiodic_ode test_nls ode_euler ode_rk4
""".split()
IGNORE = re.compile(r"^\d\d-\w\w\w-\d\d\d\d \d\d:\d\d:\d\d$|version|Elapsed time|CPU time|cputime|wall ?clock"
                    r"|elapsed|^warning: |^GL2PS |^Can't locate Texinfo|^BEGIN failed--compilation aborted"
                    r"|^\s+\S+ at line \d+ column \d+$", re.I)
TRANSLATE_ONE = r'''
import sys
sys.setrecursionlimit(5000)
sys.path.insert(0, sys.argv[3])
from o2f import translate_file
try:
    code, _ = translate_file(sys.argv[1])
except Exception as e:
    print("RESULT " + (type(e).__name__ + ": " + str(e)).replace("\n", " ")[:300]); sys.exit(0)
open(sys.argv[2], "w").write(code)
print("RESULT ok")
'''


def library_names() -> list[str]:
    with urllib.request.urlopen(f"{BASE}{COLLECTION}.html", timeout=60) as r:
        html = r.read().decode("latin-1")
    return sorted(set(re.findall(r'href\s*=\s*"([^"/]+)_test/', html)))


def fetch(name: str, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for sub in (name, name + "_test"):
        try:
            # the directory listing names every file (the NAME.html page may not)
            with urllib.request.urlopen(f"{BASE}{sub}/", timeout=60) as r:
                html = r.read().decode("latin-1")
        except OSError as exc:
            print(f"  cannot list {sub}/: {exc}")
            continue
        for f in sorted(set(re.findall(r'href\s*=\s*"([^"/]+\.(?:m|txt|dat|csv))"', html))):
            if (out / f).exists():
                continue
            try:
                with urllib.request.urlopen(f"{BASE}{sub}/{f}", timeout=60) as r:
                    (out / f).write_bytes(r.read())
            except OSError:
                pass        # some listed files are missing on the server


NOPLOT = ROOT / "tools" / "octave_noplot"
OCTAVE_ENV = None          # environment of the Octave runs (set in main)
OCTAVE_ALT = None          # a newer Octave for programs the first one cannot run


MAX_OUTPUT = 20_000_000     # characters of a run's output kept (a runaway program is cut)


def run_tree(cmd, cwd, timeout, env=None):
    """Run cmd; on timeout kill its whole process tree (Octave's launcher has children).
    The output goes to a temporary file, of which at most MAX_OUTPUT characters are
    read back (a program printing without end does not fill the memory)."""
    import tempfile
    with tempfile.TemporaryFile() as out:
        p = subprocess.Popen(cmd, cwd=cwd, stdout=out, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, env=env)
        try:
            p.wait(timeout=timeout)
            timed_out = False
        except subprocess.TimeoutExpired:
            timed_out = True
            if sys.platform == "win32":
                try:
                    subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                                   capture_output=True, timeout=60)
                except subprocess.TimeoutExpired:
                    pass            # taskkill itself can hang on a process
            p.kill()
            try:
                p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pass
        if timed_out:
            return None
        size = out.seek(0, 2)
        out.seek(0)
        if size <= MAX_OUTPUT:
            data = out.read()
        else:
            data = read_without_warnings(out)
    return data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")


def read_without_warnings(f) -> bytes:
    """An output too long to keep whole: Octave's warnings and their call stacks (left
    out of the comparison anyway, and sometimes millions of lines) dropped as it is
    read, then at most MAX_OUTPUT characters of the rest."""
    kept, n, in_stack = [], 0, False
    for ln in f:
        s = ln.rstrip(b"\r\n")
        if s.startswith(b"warning: "):
            in_stack = s.startswith(b"warning: called from")
            continue
        if in_stack and (s == b"" or re.match(rb"^\s+\S+( at line \d+ column \d+)?$", s)):
            if s == b"":
                in_stack = False
            continue
        in_stack = False
        kept.append(ln)
        n += len(ln)
        if n >= MAX_OUTPUT:
            break
    return b"".join(kept)[:MAX_OUTPUT]


def clean(text: str):
    """Lines to compare (dates, versions, timings and warnings left out) and whether
    the program stopped with an error (the text after the error is left out)."""
    lines = []
    in_stack = False
    text = text.replace("\r\n", "\n")
    # a warning written (to stderr) in the middle of an output line: the line's
    # pieces are joined again
    while True:
        t2 = re.sub(r"(?<=[^\n])warning: [^\n]*\n(?:warning: called from\n"
                    r"(?:[ \t]+\S+ at line \d+ column \d+\n)*\n?)?", "", text)
        # makeinfo's complaints (print_usage) written in the middle of a line
        t2 = re.sub(r"(?<=[^\n])(?:Can't locate Texinfo|BEGIN failed--compilation aborted)[^\n]*\n",
                    "", t2)
        if t2 == text:
            break
        text = t2
    # an error (Octave's, or the Fortran run time's) ends a partial line
    text = re.sub(r"(?<=[^\n])(?=error: |At line \d+ of file |Fortran runtime error)", "\n", text)
    # Qhull's diagnostics (delaunay of cocircular points, for a plot): from "QHnnnn"
    # through its list of options
    text = re.sub(r"(?m)^QH\d{4} [^\n]*\n(?:.*\n)*?Options selected for Qhull[^\n]*\n"
                  r"(?:  [^\n]*(?:run-id|Qcoplanar|_max-width|Visible-distance|_wide-facet|"
                  r"_maxoutside|Pgood|Qbbound|Error-roundoff|U-max)[^\n]*\n)*", "", text)
    for ln in text.splitlines():
        ln = ln.rstrip()
        if ln.startswith("warning: called from"):
            in_stack = True
            continue
        if in_stack and re.match(r"^\s+\S+( at line \d+ column \d+)?$", ln):
            continue
        if in_stack and ln == "":
            in_stack = False        # a warning's call stack ends with a blank line
            continue
        in_stack = False
        if not IGNORE.search(ln):
            lines.append(ln)
    while lines and not lines[0]:
        del lines[0]            # leading blank lines (Octave 11 prints one more)
    for i, ln in enumerate(lines):
        if ln.startswith("error:") or ln.startswith("ERROR STOP") or "Fortran runtime error" in ln \
                or re.match(r"At line \d+ of file ", ln):
            return lines[:i], True
    return lines, False


def run_one(d: Path, name: str, octave: str, obj: Path, fc: str = "gfortran",
            octave_timeout: int = 240, run_timeout: int = 120) -> str:
    src = d / f"{name}_test.m"
    if not src.exists():
        # nothing downloaded at all: the site did not answer (try again later)
        return "NO-TEST" if any(d.glob("*.m")) else "FETCH-FAILED"
    f90 = d / f"{name}_test.f90"
    try:
        r = subprocess.run([sys.executable, "-c", TRANSLATE_ONE, str(src), str(f90), str(ROOT)],
                           capture_output=True, text=True, timeout=180)
        line = next((ln for ln in r.stdout.splitlines() if ln.startswith("RESULT")), "RESULT crash")
    except subprocess.TimeoutExpired:
        line = "RESULT timeout"
    if line != "RESULT ok":
        return "TRANSLATE " + line[7:157]
    exe = d / f"{name}_test.exe"
    r = subprocess.run([fc, "-O0", "-fcheck=bounds", f"-I{obj.parent}", f"-J{d}", str(f90), str(obj), "-o",
                        str(exe)], capture_output=True, text=True, cwd=d)
    if r.returncode:
        first = next((ln for ln in r.stderr.splitlines() if "Error" in ln), "")
        return f"COMPILE {first[:150]}"
    # unbuffered output: a run-time error message stays in its place among the lines
    fenv = dict(os.environ, GFORTRAN_UNBUFFERED_PRECONNECTED="y")
    fo = run_tree([str(exe)], d, run_timeout, fenv) or "<timeout>"
    (d / "fortran.out").write_text(fo)
    cache = d / "octave.out"
    if cache.exists():
        oo = cache.read_text(errors="replace")
    else:
        oo = run_tree(octave_command(octave, src.name), d, octave_timeout,
                      OCTAVE_ENV) or "<octave timeout>"
        cache.write_text(oo)
    if "<octave timeout>" in oo:
        return "OCTAVE-TIMEOUT"
    a, ea = clean(oo)
    b, eb = clean(fo)
    if a == b and ea == eb:
        return "ERROR-MATCH" if ea else "MATCH"
    m = re.search(r"error: '(\w+)' undefined", oo.replace("\r", ""))
    if ea and m and (a == b[:len(a)] and (len(b) > len(a) or not eb) or a and a[:-1] == b[:len(a) - 1]
                 and len(b) >= len(a) and b[len(a) - 1].startswith(a[-1])):
        # Octave lacks a function (rng, ...) that the translation provides: compare
        # with a newer Octave when one is given
        if OCTAVE_ALT:
            alt = d / "octave_alt.out"
            if alt.exists():
                ao = alt.read_text(errors="replace")
            else:
                ao = run_tree(octave_command(OCTAVE_ALT, src.name), d, octave_timeout,
                              OCTAVE_ENV) or "<octave timeout>"
                alt.write_text(ao)
            if "<octave timeout>" not in ao:
                a2, ea2 = clean(ao)
                if a2 == b and ea2 == eb:
                    return "ERROR-MATCH-ALT" if ea2 else "MATCH-ALT"
                m2 = re.search(r"error: '(\w+)' undefined", ao.replace("\r", ""))
                if ea2 and not eb and m2 and (a2 == b[:len(a2)] or a2 and a2[:-1] == b[:len(a2) - 1]
                                              and len(b) >= len(a2)
                                              and b[len(a2) - 1].startswith(a2[-1])):
                    return f"OCTAVE-UNDEF {m2.group(1)}"     # the newer Octave lacks one too
                alt2 = d / "octave_alt2.out"
                if alt2.exists():
                    ao2 = alt2.read_text(errors="replace")
                else:
                    ao2 = run_tree(octave_command(OCTAVE_ALT, src.name), d, octave_timeout,
                                   OCTAVE_ENV) or "<octave timeout>"
                    alt2.write_text(ao2)
                if clean(ao2)[0] != a2:
                    return "RANDOM-ALT"
                first = next((x for x in difflib.unified_diff(a2, b, lineterm="", n=0)
                              if x[:1] in "+-" and not x.startswith(("+++", "---"))), "")
                return f"DIFF-ALT first: {first[:150]}"
        return f"OCTAVE-UNDEF {m.group(1)}"
    cache2 = d / "octave2.out"
    if cache2.exists():
        o2 = cache2.read_text(errors="replace")
    else:
        o2 = run_tree(octave_command(octave, src.name), d, octave_timeout,
                      OCTAVE_ENV) or "<octave timeout>"
        cache2.write_text(o2)
    if clean(o2)[0] != a:
        return "RANDOM"
    first = next((x for x in difflib.unified_diff(a, b, lineterm="", n=0)
                  if x[:1] in "+-" and not x.startswith(("+++", "---"))), "")
    return f"DIFF first: {first[:150]}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*")
    ap.add_argument("--all", action="store_true", help="every library of the collection")
    ap.add_argument("--dir", default=str(ROOT / "build" / "burkardt"))
    ap.add_argument("--no-fetch", action="store_true")
    ap.add_argument("--octave")
    ap.add_argument("--octave-alt", help="a newer Octave, run when the first one lacks a "
                    "function the program calls (rng, ...): MATCH-ALT, DIFF-ALT")
    ap.add_argument("--fc", default="gfortran")
    ap.add_argument("--collection", default="m_src",
                    help="the site's directory of codes (m_src; octave_src while it existed)")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--plots", action="store_true",
                    help="run Octave with its real plotting functions (windows may open)")
    ap.add_argument("--octave-timeout", type=int, default=240, help="seconds per Octave run")
    ap.add_argument("--run-timeout", type=int, default=120, help="seconds per Fortran run")
    ap.add_argument("--results", help="save each library's status in this JSON file")
    ap.add_argument("--compare-with", help="print only changes from this earlier results file")
    a = ap.parse_args()
    global OCTAVE_ENV, OCTAVE_ALT, COLLECTION, BASE
    COLLECTION, BASE = a.collection, SITE + a.collection + "/"
    OCTAVE_ALT = a.octave_alt
    if not a.plots:
        import os
        OCTAVE_ENV = dict(os.environ, OCTAVE_PATH=str(NOPLOT))
    octave = find_octave(a.octave)
    if octave is None:
        sys.exit("Octave not found: use --octave")
    names = a.names or (library_names() if a.all else DEFAULT)
    obj = compile_runtime(a.fc, ["-O2"])
    counts = collections.Counter()

    def one(name):
        d = Path(a.dir).resolve() / name
        if not a.no_fetch:
            fetch(name, d)
        return name, run_one(d, name, octave, obj, a.fc, a.octave_timeout, a.run_timeout)

    import json
    before = json.loads(Path(a.compare_with).read_text()) if a.compare_with else None
    results = {}
    with ThreadPoolExecutor(a.jobs) as ex:
        for name, res in ex.map(one, names):
            status = res.split()[0]
            counts[status] += 1
            results[name] = status
            if before is None:
                print(f"{name}: {res}", flush=True)
            elif before.get(name) != status:
                print(f"{name}: {before.get(name, 'NEW')} -> {res}", flush=True)
    print(dict(counts))
    if a.results:
        Path(a.results).write_text(json.dumps(results, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
