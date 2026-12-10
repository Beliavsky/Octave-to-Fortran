"""Lexer and parser tests."""

import pytest

from o2f import ast as A
from o2f.lexer import OctaveSyntaxError, tokenize
from o2f.parser import parse


def first_expr(src):
    st = parse(src).body[0]
    return st.expr


def matrix_row_lengths(src):
    m = first_expr(src)
    assert isinstance(m, A.Matrix)
    return [len(r) for r in m.rows]


@pytest.mark.parametrize("src, rows", [
    ("x = [1 -2 3];", [3]),
    ("x = [1 - 2 3];", [2]),
    ("x = [1 -2; 3 4];", [2, 2]),
    ("x = [a' b'];", [2]),
    ("x = [f(1) 2];", [2]),
    ("x = [1, 2\n 3, 4];", [2, 2]),
    ("x = [1 2 ...\n 3];", [3]),
    ("x = [ 1 2 ];", [2]),
    ("x = [x(end) +1];", [2]),
    ("x = [x(end) + 1];", [1]),
])
def test_matrix_whitespace(src, rows):
    assert matrix_row_lengths(src) == rows


def test_transpose_versus_string():
    e = first_expr("y = x';")
    assert isinstance(e, A.Postfix)
    e = first_expr("y = 'it''s';")
    assert isinstance(e, A.Str) and e.value == "it's"
    m = first_expr("y = [x 'abc'];")
    assert isinstance(m.rows[0][1], A.Str)


def test_double_quoted_escapes():
    e = first_expr('s = "a\\tb\\n";')
    assert e.value == "a\tb\n"


def test_comments_and_block_comments():
    prog = parse("x = 1; % comment\n%{\ny = 2;\n%}\n# another\nz = 3;")
    names = [st.targets[0].name for st in prog.body]
    assert names == ["x", "z"]


def test_precedence():
    e = first_expr("y = -2^2;")
    assert isinstance(e, A.UnOp) and isinstance(e.operand, A.BinOp) and e.operand.op == "^"
    e = first_expr("y = 2^3^2;")      # left associative in Octave
    assert isinstance(e.left, A.BinOp) and e.left.op == "^"
    e = first_expr("y = 1:n+1;")
    assert isinstance(e, A.Range) and isinstance(e.stop, A.BinOp)
    e = first_expr("y = a < b && c;")
    assert e.op == "&&"
    e = first_expr("y = 2^-1;")
    assert isinstance(e.right, A.UnOp)


def test_end_in_index():
    e = first_expr("y = x(end-1:end);")
    assert isinstance(e, A.Index)
    rng = e.args[0]
    assert isinstance(rng, A.Range) and isinstance(rng.stop, A.End)


def test_printed_flag():
    prog = parse("x = 1\ny = 2;\nz = 3, w = 4;")
    assert [st.printed for st in prog.body] == [True, False, True, False]


def test_multi_assign_and_tilde():
    st = parse("[~, i] = max(x);").body[0]
    assert isinstance(st.targets[0], A.Tilde)
    assert st.targets[1].name == "i"


def test_command_syntax():
    prog = parse("format long\nhold on\nclose all\nx = 1;")
    assert isinstance(prog.body[0], A.Command)
    assert prog.body[0].words == ["format", "long"]
    assert isinstance(prog.body[3], A.Assign)


def test_functions_and_script():
    prog = parse("1;\nfunction r = f(x)\n r = x + 1;\nend\n"
                 "function [a, b] = g(x, y)\n a = x; b = y;\nend\ndisp(f(2))")
    assert set(prog.functions) == {"f", "g"}
    assert prog.functions["g"].outputs == ["a", "b"]
    assert prog.functions["g"].params == ["x", "y"]
    assert len(prog.body) == 2


def test_function_file_without_end():
    prog = parse("function r = f(x)\n r = g(x);\nfunction y = g(x)\n y = 2*x;\n")
    assert set(prog.functions) == {"f", "g"}


def test_control_flow():
    src = """
for i = 1:3, s = i; end
while k < 3
  k++;
end
do
  k--;
until k < 0
switch x
  case 1
    y = 1;
  case {2, 3}
    y = 2;
  otherwise
    y = 3;
end
if a, b = 1; elseif c, b = 2; else, b = 3; end
"""
    kinds = [type(st).__name__ for st in parse(src).body]
    assert kinds == ["For", "While", "DoUntil", "Switch", "If"]


def test_anonymous_function():
    e = first_expr("f = @(x, y) x.^2 + y;")
    assert isinstance(e, A.AnonFunc) and e.params == ["x", "y"]
    e = first_expr("g = @sin;")
    assert isinstance(e, A.FuncHandle) and e.name == "sin"


def test_syntax_errors():
    with pytest.raises(OctaveSyntaxError):
        parse("x = [1 2")
    with pytest.raises(OctaveSyntaxError):
        tokenize("s = 'abc")
    with pytest.raises(OctaveSyntaxError):
        parse("x = 3ix;")


def test_imaginary_literals():
    e = first_expr("z = 2.5i;")
    assert isinstance(e, A.Num) and e.is_imag
    e = first_expr("z = 1e3j;")
    assert e.is_imag


def test_conjugate_and_plain_transpose():
    assert first_expr("y = x';").op == "'"
    assert first_expr("y = x.';").op == ".'"
