#!/usr/bin/env python3
"""Run Octave scripts both in Octave and through o2f + Fortran and report differences.

    python tools/compare_octave.py examples/*.m --octave PATH_TO_OCTAVE_CLI

Line endings are normalized before comparing.  Use --update to write the
Fortran output of matching scripts to examples/expected/NAME.out.
"""

from __future__ import annotations

import argparse
import difflib
import glob
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from o2f import translate_file  # noqa: E402
from xo2f import compile_program, find_octave, octave_command  # noqa: E402


def octave_output(octave: str, script: Path) -> str:
    r = subprocess.run(octave_command(octave, script.name),
                       capture_output=True, text=True, cwd=script.parent, timeout=600)
    return (r.stdout + r.stderr).replace("\r\n", "\n")


def fortran_output(script: Path, fc: str) -> str:
    try:
        code, _ = translate_file(script)
    except Exception as exc:          # report and go on with the next script
        return f"<translation failed: {exc}>\n"
    with tempfile.TemporaryDirectory() as d:
        f90 = Path(d) / (script.stem + ".f90")
        f90.write_text(code)
        exe = Path(d) / (script.stem + ".exe")
        if not compile_program(f90, exe, fc, ["-O0"]):
            return "<compilation failed>\n"
        r = subprocess.run([str(exe)], capture_output=True, text=True, cwd=script.parent,
                           timeout=600)
        return (r.stdout + r.stderr).replace("\r\n", "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("scripts", nargs="+")
    ap.add_argument("--octave")
    ap.add_argument("--fc", default=os.environ.get("FC", "gfortran"))
    ap.add_argument("--update", action="store_true")
    a = ap.parse_args()
    octave = find_octave(a.octave)
    if octave is None:
        sys.exit("Octave not found: use --octave")
    paths = []
    for pat in a.scripts:
        paths.extend(Path(p) for p in (glob.glob(pat) or [pat]))
    nsame = 0
    for p in paths:
        if p.read_text().lstrip().startswith("function"):
            continue
        o = octave_output(octave, p.resolve())
        f = fortran_output(p.resolve(), a.fc)
        if o == f:
            nsame += 1
            print(f"SAME {p.name}")
            if a.update:
                (ROOT / "examples" / "expected" / (p.stem + ".out")).write_text(f)
        else:
            print(f"DIFF {p.name}")
            sys.stdout.writelines(difflib.unified_diff(o.splitlines(True), f.splitlines(True),
                                                       "octave", "fortran", n=1))
    print(f"{nsame} of {len(paths)} scripts give the same output")
    return 0


if __name__ == "__main__":
    sys.exit(main())
