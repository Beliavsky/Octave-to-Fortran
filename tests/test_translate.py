"""Translation tests: check fragments of the generated Fortran."""

import pytest

from o2f import TranslateError, translate_source


def tr(src):
    code, _ = translate_source(src, name="t")
    return code


def test_integer_loop_and_declarations():
    code = tr("s = 0;\nfor i = 1:10\n  s = s + i;\nend\ndisp(s)")
    assert "integer :: s, i" in code
    assert "do i = 1, 10" in code


def test_real_promotion():
    code = tr("s = 0;\nfor k = 1:4\n  s = s + 1/k;\nend\ndisp(s)")
    assert "real(dp) :: s" in code
    assert "1.0_dp / k" in code


def test_matrix_products():
    code = tr("A = [1 2; 3 4];\nx = [1; 2];\ny = A*x;\nd = x'*x;\nO = x*x';\n"
              "disp(y); disp(d); disp(O)")
    assert "reshape([1, 2, 3, 4], [2, 2], order=[2, 1])" in code
    assert "matmul(A, x)" in code
    assert "dot_product(x, x)" in code
    assert "outer(x, x)" in code


def test_backslash_and_transpose():
    code = tr("A = [4 1; 1 3];\nb = [1; 2];\nx = A \\ b;\nB = A';\ndisp(x); disp(B)")
    assert "solve(" in code
    assert "transpose(A)" in code


def test_logical_indexing():
    code = tr("x = [1 -2 3];\ny = x(x > 0);\nx(x < 0) = 0;\ndisp(y); disp(x)")
    assert "pack(x, x > 0)" in code
    assert "where (x < 0) x = 0" in code


def test_end_and_sections():
    code = tr("x = 1:10;\ny = x(end-2:end);\nz = x(end:-1:1);\ndisp(y); disp(z)")
    assert "x(size(x) - 2:size(x))" in code
    assert "x(size(x):1:-1)" in code


def test_user_function_specialization():
    src = "1;\nfunction r = sq(x)\n  r = x.^2;\nend\ndisp(sq(2))\ndisp(sq([1 2]))"
    code = tr(src)
    assert "function sq_1(x) result(r)" in code
    assert "function sq_2(x) result(r)" in code
    assert "real(dp), intent(in) :: x(:)" in code


def test_multiple_outputs_become_subroutine():
    src = ("1;\nfunction [s, p] = sp(v)\n s = sum(v); p = prod(v);\nend\n"
           "[a, b] = sp([1 2 3]);\ndisp(a+b)")
    code = tr(src)
    assert "subroutine sp(v, s, p)" in code
    assert "call sp(" in code


def test_modified_argument_is_copied():
    src = "1;\nfunction y = f(x)\n x = x + 1;\n y = x;\nend\ndisp(f(1))"
    code = tr(src)
    assert "x = x_in" in code


def test_nargin_default_is_folded():
    src = ("1;\nfunction y = f(x, k)\n if nargin < 2\n  k = 2;\n end\n y = x^k;\nend\n"
           "disp(f(3))\ndisp(f(3, 3))")
    code = tr(src)
    assert "nargin" not in code
    assert "if (" not in code
    assert "k = 2" in code


def test_anonymous_function_becomes_internal_procedure():
    code = tr("c = 2;\nf = @(x) c*x.^2;\ndisp(f(3))")
    assert "contains" in code
    assert "function f(x) result(res)" in code
    assert "f(3.0_dp)" in code


def test_handle_passed_to_user_function():
    src = ("1;\nfunction r = twice(g, x)\n r = g(g(x));\nend\n"
           "disp(twice(@(t) t + 1, 1))")
    code = tr(src)
    assert "interface" in code
    assert "function g(x1) result(res)" in code


def test_display_calls():
    code = tr("x = 5\nv = [1 2 3]\nc = [1; 2]")
    assert 'call show("x", x)' in code
    assert 'call show("c", c, col=.true.)' in code


