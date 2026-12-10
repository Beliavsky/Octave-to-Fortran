#!/usr/bin/env python3
"""Translate John Burkardt's Octave codes and compare them with Octave.

    python tools/burkardt_corpus.py                 # the default set of libraries
    python tools/burkardt_corpus.py bisection rk4   # chosen libraries
    python tools/burkardt_corpus.py --dir DIR --no-fetch

For each library NAME, the files of
https://people.sc.fsu.edu/~jburkardt/octave_src/NAME/ and of NAME_test/ are
downloaded into DIR/NAME (default build/burkardt).  NAME_test.m is
translated, compiled and run, and its output is compared with Octave's,
ignoring the timestamp and version lines.  Each library gets one line:
MATCH, DIFF (with the first differing line), COMPILE or TRANSLATE.

Many tests print random numbers, timings or round-off-sized residuals, so
DIFF does not by itself mean that the translation is wrong.
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import difflib
import io
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from o2f import translate_file  # noqa: E402
from xo2f import compile_program, find_octave  # noqa: E402
from compare_octave import octave_output  # noqa: E402

BASE = "https://people.sc.fsu.edu/~jburkardt/octave_src/"
DEFAULT = """
asa005 asa032 asa091 asa103 asa109 asa241 atbash bellman_ford bisection change_dynamic
chebyshev_series collatz collatz_recursive continued_fraction cycle_brent cycle_floyd dijkstra
doomsday e_spigot euclid fibonacci_spiral fresnel golden_section jacobi_eigenvalue
knapsack_dynamic legendre_rule levenshtein_distance luhn_code magic_matrix
matrix_chain_dynamic middle_square partition_greedy pi_spigot prime_factors rk4 rot13
simplex_coordinates sine_integral toeplitz_cholesky toms178 toms443 van_der_corput
zero_brent
""".split()
DATE = re.compile(r"^\d\d-\w\w\w-\d\d\d\d \d\d:\d\d:\d\d$|version")


def fetch(name: str, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for sub in (name, name + "_test"):
        try:
            with urllib.request.urlopen(f"{BASE}{sub}/{sub}.html", timeout=60) as r:
                html = r.read().decode("latin-1")
        except OSError as exc:
            print(f"  cannot read {sub}.html: {exc}")
            continue
        for f in re.findall(r'href\s*=\s*"([^"/]+\.m)"', html):
            try:
                with urllib.request.urlopen(f"{BASE}{sub}/{f}", timeout=60) as r:
                    (out / f).write_bytes(r.read())
            except OSError:
                pass        # some listed files are missing on the server


def clean(text: str) -> list[str]:
    return [ln.rstrip() for ln in text.replace("\r\n", "\n").splitlines() if not DATE.search(ln)]


def run_one(d: Path, name: str, octave: str, fc: str) -> str:
    src = d / f"{name}_test.m"
    if not src.exists():
        return "NO TEST"
    try:
        code, _ = translate_file(src)
    except Exception as exc:              # report and go on with the next library
        return f"TRANSLATE {str(exc)[:150]}"
    f90 = d / f"{name}_test.f90"
    f90.write_text(code)
    exe = d / f"{name}_test.exe"
    log = io.StringIO()
    with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
        ok = compile_program(f90, exe, fc, ["-O0"])
    if not ok:
        first = next((ln for ln in log.getvalue().splitlines() if "Error" in ln), "")
        return f"COMPILE {first[:150]}"
    try:
        r = subprocess.run([str(exe)], capture_output=True, text=True, cwd=d, timeout=300)
        fo = r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        fo = "<timeout>"
    oo = octave_output(octave, src)
    a, b = clean(oo), clean(fo)
    if a == b:
        return f"MATCH ({len(a)} lines)"
    first = next((x for x in difflib.unified_diff(a, b, lineterm="", n=0)
                  if x[:1] in "+-" and not x.startswith(("+++", "---"))), "")
    return f"DIFF first: {first[:150]}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*")
    ap.add_argument("--dir", default=str(ROOT / "build" / "burkardt"))
    ap.add_argument("--no-fetch", action="store_true")
    ap.add_argument("--octave")
    ap.add_argument("--fc", default="gfortran")
    a = ap.parse_args()
    octave = find_octave(a.octave)
    if octave is None:
        sys.exit("Octave not found: use --octave")
    counts = collections.Counter()
    for name in a.names or DEFAULT:
        d = Path(a.dir) / name
        if not a.no_fetch:
            fetch(name, d)
        res = run_one(d, name, octave, a.fc)
        counts[res.split()[0]] += 1
        print(f"{name}: {res}", flush=True)
    print(dict(counts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
