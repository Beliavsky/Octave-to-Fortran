# Octave-to-Fortran

`xo2f.py` is a source-to-source transpiler, written in Python, from a practical subset of
GNU Octave (and MATLAB) to modern Fortran.  It is aimed at numerical scripts: scalar and
array arithmetic, loops, matrix algebra, logical indexing, user functions, anonymous
functions and function handles, formatted output, and the common library functions used
in numerical methods.  The generated Fortran is meant to be read: integer loop
variables, whole-array expressions and intrinsics such as `matmul`, `sum` and `pack`
are used where Octave code maps onto them, and only what has no Fortran counterpart
goes through a small runtime module.

It is a companion to the Python-to-Fortran
([python-to-fortran](https://github.com/beliavsky/python-to-fortran)) and R-to-Fortran
([r-to-fortran](https://github.com/beliavsky/r-to-fortran)) transpilers, and it is
independent of the earlier, regex-based `omat.py` in
[ofort](https://github.com/beliavsky/ofort).  This one parses Octave into a syntax tree
and infers types before generating code.

## Quick start

Requirements: Python 3.10 or later, and `gfortran` (or another Fortran 2008 compiler)
to build the output.  Python needs no extra packages (`pytest` is used for the tests).

For output identical to Octave's, the compiled program should use the same math library
as Octave: functions such as `sin` and `exp` differ in the last bit between libraries
(`sin(pi)` is 1.2246063538223773e-16 in Octave 6.2 on Windows but 1.2246467991473532e-16
with a correctly rounded `sin`).  On Windows the `gfortran` that ships with Octave
(`Octave-6.2.0\mingw64\bin`, first on the `PATH`) gives exactly that; the comparisons in
`tests/` and `tools/burkardt_corpus.py` are made with it.

Install it as the command `o2f` (from a checkout, or from GitHub):

```bat
python -m pip install .
python -m pip install git+https://github.com/Beliavsky/Octave-to-Fortran
o2f prog.m --run                                  :: same options as xo2f.py below
```

An installed copy compiles the runtime once into `%USERPROFILE%\.o2f_build` (or
`$O2F_BUILD_DIR`).  Without installing, run `xo2f.py` from the checkout:

```bat
python xo2f.py examples\xgauss.m                  :: writes examples\xgauss.f90
python xo2f.py examples\xgauss.m --run            :: translate, compile and run
python xo2f.py examples\xgauss.m --run --time     :: with timings
python xo2f.py examples\xgauss.m --run-both       :: also run Octave and diff the outputs
python xo2f.py examples\xgauss.m --stdout         :: print the Fortran
python xo2f.py prog.m --fc ifx --fflags "-O3"     :: another compiler or other flags
```

`--run-both` uses `octave-cli` or `octave` from the `PATH` (or `--octave PATH`).  A
`.bat` wrapper is given only the script name, because such wrappers often forward one
argument.
Functions called by a script are found in the script itself or in `NAME.m` function
files in the script's directory and in directories given with `-I DIR`.  The runtime
module `runtime/octave_rt.f90` is compiled once into `build/` and reused.

## An example

This Octave function

```octave
function x = gauss_solve(A, b)
  n = length(b);
  for k = 1:n-1
    [~, p] = max(abs(A(k:n, k)));
    p = p + k - 1;
    if p ~= k
      A([k p], :) = A([p k], :);
      b([k p]) = b([p k]);
    end
    for i = k+1:n
      m = A(i, k) / A(k, k);
      A(i, k:n) = A(i, k:n) - m * A(k, k:n);
      b(i) = b(i) - m * b(k);
    end
  end
  x = zeros(n, 1);
  for i = n:-1:1
    x(i) = (b(i) - A(i, i+1:n) * x(i+1:n)) / A(i, i);
  end
end
```

called from a script with a 3x3 matrix and a column vector, becomes

```fortran
function gauss_solve(A_in, b_in) result(x)
   real(dp), intent(in) :: A_in(:,:)
   real(dp), intent(in) :: b_in(:)
   real(dp), allocatable :: x(:)
   real(dp), allocatable :: A(:,:), b(:)
   integer :: n, k, p, i
   real(dp) :: m
   A = A_in
   b = b_in
   n = size(b)
   do k = 1, n - 1
      p = maxloc(abs(A(k:n, k)), 1)
      p = p + k - 1
      if (p /= k) then
         A([k, p], :) = A([p, k], :)
         b([k, p]) = b([p, k])
      end if
      do i = k + 1, n
         m = A(i, k) / A(k, k)
         A(i, k:n) = A(i, k:n) - m * A(k, k:n)
         b(i) = b(i) - m * b(k)
      end do
   end do
   x = zeros(n)
   do i = n, 1, -1
      x(i) = (b(i) - dot_product(A(i, i + 1:n), x(i + 1:n))) / A(i, i)
   end do
end function gauss_solve
```

Because Octave passes arguments by value, arguments that the function modifies are
copied to locals (`A = A_in`).  A row vector times a column vector became
`dot_product`, and the `[~, p] = max(...)` idiom became `maxloc`.

## How it works

1. **Lexer** (`o2f/lexer.py`).  This step handles the context-dependent parts of Octave
   syntax.  `'` is a transpose after an operand and a string quote otherwise.  Inside
   `[...]`, whitespace separates elements (`[1 -2]` has two elements, `[1 - 2]` one) and
   newlines separate rows.  It also recognizes command syntax (`format long`,
   `hold on`), `%`/`#` comments, `%{ ... %}` block comments, and `...` continuation.
2. **Parser** (`o2f/parser.py`).  A recursive-descent parser with Octave's operator
   precedence (`-2^2` is `-4`, and `^` is left associative), `end` inside subscripts,
   multiple assignment with `~`, `if/elseif/else`, `for`, `while`, `do ... until`,
   `switch` (with cell-array case lists), `break`/`continue`/`return`, `+=`-style
   operators, `x++`, and functions defined in a script (Octave 4.4+ style or after
   `1;`) or in function files, with or without `end`.
3. **Type inference** (`o2f/types.py`, `o2f/translator.py`).  Every value has a base type
   (`int`, `real`, `bool`, `char` or function handle), a rank (scalar, vector or
   matrix) and, for vectors, an orientation (row or column).  The translator runs over
   the program repeatedly, joining the types of all assignments to each variable, until
   nothing changes.  A variable that only ever holds integer-valued expressions, such
   as literals, loop indices and sizes, is declared `integer`.  Anything that mixes in
   a division or a real value is `real(dp)`.
4. **Specialization**.  User functions are compiled separately for each combination of
   argument types (and number of arguments) used by callers, so `sq(3)` and
   `sq([1 2 3])` produce `sq_1` (scalar) and `sq_2` (vector).  `nargin` becomes a
   constant, and `if nargin < 2` default-argument branches are folded away.  A function
   with one output becomes a Fortran function.  One with several outputs becomes a
   subroutine.
5. **Anonymous functions** become internal procedures (after `contains`) of the
   program or procedure that defines them, so captured variables are reached by host
   association.  A handle can be called directly, passed to a user function (which then
   gets a dummy procedure argument with an explicit interface), or passed to `fzero`,
   `fminsearch`, `fminbnd`, `integral` and `arrayfun`.
6. **Code generation**.  The same translator pass, run once more in emit mode, writes
   the Fortran.  Long lines are split with `&` continuations.

## Structs, cell arrays, globals and varargin

* **Structs** become derived types in a module `NAME_types`.  The translator collects the
  fields assigned anywhere (`s.x = ...`, `struct('x', ...)`, nested `s.a.b = ...`).
  Struct values that meet (`t = s`, or several structs passed to one function) share a
  type.  Struct arrays (`p(i).x = ...`, `[p.x]`, `numel(p)`) are allocatable arrays
  of the type, and struct values pass to and return from functions.  `isfield`,
  `fieldnames`, `numfields`, `getfield` and `isstruct` are evaluated at translation
  time, since the fields are known then.  Display reproduces Octave's
  `scalar structure containing the fields:` layout, including nesting.

  ```octave
  p.pos = [0 0];  p.vel = [1 2];  p.mass = 1.0;
  ```
  ```fortran
  type :: p_t
     real(dp), allocatable :: pos(:)
     real(dp), allocatable :: vel(:)
     real(dp) :: mass = 0.0_dp
  end type p_t
  ```

* **Cell arrays** are arrays of the runtime type `cell_t`, whose elements hold a string, a
  number, a vector or a matrix.  Supported forms:
  * `{...}` literals, `c{i}`, `c{i} = v`, `c{end+1} = v` and `c(i:j)`;
  * `c{:}` as `printf` arguments, and `[c{:}]`;
  * loops over `numel(c)`, and `cell(1, n)`;
  * the functions `strjoin`, `strsplit`, `strcmp` on cells, `ismember(str, c)`, `sort`
    and `unique` of string cells, `num2cell`, and `cellfun` (including
    `'UniformOutput', false`).

  A cell can mix strings and numbers for display and printing, but `c{i}` needs elements
  of one kind, so the translator knows which component to read.
* **`global`** variables become variables of a module `NAME_globals`, which each scope
  declaring them reads with `use NAME_globals, only: ...`.
* **`persistent`** variables become `save` variables with a flag recording whether they
  have been set, so the usual `if isempty(count), count = 0; end` idiom works.
  `persistent n = 0` initialization is supported.
* **`varargin`**: functions are specialized on the number of arguments, so the extra
  arguments become separate dummy arguments.  `numel(varargin)` and `nargin` are
  constants, and `varargin{1}` is the dummy itself.  `varargin{k}` with a variable `k`
  uses a cell array built on entry.  `f(varargin{:})` passes the extra arguments on.

## Complex numbers

A value is `complex(dp)` when it comes from an imaginary literal (`3i`, `2.5j`) or the
unit `i`/`j` (when not used as a variable), or from `complex(a, b)`, `sqrt` or `log` of a
negative constant, `roots`, `fft` or `ifft`.  Arithmetic follows from there.  A constant
such as `1 - 2i` becomes `(1.0_dp, -2.0_dp)`.  `'` is the conjugate transpose
(`conjg`) and `.'` the plain transpose, and `x'*y` becomes `sum(conjg(x) * y)`.
Ordering comparisons use the real parts, as Octave does.

Supported:
* elementwise: `real imag conj abs angle arg iscomplex isreal`, and `sqrt exp log log10
  log2 sin cos tan asin acos atan sinh cosh tanh asinh acosh atanh` on complex arguments;
* reductions: `sum prod mean cumsum cumprod norm dot`;
* linear algebra: `\ inv det trace`, matrix powers;
* `roots` (Aberth iteration), and `fft`/`ifft` (mixed-radix, any length);
* `num2str`, `disp`, and display.

Display follows Octave (`z =  3 + 4i`, aligned complex matrices, e-notation).  Like
Octave, a complex result whose imaginary parts are all zero is shown as real.  `printf`
uses only the real part, as Octave does.  A function without complex support stops the
translation with a message, rather than producing invalid Fortran.

`sqrt(x)` or `log(x)` of a negative *variable* stays real (giving NaN), because the sign
isn't known at translation time.  Write `sqrt(complex(x, 0))` when a complex result is
wanted.  Results that depend on round-off (the order of complex roots, last digits of
`fft`) can differ from Octave's LAPACK/FFTW results.

## File input and output

* `fopen` (modes `r`, `w`, `a`; returns -1 on failure; `[fid, msg] = fopen(...)`), `fclose`
  (also `fclose('all')`), `fprintf(fid, ...)`, `fputs`, `fgetl`, `fgets`, `feof`, `frewind`.
  File ids 1 and 2 are standard output and standard error.
* `fscanf` and `sscanf` with numeric conversions (`%d %f %g %e`, `%*f` to skip, literal
  separators).  The format is reused until the input stops matching, as in Octave, and the
  size argument works (`[m Inf]`, `[m n]`, a count).
* `load` and `save -ascii` for numeric text files, in function or command syntax
  (`load data.txt` creates `data`); `dlmread`, `csvread`, `dlmwrite`, `csvwrite`;
  `fileread`, `exist`, `delete`.

`fgetl` returns -1 at the end of a file.  The translator gives each variable assigned
from `fgetl`/`fgets` a logical flag, so the usual loops translate directly:
`while ischar(line)` becomes `do while (line_ok)` and `if line == -1` becomes
`if (.not. line_ok)`.  Files written by `fprintf`, `dlmwrite`, `csvwrite` and
`save -ascii` are byte-for-byte the same as Octave's, including CRLF line endings for
`dlmwrite`/`csvwrite` on Windows.

Not supported: `.mat` files, `textscan`, `%s`/`%c` conversions in `fscanf`, `fread`/`fwrite`,
`fseek`/`ftell`, and reading from standard input.

## Mapping of Octave to Fortran

| Octave | Fortran |
|---|---|
| double scalar | `real(dp)` (or `integer` when provably integer-valued) |
| row/column vector | `real(dp), allocatable :: x(:)` (orientation tracked by the translator) |
| matrix | `real(dp), allocatable :: A(:,:)` |
| logical | `logical` |
| string `'abc'` | `character(len=:), allocatable` |
| `for i = 1:n` | `do i = 1, n` |
| `for v = vec` (or a non-integer range) | `do k1 = 1, size(vec)` with `v = vec(k1)` |
| `A*B`, `A*x`, `x'*y`, `x*y'` | `matmul`, `matmul`, `dot_product`, `outer` |
| `A\b`, `inv`, `det` | `solve` (LU with partial pivoting, or least-squares QR), `inv`, `det` |
| `x(x > 0)`, `x(mask) = 0` | `pack(x, x > 0)`, `where (mask) x = 0` |
| `x(end)`, `A(:, end)` | `x(size(x))`, `A(:, size(A, 2))` |
| `x(end+1) = v` | `x = [x, v]` |
| `sum(A)`, `sum(A, 2)`, `max(x)` | `sum(A, 1)`, `sum(A, 2)`, `maxval(x)` |
| `[m, i] = max(x)` | `m = maxval(x)` / `i = maxloc(x, 1)` |
| `zeros(1, n)`, `zeros(m, n)` | `zeros(n)`, `zeros(m, n)` (runtime functions) |
| `switch` on integers or strings | `select case` |
| `x = 5` (no semicolon) | `call show("x", x)` (Octave-style display) |
| `fprintf('%d %f\n', a, b)` | `call fprintf("%d %f\n", [oarg(a), oarg(b)])` |

Octave's automatic broadcasting (`A - mean(A)`, column vector plus row vector) is
translated with `spread`.  Matrices assigned element by element without being
preallocated are grown with `ensure_size`.

## Supported library functions

* Elementwise math: `abs sign sqrt cbrt exp log log2 log10 log1p expm1 sin cos tan asin
  acos atan atan2 sinh cosh tanh asinh acosh atanh sec csc cot sech csch coth asec acsc
  acot asech acsch acoth sind cosd tand asind acosd atand hypot gamma gammaln erf erfc
  besselj bessely` (integer orders) `floor ceil round fix mod rem nthroot factorial
  nchoosek gcd lcm isprime primes deg2rad rad2deg power xor`
* Construction: `zeros ones eye rand randn randi randperm linspace logspace colon repmat
  reshape diag` (with an offset) `magic vander true false Inf NaN cat horzcat vertcat
  meshgrid ndgrid`
* Reductions and statistics: `sum prod cumsum cumprod cummax cummin max min mean median
  mode std var skewness kurtosis quantile prctile corr corrcoef cov any all nnz numel
  length size rows columns isempty trapz diff`
* Linear algebra: `\ / inv det trace norm dot cross kron triu tril chol` (also
  `[R, p] = chol(A)`) `lu qr` (`[L, U, P] = lu(A)`, `[Q, R] = qr(A)`) `eig` (symmetric
  matrices, Jacobi method) `svd` (singular values) `cond rank mpower`
* Sorting and sets: `sort` (with indices and `'descend'`; complex values by absolute
  value and angle), `sortrows find` (also `[r, c, v] = find(A)`) `unique` (also
  `[u, i, j]`) `ismember setdiff intersect union fliplr flipud flip circshift isequal`,
  `hist` (counts and centers)
* Polynomials and interpolation: `polyval polyfit interp1` (linear)
* Functions of functions: `fzero` (Brent), `fminbnd` (Brent), `fminsearch`
  (Nelder-Mead), `fsolve` (damped Newton with a finite-difference Jacobian; options are
  ignored), `integral`/`quad`/`quadgk` (adaptive Gauss-Kronrod, infinite limits
  allowed), `arrayfun`, `feval`, `str2func` (see below)
* ODEs: `[t, y] = ode45(f, tspan, y0)` (Dormand-Prince) and `ode23` (Bogacki-Shampine)
  with Octave 6's defaults and step-size control, so they take the same steps as
  Octave; `odeset` options `RelTol`, `AbsTol`, `MaxStep` and `InitialStep` are used
  (others, such as events, are ignored), and `ode15s`/`ode23s` use the explicit `ode23`
* Bits: `bitand bitor bitxor bitshift bitget`
* Dates and times: `tic toc cputime clock now datevec datestr` (format 0), `version`
* Strings and output: `disp display fprintf printf sprintf num2str int2str mat2str
  upper lower strtrim deblank strcat strrep strcmp strcmpi strfind str2num str2double
  blanks dec2bin char error warning assert format fileparts isfile`, and
  `[x, count, errmsg, next] = sscanf(...)`.  Character matrices (`['abc'; 'def']`,
  `char('a', 'bcd')`) are arrays of strings: rows `m(i, :)`, elements `m(i, j)` and
  `size` work.  Arithmetic on characters uses their
  codes (`s + 1`, `c - '0'`), `<`/`>` compare codes element by element, and assigning
  past the end of a string lengthens it.
* Type queries: `isscalar isvector isrow iscolumn ischar isnumeric islogical isreal
  isnan isinf isfinite double logical int32` (and the other integer types)

Plotting and session commands (`figure`, `plot`, `hold`, `xlabel`, `clc`, `clear`,
`close all`, `pkg load`, ...) are dropped and leave a comment.

## Output fidelity

The runtime reproduces Octave's display format.  Under `format short` and
`format long`, scalars, vectors and matrices get the same field widths, decimal digits,
and choice between fixed and e-notation.  This covers integer-valued arrays,
exact zeros, NaN/Inf, large integers, unmodified ranges, empty arrays, logical arrays,
and wide matrices split into `Columns ... through ...` blocks.  `fprintf`/`sprintf`
reuse the format until the data are used up, and switch `%d` to a floating-point format
for non-integer values.  `num2str` and `mat2str` follow Octave's rules.

Every script in `examples/` (including `xdisplay.m`, which exercises the display
rules) gives output identical to Octave 6.2.0.  The baselines in `examples/expected`
were written by

```bat
python tools\compare_octave.py "examples\x*.m" --octave PATH\TO\octave-cli.exe --update
```

which runs each script in Octave and through the transpiler and diffs the outputs.
Use `--run-both` to do the same for one script.

## Limitations

These Octave features are not supported, and the translator stops with an error giving
the line number:

* `eval`, `classdef` classes, `containers.Map`, function handles stored in structs or
  cells, cells of structs or of cells, `struct` with cell values other than literal
  cells at a variable's first assignment, 2-D cell arrays (except `cell(n)` used through one subscript), dynamic field
  names `s.(name)`, regular expressions, and arrays of more than three dimensions;
* columns of character matrices and other subscripts beyond `m(i, :)` and `m(i, j)`;
* a variable whose kind changes (for example numeric to string) other than by a
  conversion such as `x = char(x)`;
* functions that are only defined, not called: types come from call sites, so translate
  a script that calls them.  A function file run as a program (`octave NAME_test.m`)
  works when its first function takes no arguments: the program calls it.

`str2func` of a literal string gives an ordinary handle.  `str2func` of a string made at
run time, such as `str2func(['@(x)', f_string])`, gives a formula that the runtime
compiles and evaluates element-wise: arithmetic, comparisons and the common
elementary functions, plus the program's own functions of one argument whose names
appear in its string literals.

Arrays of three dimensions (`zeros(m, n, p)`, `a(i, j, k)`, `a(:, :, k)`, `size`,
`sum(a, 3)`, display by pages) are supported for numbers and logicals.  An array
assigned beyond its end grows, as in Octave.  A persistent variable is shared by all
specializations of its function.

`addpath('../lib')` with a literal directory makes the translator look for function
files there too.  Command syntax (`hold on`, `fclose all`, `shading interp`) is a call
with string arguments.  Sparse matrices (`sparse`, `speye`, `spdiags`, `full`) are
stored as ordinary matrices, so a sparse matrix displayed without `full` looks like a
full one.

A function-handle variable may be reassigned to different functions when each
assignment is a statement of the same body (not inside a loop or `if`), and
`x = x'`, `x = x(:)` and conversions such as `x = char(x)` give x a new type from that
statement on.  A call of an undefined function in a statement becomes a run-time error,
as in Octave, so code in a branch that is never taken does not stop the translation.

Other differences:

* Types are fixed at translation: a variable has one type per specialization of its
  function, so `sqrt(x)` of a real `x` is real (NaN for a negative `x`, where Octave
  switches to complex).
* Graphics functions (`plot`, `figure`, `print`, `surf`, ...) do nothing, and a value
  computed only to be plotted is not computed.  Messages such as `Graphics saved as
  ...` printed with `fprintf` still appear.
* `try`/`catch` catches `error(...)` called directly in the `try` block (with
  `err.message` and `err.identifier`); errors raised in called functions or by the
  runtime still stop the program, with a warning at translation.
* `isfield` answers for the fields the struct type has anywhere in the program.  Fields
  never set in a particular struct value display as `[](0x0)`.
* `&&` and `||` become `.and.` and `.or.`.  Fortran does not guarantee short-circuit
  evaluation, although gfortran does short-circuit in practice.
* Integer-typed variables are default `integer`.  A product that overflows 32 bits
  (such as a factorial computed in a loop) needs a real starting value, for example
  `f = 1.0;`.
* Random numbers come from the Fortran `random_number` generator.  They do not match
  Octave's stream, and `rng(seed)` makes runs repeatable.
* `eye` returns an ordinary matrix, so it displays without Octave's
  "Diagonal Matrix" header (likewise the "Permutation Matrix" of `lu` and the `S` of
  `svd`).
* Linear algebra follows the operation order of LAPACK and OpenBLAS as Octave calls
  them (LU, Cholesky, the least-squares fallback for singular systems, `dgesvd` for
  `svd`, `dgeev` for nonsymmetric `eig`, `roots`), so results usually agree with Octave
  to the last digit; for ill-conditioned problems the last digits can still differ.
  These are written out in Fortran, not calls to LAPACK, so large problems are slow.
* Only an unmodified range assigned to a variable (`x = 0:0.1:1`) gets Octave's wider
  range display.  Octave also keeps some arithmetic on ranges (`2*(0:0.1:1)`) as a
  range, which is not tracked.
* `eig` of a nonsymmetric matrix gives eigenvalues in LAPACK's order; its eigenvectors
  are computed only when the eigenvalues are real, and their signs may differ from
  LAPACK's.  `[V, D] = eig` of a complex matrix, `eigs` beyond the small cases Octave
  handles with `eig`, and `max`, `min` and `sort` of complex values are not supported.
* Shapes are static.  A variable used both as a vector (`t(1:n) = ...`) and as a
  scalar (`t = a(k)`), or a function returning a row on one path and a column on
  another, is given one shape.  A row vector combined with a column vector broadcasts
  to a matrix, unless the result is stored in a vector, where Octave accepts it only for
  one-element vectors.  The product of two vectors of the same orientation, and an
  array stored in one element, are checked at run time to hold one element.
* `[t, y] = ode45(...)` with more than two times in `tspan` interpolates with cubic
  Hermite polynomials, so values between steps differ slightly from Octave's.
* Integer classes (`uint8`, `int32`, ...) are ordinary numbers, except that the
  conversions round and saturate, and so does arithmetic on a variable that always
  holds one class.

## Project layout

```
xo2f.py               command-line driver (translate, compile, run, compare)
o2f/lexer.py          tokenizer
o2f/parser.py         parser producing the AST in o2f/ast.py
o2f/types.py          the type lattice used for inference
o2f/translator.py     inference, specialization and Fortran generation
o2f/builtins.py       translation of Octave library functions
o2f/aggregates.py     structs and cell arrays
o2f/rewrite.py        AST rewrites (reassigned handles, x = x', loop-variable declarations)
o2f/fortran_lines.py  line continuation
runtime/octave_rt.f90 Fortran runtime: display, printf, linear algebra, statistics, ...
examples/             example scripts, function files and expected outputs
tests/                pytest suite (parser, translation, end-to-end examples)
tools/compare_octave.py  run scripts in Octave and in Fortran and diff the outputs
tools/burkardt_corpus.py download John Burkardt's Octave codes, translate, compare
```

## Tests

```bat
python -m pytest -q
```

The end-to-end tests translate each script in `examples/`, compile it with
`gfortran -fcheck=all`, run it, and compare the output with `examples/expected/NAME.out`.
After an intended change in output, check the new output and regenerate the baseline
with `python tests/test_examples.py --update NAME`.

## Testing on John Burkardt's codes

`tools/burkardt_corpus.py` downloads libraries and their test drivers from
[John Burkardt's MATLAB collection](https://people.sc.fsu.edu/~jburkardt/m_src/m_src.html)
(`--collection octave_src` for the Octave collection, which is no longer on the site)
into `build/burkardt`, translates each `NAME_test.m`, compiles it (with bounds checks)
and runs it, and compares its output with Octave's.  Timestamps, version strings,
timings, Octave's warnings (also when they interrupt an output line) and the text of
error messages are ignored; when the outputs differ, Octave is run a second time to
recognize tests that print random numbers or timings.  `--all` runs the whole
collection (many hours).

Each library gets a status: MATCH, ERROR-MATCH (the same output up to an error that
stops both programs), RANDOM, OCTAVE-UNDEF (Octave stops at a function it lacks, such
as `rng` in Octave 6, and the translation agrees up to there), DIFF, TRANSLATE,
COMPILE, OCTAVE-TIMEOUT, NO-TEST or FETCH-FAILED.  With `--octave-alt PATH` a newer
Octave is run where the first one lacks a function, giving MATCH-ALT, RANDOM-ALT or
DIFF-ALT; `rand`, `randn` and `rng(seed)` produce Octave's numbers, so seeded programs
compare exactly.

Octave runs with `tools/octave_noplot` first on its path: no-op stand-ins for the
plotting functions (as the translator treats them), so no windows open and plotting
does not slow Octave down; `--plots` runs Octave unchanged.  `--results FILE` saves each
library's status, and a later run with `--compare-with FILE` prints only the libraries
whose status changed, which makes a regression check:

```bat
python tools\burkardt_corpus.py --all --results before.json
rem ... change the translator ...
python tools\burkardt_corpus.py --all --no-fetch --compare-with before.json
```

`--octave-timeout` and `--run-timeout` set the time limits (240 and 120 seconds).

On the whole collection (1419 libraries, with Octave 6.2 and its own `gfortran`), 1361
test drivers translate and compile.  Compared with Octave: 855 give identical output and
82 more stop with the same error after identical output; 304 print random numbers or
timings, so Octave's own runs differ; 58 differ, mostly in the last digits of
ill-conditioned problems printed with 15 or more digits, and in the limitations above.
Octave took more than four minutes on 62 (with plotting stubbed out); compared instead
with the reference output Burkardt ships with each library, 18 of those are identical
too.  Most drivers that do not translate use three-dimensional computational geometry
(`convhulln`, `delaunayn` in 3-D), function handles chosen at run time, values that
become complex only at run time, or iterative sparse solvers.  `delaunay` triangulates points in the plane (Bowyer and Watson's
algorithm), so its triangles cover the same hull as Octave's but come in another order;
`convhull` likewise may start its loop at another point.  `imread` does not read images:
it fails as Octave does for a missing file.  `input` reads a line from standard input.
A row times a column (and `dot`) adds its terms in the order of OpenBLAS's `ddot` kernel,
a matrix times a vector (`A*x`, `x'*A`, `A'*x`) in the order of its `dgemv` kernels,
and a matrix product element by element with fused multiply-adds as its `dgemm` kernel
(except, sometimes, in a single last column), so such sums agree with Octave's to the
last bit; `linspace` builds its points from both ends, and `norm` scales its sum of
squares, as Octave does.

## Numerical code and attribution

The numerical routines in `runtime/octave_rt.f90` were written for this project from
standard algorithms:

* LU factorization with partial pivoting
* Householder QR least squares
* cyclic Jacobi eigenvalues
* Brent's root finder and minimizer
* Nelder-Mead
* 15-point Gauss-Kronrod quadrature

No third-party code is included.  When routines are adapted from projects listed in
[Fortran code on GitHub](https://beliavsky.github.io/Fortran-code-on-GitHub/), credit
them here and in the source.

## License

MIT; see [LICENSE](LICENSE).