def test_printf_args():
    code = tr("x = 2;\nfprintf('%d %s\\n', x, 'ab');")
    assert 'call fprintf("%d %s\\n", [oarg(x), oarg("ab")])' in code


def test_select_case():
    code = tr("n = 2;\nswitch n\n case 1\n  disp('one')\n case {2, 3}\n  disp('few')\n"
              " otherwise\n  disp('many')\nend")
    assert "select case (n)" in code
    assert "case (2, 3)" in code
    assert "case default" in code


def test_growth_by_end_plus_one():
    code = tr("x = [];\nfor k = 1:3\n x(end+1) = k;\nend\ndisp(x)")
    assert "x = [x, k]" in code


def test_growth_without_preallocation():
    code = tr("for k = 1:3\n y(k) = 2*k;\nend\ndisp(y)")
    assert "call ensure_size(y, k)" in code


def test_name_collisions_are_renamed():
    code = tr("sum = 3;\nA = 1; a = 2;\ndisp(sum + A + a)")
    assert "sum_ = 3" in code
    assert "a_ = 2" in code


def test_deal_evaluates_before_assigning():
    # inside a loop: temporaries keep the old values
    code = tr("a = 1; b = 2;\nfor k = 1:3\n  [a, b] = deal(b, a);\nend\ndisp([a b])")
    assert "itmp1 = b" in code
    # at the top level the earlier variables get their own names
    code = tr("a = 1; b = 2;\n[a, b] = deal(b, a);\ndisp([a b])")
    assert "a = b_0" in code and "b = a_0" in code


def test_struct_becomes_derived_type():
    code = tr("s.a = 1;\ns.name = 'x';\ns.v = [1 2 3];\ndisp(s.a + sum(s.v))")
    assert "type :: s_t" in code
    assert "character(len=:), allocatable :: name" in code
    assert "type(s_t) :: s" in code
    assert "s%a = 1" in code
    assert "s%a + sum(s%v)" in code


def test_struct_constructor_and_struct_arrays():
    code = tr("o = struct('tol', 1e-6, 'n', 3);\nfor i = 1:3\n p(i).x = i;\nend\n"
              "disp(o.n); disp([p.x])")
    assert "o_t(tol=1.0e-6_dp, n=3)" in code
    assert "type(p_t), allocatable :: p(:)" in code
    assert "call ensure_size(p, i)" in code
    assert "p(i)%x = i" in code
    assert "call disp(p%x)" in code


def test_structs_through_functions():
    src = ("1;\nfunction s = bump(s)\n s.n = s.n + 1;\nend\n"
           "s.n = 1;\ns = bump(s);\ndisp(s.n)")
    code = tr(src)
    assert "type(s_t), intent(in) :: s_in" in code
    assert "s = s_in" in code


def test_cell_arrays():
    code = tr("c = {'ab', 'cde'};\nfor i = 1:numel(c)\n disp(c{i})\nend\n"
              "c{end+1} = 'f';\nfprintf('%s\\n', c{:});\nw = [c{:}];\ndisp(w)")
    assert "c = cell_list(to_cell(\"ab\"), to_cell(\"cde\"))" in code
    assert "call disp(c(i)%s)" in code
    assert "c = cell_append(c, to_cell(\"f\"))" in code
    assert "[oarg(c)]" in code
    assert "w = cat_str(c)" in code


def test_global_and_persistent():
    src = ("1;\nfunction n = tick()\n persistent k;\n if isempty(k)\n  k = 0;\n end\n"
           " k = k + 1;\n n = k;\nend\nfunction bump()\n global G\n G = G + 1;\nend\n"
           "global G\nG = 0;\nbump();\ndisp(G + tick())")
    code = tr(src)
    assert "module t_globals" in code
    assert "use t_globals, only: G" in code
    assert "integer, save :: tick_k" in code
    assert "logical, save :: tick_k_set = .false." in code
    assert "if (.not. tick_k_set) then" in code


