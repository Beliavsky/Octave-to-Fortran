#!/usr/bin/env python3
"""xo2f: translate an Octave/MATLAB script to Fortran, and optionally compile and run it.

Examples:
    python xo2f.py examples/xhello.m                 # writes examples/xhello.f90
    python xo2f.py examples/xhello.m --run           # translate, compile, run
    python xo2f.py examples/xhello.m --run-both      # also run Octave and compare
"""

from __future__ import annotations

import argparse
import difflib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from o2f import RUNTIME_PATH, OctaveSyntaxError, TranslateError, translate_file

ROOT = Path(__file__).resolve().parent


def build_dir() -> Path:
    # a source checkout builds in its build/; an installed copy in the user's home
    default = ROOT / "build" if (ROOT / "runtime").is_dir() else Path.home() / ".o2f_build"
    d = Path(os.environ.get("O2F_BUILD_DIR", default))
    d.mkdir(parents=True, exist_ok=True)
    return d


_FC_IDS: dict = {}


def compiler_id(fc: str) -> str:
    """A short tag for the compiler: its resolved path and version (module and object
    files of one compiler cannot be used with another)."""
    if fc not in _FC_IDS:
        import hashlib
        path = shutil.which(fc) or fc
        try:
            r = subprocess.run([fc, "--version"], capture_output=True, text=True, timeout=60)
            ver = (r.stdout or r.stderr).splitlines()[0] if (r.stdout or r.stderr) else ""
        except (OSError, subprocess.TimeoutExpired):
            ver = ""
        _FC_IDS[fc] = hashlib.sha1(f"{Path(path).resolve()}|{ver}".encode()).hexdigest()[:8]
    return _FC_IDS[fc]


def compile_runtime(fc: str, flags: list[str]) -> Path:
    """Compile octave_rt.f90 once per compiler (path and version) and flags; returns
    the object file."""
    tag = "_".join([Path(fc).stem, compiler_id(fc)] + [f.strip("-").replace("=", "") for f in flags])
    tag = "".join(ch if ch.isalnum() or ch in "_." else "_" for ch in tag)
    d = build_dir() / tag
    d.mkdir(parents=True, exist_ok=True)
    obj = d / "octave_rt.o"
    if not obj.exists() or obj.stat().st_mtime < RUNTIME_PATH.stat().st_mtime:
        cmd = [fc, *flags, "-c", str(RUNTIME_PATH), "-o", str(obj), f"-J{d}"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            sys.stderr.write(r.stdout + r.stderr)
            raise SystemExit("compilation of the runtime failed")
    return obj


def compile_program(f90: Path, exe: Path, fc: str, flags: list[str]) -> bool:
    obj = compile_runtime(fc, flags)
    # the program's own module files go to a scratch directory, not the runtime's
    with tempfile.TemporaryDirectory() as tmp:
        cmd = [fc, *flags, f"-I{obj.parent}", f"-J{tmp}", str(Path(f90).resolve()), str(obj),
               "-o", str(Path(exe).resolve())]
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=tmp)
    if r.returncode != 0:
        sys.stderr.write(r.stdout + r.stderr)
        return False
    return True


def run(cmd: list[str], cwd: Path) -> tuple[str, float, int]:
    t0 = time.perf_counter()
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    dt = time.perf_counter() - t0
    out = r.stdout
    if r.stderr:
        out += r.stderr
    return out, dt, r.returncode


def octave_command(octave: str, script_name: str) -> list[str]:
    """Command running a script in Octave.  A .bat/.cmd wrapper may forward only
    its first argument, so it is given the script name alone."""
    if Path(octave).suffix.lower() in (".bat", ".cmd"):
        return [octave, script_name]
    return [octave, "--no-gui", "--quiet", "--no-window-system", script_name]


def find_octave(explicit: str | None) -> str | None:
    if explicit:
        return explicit
    for name in ("octave-cli", "octave"):
        p = shutil.which(name)
        if p:
            return p
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Translate Octave/MATLAB code to Fortran.")
    ap.add_argument("source", help="Octave script (.m)")
    ap.add_argument("-o", "--output", help="output Fortran file (default: SOURCE with .f90)")
    ap.add_argument("-I", "--path", action="append", default=[],
                    help="extra directory searched for function files")
    ap.add_argument("--compile", action="store_true", help="compile the generated Fortran")
    ap.add_argument("--run", action="store_true", help="compile and run the generated Fortran")
    ap.add_argument("--run-both", action="store_true",
                    help="run the Octave script and the Fortran program and compare outputs")
    ap.add_argument("--octave", help="Octave executable (default: octave-cli or octave on PATH)")
    ap.add_argument("--fc", default=os.environ.get("FC", "gfortran"), help="Fortran compiler")
    ap.add_argument("--fflags", default="-O2", help="compiler flags (default: -O2)")
    ap.add_argument("--time", action="store_true", help="report timings")
    ap.add_argument("--stdout", action="store_true", help="print the Fortran code")
    args = ap.parse_args(argv)

    src = Path(args.source)
    if not src.is_file():
        ap.error(f"no such file: {src}")
    t0 = time.perf_counter()
    try:
        code, warnings = translate_file(src, search_dirs=args.path)
    except (OctaveSyntaxError, TranslateError) as exc:
        print(f"{src}: {exc}", file=sys.stderr)
        return 2
    t_tr = time.perf_counter() - t0
    for w in warnings:
        print(f"{src}: warning: {w}", file=sys.stderr)
    out = Path(args.output) if args.output else src.with_suffix(".f90")
    out.write_text(code, encoding="utf-8")
    if args.stdout:
        print(code)
    if not (args.compile or args.run or args.run_both):
        print(f"wrote {out}")
        if args.time:
            print(f"translate: {t_tr:.3f} s")
        return 0
    flags = args.fflags.split()
    exe = out.with_suffix(".exe" if os.name == "nt" else "")
    t0 = time.perf_counter()
    if not compile_program(out.resolve(), exe.resolve(), args.fc, flags):
        print(f"{out}: compilation failed", file=sys.stderr)
        return 3
    t_c = time.perf_counter() - t0
    status = 0
    if args.run or args.run_both:
        fout, t_f, rc = run([str(exe.resolve())], cwd=src.resolve().parent)
        if args.run_both:
            octave = find_octave(args.octave)
            if octave is None:
                print("Octave not found; showing the Fortran output only", file=sys.stderr)
                sys.stdout.write(fout)
            else:
                oout, t_o, _ = run(octave_command(octave, src.name), cwd=src.resolve().parent)
                oout = oout.replace("\r\n", "\n")
                fout = fout.replace("\r\n", "\n")
                if oout == fout:
                    sys.stdout.write(fout)
                    print("--- Octave and Fortran outputs match")
                else:
                    print("--- outputs differ (- Octave, + Fortran):")
                    sys.stdout.writelines(difflib.unified_diff(
                        oout.splitlines(True), fout.splitlines(True), "octave", "fortran"))
                    status = 1
                if args.time:
                    print(f"octave run: {t_o:.3f} s")
        else:
            sys.stdout.write(fout)
        if rc != 0 and status == 0:
            status = rc
        if args.time:
            print(f"translate: {t_tr:.3f} s, compile: {t_c:.3f} s, fortran run: {t_f:.3f} s")
    else:
        print(f"wrote {out} and {exe}")
    return status


if __name__ == "__main__":
    sys.exit(main())
