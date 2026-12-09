"""Translate, compile and run every example script and compare the output with
examples/expected/NAME.out.

After checking a changed output by hand (or against Octave), rewrite its
baseline with
    python tests/test_examples.py --update NAME
"""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from o2f import translate_file  # noqa: E402
from xo2f import compile_program  # noqa: E402

EXAMPLES = ROOT / "examples"
EXPECTED = EXAMPLES / "expected"
FC = shutil.which("gfortran")


def example_scripts():
    out = []
    for p in sorted(EXAMPLES.glob("*.m")):
        if p.read_text().lstrip().startswith("function"):
            continue        # function files are used by the scripts
        out.append(p)
    return out


def run_example(path: Path, workdir: Path) -> str:
    code, _ = translate_file(path)
    f90 = workdir / (path.stem + ".f90")
    f90.write_text(code)
    exe = workdir / (path.stem + ".exe")
    assert compile_program(f90, exe, FC, ["-O0", "-fcheck=all"]), f"{path.name} did not compile"
    r = subprocess.run([str(exe)], capture_output=True, text=True, cwd=path.parent, timeout=120)
    assert r.returncode == 0, r.stderr
    return r.stdout


@pytest.mark.skipif(FC is None, reason="gfortran not found")
@pytest.mark.parametrize("path", example_scripts(), ids=lambda p: p.stem)
def test_example(path, tmp_path):
    expected_file = EXPECTED / (path.stem + ".out")
    if not expected_file.exists():
        pytest.skip(f"no expected output for {path.name}")
    out = run_example(path, tmp_path)
    assert out == expected_file.read_text()


if __name__ == "__main__":
    import argparse
    import tempfile
    ap = argparse.ArgumentParser()
    ap.add_argument("--update", nargs="*", help="examples whose expected output is rewritten "
                    "(all when no names are given)")
    a = ap.parse_args()
    names = set(a.update or [])
    EXPECTED.mkdir(exist_ok=True)
    for p in example_scripts():
        if names and p.stem not in names:
            continue
        with tempfile.TemporaryDirectory() as d:
            out = run_example(p, Path(d))
        (EXPECTED / (p.stem + ".out")).write_text(out)
        print(f"updated {p.stem}.out")