def test_varargin():
    src = ("1;\nfunction s = total(varargin)\n s = 0;\n for k = 1:nargin\n"
           "  s = s + varargin{k};\n end\nend\nfunction r = first(varargin)\n r = varargin{1};\nend\n"
           "disp(total(1, 2, 3))\ndisp(first(5, 6))")
    code = tr(src)
    assert "function total(varargin_1, varargin_2, varargin_3) result(s)" in code
    assert "varargin(k)%x" in code
    assert "r = varargin_1" in code


def test_complex_literals_and_types():
    code = tr("z = 3 + 4i;\nw = -2i;\nv = [1, 2i];\ndisp(abs(z) + abs(w)); disp(v)")
    assert "complex(dp) :: z, w" in code
    assert "z = (3.0_dp, 4.0_dp)" in code
    assert "w = (0.0_dp, -2.0_dp)" in code
    assert "v = [(1.0_dp, 0.0_dp), (0.0_dp, 2.0_dp)]" in code


def test_complex_transposes_and_functions():
    code = tr("v = [1+1i, 2];\na = v';\nb = v.';\nd = v*v';\n"
              "disp(real(d) + imag(v(1)) + angle(v(2))); disp(conj(a)); disp(b)")
    assert "a = conjg(v)" in code
    assert "b = v\n" in code
    assert "d = sum(v * conjg(v))" in code
    assert "aimag(v(1))" in code
    assert "atan2(aimag(v(2)), real(v(2)))" in code


def test_sqrt_of_negative_constant_is_complex():
    code = tr("s = sqrt(-4);\ndisp(s)")
    assert "complex(dp) :: s" in code
    assert "sqrt((-4.0_dp, 0.0_dp))" in code


def test_complex_needs_explicit_real_part():
    with pytest.raises(TranslateError) as exc:
        tr("z = 1 + 2i;\nx = zeros(1, 3);\nx(floor(z)) = 1;")
    assert "complex" in str(exc.value)


def test_file_writing():
    code = tr("fid = fopen('out.txt', 'w');\nfprintf(fid, '%d\\n', 5);\nfputs(fid, 'x');\n"
              "fclose(fid);\nfprintf(2, 'warning\\n');\ndlmwrite('m.txt', [1 2; 3 4]);")
    assert 'fid = fopen("out.txt", "w")' in code
    assert 'call fprintf("%d\\n", [oarg(5)], fid=fid)' in code
    assert 'call fputs("x", fid=fid)' in code
    assert "call fclose(fid)" in code
    assert 'call fprintf("warning\\n", fid=2)' in code
    assert 'call dlmwrite("m.txt", real(reshape(' in code


def test_fgetl_loops_use_a_flag():
    code = tr("fid = fopen('in.txt');\nline = fgetl(fid);\nwhile ischar(line)\n"
              "  disp(line)\n  line = fgetl(fid);\nend\nfclose(fid);")
    assert "line = fgetl(fid, line_ok)" in code
    assert "do while (line_ok)" in code
    code = tr("fid = fopen('in.txt');\nwhile true\n s = fgetl(fid);\n if s == -1, break; end\n"
              " disp(s)\nend")
    assert "if (.not. s_ok) then" in code


def test_reading_numbers():
    code = tr("A = load('a.txt');\nB = dlmread('b.csv', ';');\nC = csvread('c.csv');\n"
              "v = sscanf('1 2', '%d');\nfid = fopen('d.txt');\nM = fscanf(fid, '%f', [2 Inf]);\n"
              "disp(A); disp(B); disp(C); disp(v); disp(M)")
    assert 'A = load_matrix("a.txt")' in code
    assert 'B = dlmread("b.csv", ";")' in code
    assert 'C = csvread("c.csv")' in code
    assert 'v = sscanf("1 2", "%d")' in code
    assert 'M = fill_matrix(fscanf(fid, "%f"), 2)' in code


