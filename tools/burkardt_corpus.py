#!/usr/bin/env python3
"""Translate John Burkardt's Octave codes and compare them with Octave.

    python tools/burkardt_corpus.py                  # the default set of libraries
    python tools/burkardt_corpus.py bisection rk4    # chosen libraries
    python tools/burkardt_corpus.py --all            # every library (about 1400; hours)
    python tools/burkardt_corpus.py --dir DIR --no-fetch --jobs 8

For each library NAME, the files of
https://people.sc.fsu.edu/~jburkardt/octave_src/NAME/ and of NAME_test/ are
downloaded into DIR/NAME (default build/burkardt).  NAME_test.m is translated
(in a subprocess, with a time limit), compiled, run, and its output compared
with Octave's.  Octave's output is cached in DIR/NAME/octave.out; when the
outputs differ, Octave is run a second time (octave2.out) to tell whether the
test prints random numbers or timings.  Timestamps, version strings, Octave's
warnings and the text after an error message are ignored.

Each library gets one line:

  MATCH        the same output
  ERROR-MATCH  the same output up to an error that stops both programs
  RANDOM       Octave's two runs differ (random numbers, timings)
  DIFF         the first differing line
  OCTAVE-TIMEOUT, COMPILE, TRANSLATE, NO-TEST
"""

from __future__ import annotations

import argparse
import collections
import difflib
import re
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from xo2f import compile_runtime, find_octave, octave_command  # noqa: E402

BASE = "https://people.sc.fsu.edu/~jburkardt/octave_src/"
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
IGNORE = re.compile(r"^\d\d-\w\w\w-\d\d\d\d \d\d:\d\d:\d\d$|version|Elapsed time|CPU time|cputime"
                    r"|elapsed|^warning: |^Can't locate Texinfo|^BEGIN failed--compilation aborted"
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
    with urllib.request.urlopen(BASE + "octave_src.html", timeout=60) as r:
        html = r.read().decode("latin-1")
    return sorted(set(re.findall(r'href = "([^"/]+)_test/', html)))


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


def run_tree(cmd, cwd, timeout):
    """Run cmd; on timeout kill its whole process tree (Octave's launcher has children)."""
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, text=True, errors="replace")
    try:
        return p.communicate(timeout=timeout)[0]
    except subprocess.TimeoutExpired:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        else:
            p.kill()
        p.communicate()
        return None


def clean(text: str):
    lines = [ln.rstrip() for ln in text.replace("\r\n", "\n").splitlines() if not IGNORE.search(ln)]
    for i, ln in enumerate(lines):
        if ln.startswith("error:") or ln.startswith("ERROR STOP") or "Fortran runtime error" in ln:
            return lines[:i], True
    return lines, False


def run_one(d: Path, name: str, octave: str, obj: Path) -> str:
    src = d / f"{name}_test.m"
    if not src.exists():
        return "NO-TEST"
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
    r = subprocess.run(["gfortran", "-O0", f"-I{obj.parent}", f"-J{d}", str(f90), str(obj), "-o",
                        str(exe)], capture_output=True, text=True, cwd=d)
    if r.returncode:
        first = next((ln for ln in r.stderr.splitlines() if "Error" in ln), "")
        return f"COMPILE {first[:150]}"
    fo = run_tree([str(exe)], d, 120) or "<timeout>"
    (d / "fortran.out").write_text(fo)
    cache = d / "octave.out"
    if cache.exists():
        oo = cache.read_text(errors="replace")
    else:
        oo = run_tree(octave_command(octave, src.name), d, 180) or "<octave timeout>"
        cache.write_text(oo)
    if "<octave timeout>" in oo:
        return "OCTAVE-TIMEOUT"
    a, ea = clean(oo)
    b, eb = clean(fo)
    if a == b and ea == eb:
        return "ERROR-MATCH" if ea else "MATCH"
    cache2 = d / "octave2.out"
    if cache2.exists():
        o2 = cache2.read_text(errors="replace")
    else:
        o2 = run_tree(octave_command(octave, src.name), d, 180) or "<octave timeout>"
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
    ap.add_argument("--fc", default="gfortran")
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    octave = find_octave(a.octave)
    if octave is None:
        sys.exit("Octave not found: use --octave")
    names = a.names or (library_names() if a.all else DEFAULT)
    obj = compile_runtime(a.fc, ["-O0"])
    counts = collections.Counter()

    def one(name):
        d = Path(a.dir) / name
        if not a.no_fetch:
            fetch(name, d)
        return name, run_one(d, name, octave, obj)

    with ThreadPoolExecutor(a.jobs) as ex:
        for name, res in ex.map(one, names):
            counts[res.split()[0]] += 1
            print(f"{name}: {res}", flush=True)
    print(dict(counts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