def test_load_and_save_command_syntax():
    code = tr("x = [1 2 3];\nsave -ascii vals.txt x\nload vals.txt\ndisp(vals)")
    assert 'call save_ascii("vals.txt", real(x, dp))' in code
    assert 'vals = load_matrix("vals.txt")' in code


def test_exist():
    code = tr("x = 1;\na = exist('x');\nb = exist('f.txt', 'file');\ndisp(a + b)")
    assert "a = 1" in code
    assert 'b = exist_file("f.txt")' in code


def test_function_file_runs_its_first_function():
    code = tr("function main_test()\n  disp(1)\nend\n")
    assert "program t" in code and "call main_test()" in code


def test_program_renamed_when_it_clashes_with_a_function():
    code, _ = translate_source("function t()\n  disp(1)\nend\n", name="t")
    assert "program t_main" in code


def test_loop_variable_read_after_loop_keeps_last_value():
    code = tr("function [x, it] = f(n)\n  x = 0;\n  for it = 1:n\n    x = x + 1;\n  end\nend\n"
              "[a, b] = f(3);\ndisp(b)")
    assert "it = k1" in code


def test_handle_variable_reassigned():
    code = tr("1;\nfunction y = g(f)\n  y = f(1);\nend\nf = @sin;\ndisp(g(f))\nf = @cos;\ndisp(g(f))")
    assert code.count("end function g") == 2 and "sin_x87(" in code and "cos_x87(" in code


def test_character_arithmetic():
    code = tr("s = 'abc';\nx = s + 1;\nc = s(2) - 'a';\nb = s >= 'b';\ndisp(x); disp(c); disp(b)")
    assert "char_codes(s) + 1" in code
    assert 'iachar(s(2:2)) - iachar("a")' in code


def test_string_grows_on_assignment():
    code = tr("s = 'ab';\ns(3) = 'c';\ndisp(s)")
    assert 'call set_chars(s, 3, 3, "c")' in code


def test_floor_of_large_value_stays_real():
    code = tr("r = 1e10;\nr = floor(r / 7);\ndisp(r)")
    assert "floor_r(r / 7" in code


def test_integer_power_beyond_32_bits_is_real():
    code = tr("x = 2^53;\nfprintf('%d\\n', x);")
    assert "9007199254740992.0_dp" in code


def test_undefined_function_fails_when_called():
    code = tr("y = no_such_function(1);\ndisp(y)")
    assert 'undefined_function("no_such_function")' in code


def test_new_builtins():
    code = tr("m = magic(4);\nd = diag(m, 1);\nb = bitand(12, 10);\nz = fsolve(@(x) x^2 - 2, 1);\n"
              "disp(d); disp(b); disp(z)")
    assert "magic(4)" in code and "diag(m, 1)" in code and "iand(" in code
    assert "fsolve(" in code


def test_three_dimensional_arrays():
    code = tr("d = zeros(2, 3, 4);\nd(1, 2, 3) = 5;\ng = d(:, :, 3);\ndisp(g); disp(size(d))")
    assert "real(dp), allocatable :: d(:,:,:)" in code
    assert "zeros3(2, 3, 4)" in code and "d(1, 2, 3) = 5" in code


def test_ode_solvers_and_formulas():
    code = tr("[t, y] = ode45(@(t, y) -y, [0 1], 1);\ndisp(y(end))\n"
              "s = 'x.^2';\nf = str2func(['@(x)', s]);\ndisp(f(3))")
    assert "call ode_solve(" in code and '"ode45"' in code
    assert "formula_s(f, 3" in code


def test_character_matrix_and_command_syntax():
    code = tr("m = ['ab'; 'cd'];\ndisp(m(2, :))\nhold on\ndisp 'a, b'")
    assert "[character(len=2) :: " in code
    assert 'call disp("a, b")' in code


def test_power_operator_and_graphics_handle():
    code = tr("x = 2**3;\nh = plot(1:3);\ndisp(x + h)")
    assert "2**3" in code or "8" in code
    assert "h = 0.0_dp" in code


def test_persistent_is_a_module_variable():
    code = tr("1;\nfunction v = mem(i, v)\n persistent s;\n if i < 0\n  v = s;\n else\n  s = v;\n"
              " end\nend\nmem(1, 2);\ndisp(mem(-1, 0))")
    funcs = code.split("contains")[0]
    assert "save :: mem_s" in funcs


def test_sparse_and_sortrows():
    code = tr("A = sparse([1 2], [1 2], [3 4], 2, 2);\nB = sortrows(full(A), -1);\ndisp(B)")
    assert "sp_build(" in code and "sortrows_sub(" in code


@pytest.mark.parametrize("src, msg", [
    ("c = {1, 'a'};\nk = 1;\nx = c{k};", "different types"),
    ("s.a = 1;\nfor k = 1:2\n  s = 'abc';\nend", "struct"),
    ("y = bicg(1);\ndisp(y)", "unsupported function"),
    ("fid = fopen('a.txt');\nc = fscanf(fid, '%s');", "numeric conversions"),
    ("x = 1;\nfor k = 1:2\n  x = 'abc';\nend", "character"),
])
def test_errors(src, msg):
    with pytest.raises(TranslateError) as exc:
        tr(src)
    assert msg in str(exc.value)


@pytest.mark.parametrize("src, msg", [
    ("classdef A\n  properties\n    a = 1;\n  end\nend", "classdef"),
    ("s.n = 1;\nf = 'n';\ny = s.(f);", "dynamic field names"),
])
def test_unsupported_features_are_named(src, msg):
    from o2f import OctaveSyntaxError
    with pytest.raises((TranslateError, OctaveSyntaxError)) as exc:
        tr(src)
    assert msg in str(exc.value)


def test_try_catch_of_error_in_try_block():
    code = tr("try\n  error('my:id', 'bad %d', 3);\ncatch err\n  disp(err.message);\nend")
    assert "try1: block" in code and "exit try1" in code
    assert "err_message = sprintf(" in code


def test_number_then_string_gets_two_variables():
    # x = 'text' after a number: the earlier x gets its own name
    code = tr("x = 1;\ndisp(x + 1)\nx = 'abc';\ndisp(x)")
    assert "x_0" in code


def test_long_lines_are_wrapped():
    src = "x = [" + " ".join(str(k) for k in range(1, 80)) + "];\ndisp(sum(x))"
    code = tr(src)
    assert all(len(ln) <= 132 for ln in code.splitlines())
    assert "&" in code


def test_rmpath_of_own_directory(tmp_path):
    # after rmpath of the program's own directory, Octave no longer finds the
    # functions of that directory that have not run yet
    from o2f import translate_file
    d = tmp_path / "lib"
    d.mkdir()
    (d / "first_fn.m").write_text("function first_fn()\n  disp(1)\nend\n")
    (d / "second_fn.m").write_text("function second_fn()\n  disp(2)\nend\n")
    (d / "main_test.m").write_text("function main_test()\n  first_fn();\n"
                                   "  rmpath('../lib');\n  first_fn();\n  second_fn();\nend\n")
    code, _ = translate_file(d / "main_test.m")
    assert "call cwd_path(0)" in code
    assert 'call cwd_enter(' in code and '"second_fn")' in code


def test_inline_argument_p():
    # Octave 6.2's inline cannot evaluate a function of an argument named p: the
    # call stops with its error
    code = tr("h = inline('2*p', 'p');\ndisp(h(3))")
    assert "error_value(" in code and "'p' undefined" in code


def test_load_of_a_mat_file_stops_at_run_time():
    # Octave stops if the file is missing; reading MAT files is not translated
    code = tr("disp(1)\nload data.mat\ndisp(x)")
    assert 'call load_mat("data.mat")' in code
    assert "disp(x)" not in code and "x" not in code.split('load_mat("data.mat")')[1].split("end program")[0]
