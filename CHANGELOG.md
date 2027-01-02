# Changelog

## Unreleased

Language

* Indexing the value of any expression, as Octave allows: `size(A)(1)`,
  `sum(eye(3)(:))`, `sort(v)(1)`, `(A')(i, j)`, `f(x){k}`.
* Struct arrays from `struct()` with cell values (`struct('a', {})`); `rmfield` of a
  scalar struct.
* Cell arrays of literals of different kinds read with literal indices (`c{2}`,
  `c{1:2}`, `c{:}`); `cellfun` queries (`numel`, `isempty`, `ischar`, ...) over cells
  of mixed types; `cell2mat` of 1-D cell arrays.
* A temporary reused within a loop or branch for values of different classes or
  shapes; integer-class arithmetic of literals rounds and saturates.

Library

* Regular expressions: `regexprep`, `regexp` and `regexpi` (start, end, match,
  split, once), with Octave's handling of empty matches.
* `conv`, `deconv` and `filter`; `interp1` with `pchip`/`cubic` and extrapolation;
  `pchip`; `interp2` (linear); `fminsearch` as Octave's nmsmax; `[p, S, mu] =
  polyfit(...)`; `null`, `orth`, `vecnorm`, `nchoosek`, `factor`, `cumtrapz`, `rot90`,
  `permute`/`ipermute`; complex `[m, k] = max/min(v)`; economy-size pivoted QR.
* String helpers: `dec2hex`, `bin2dec`, `hex2dec`, `isdigit`, `isletter`, `isupper`,
  `islower`, `isalnum`, `ispunct`, `ostrsplit`, `substr`, `rindex`, `postpad`,
  `prepad`; `upper`/`lower` of cell arrays; `strsplit` merges runs of delimiters.
* More plotting functions are no-ops.
* `ftell` and `fseek`; `weekday`; `[V, D] = eigs(...)` for small problems; `regexp`
  `'tokens'` with `'once'` and named groups; `expm` of complex matrices; `[V, D] = eig`
  of a complex matrix as LAPACK's `zgeev`.
* `gmres` without preconditioners, of dense and sparse matrices, as Octave 6's
  `gmres.m` (all five outputs, and its messages when called with one); `v \ w` of
  a column `v` as least squares.
* `ellipke` and `ellipj`, `givens` and `planerot`, `invhilb`, `vecnorm(X, p, dim)`;
  `optimset` with `TolX`, `TolFun`, `MaxIter`, `MaxFunEvals`, used by `fminbnd`;
  `quad('expr', ...)` of an expression string; `t = tic` and `toc(t)`; `[u, i, j] =
  unique` of a matrix; `m(k)` of a character matrix.
* `rand`, `randn` and `randi` produce Octave's numbers: its Mersenne twister seeded by
  `rand('state', s)`, `randn('state', s)` or `rng(s)` (Octave 7+), `randu53`, the
  Ziggurat of `randmtzig`, and Octave 6's `randi.m`.
* `ode45` and `ode23` of complex values; `[x, fval, info] = fsolve(...)`; `[q, ier] =
  quad(...)`; `p.function` of `p = functions(h)`.
* Sparse matrices shown as Octave shows them (by name or `disp`); `sum` of a sparse
  matrix is sparse; a sparse nonsymmetric tridiagonal system is solved as LAPACK's
  `dgtsv`, as Octave does.
* `convhulln` of points in the plane and in space; `gallery('wathen', ...)`; `v =
  eval(text)` of an expression of numbers; `[breaks, coefs, pieces, order] =
  unmkpp(spline(x, y))`; `norm(z, p)` of a complex vector; `get` of a graphics object
  is `[]` (as the reference runs' stand-in); `syms` is undefined, as in an Octave
  without the symbolic package.

Agreement with Octave

* `sin` and `cos` as Octave's MinGW library computes them (the x87 instructions, which
  reduce the argument with a 66-bit pi): `cos(pi/2)` is 6.12303e-17. `x^k` for an
  integer `k` as `std::pow(double, int)` (squares and products from the low bits).
  `a * (b * c)` keeps its parentheses.
* Arithmetic of ranges as Octave 6 does it: `r*x`, `r + x`, `x - r` and `-r` of a range
  `r` and a scalar stay ranges, whose elements are computed from the changed first element
  and increment (`(1:n)*0.1` is not `0.1` times each element in the last digit), also for
  variables that hold ranges; a function's arguments are treated as matrices.
* Strings compared with `==` character by character; `&&` and `||` evaluate their right
  side only when needed (where it reads an array), and `&` and `|` short-circuit in
  `if` and `while` conditions as in Octave.
* A function that returns before setting an output its caller asked for stops with
  Octave's error; `[V, D] = eig(A)` shows `D` as a diagonal matrix; `zeros(0, 1)` grown
  by a linear index is a row; 3-D arrays made by assigning a page are allocated to fit.
* Calls Octave 6 rejects stop as Octave does: `round(x, n)`, `bitcmp(x, 'uint8')`,
  `csvread(file, r)`, `quad` with extra arguments, `gallery('house')` with three
  outputs; `sol = ode45(...)` is a placeholder (only `deval`, which Octave 6 lacks,
  uses it).

* Reductions of a matrix (`sum`, `max`, `mean`, `cumsum`, `sort`, `diff`, ...) work along
  its first dimension that is not 1; a vector and a matrix broadcast by their shapes at
  run time; a variable that is a row in one place and a column in another is a matrix
  of one row or column.
* A product accumulated from an integer start is a double (no 32-bit overflow);
  subnormal literals are exact; `[V, D] = eig` uses the symmetric solver only for an
  exactly symmetric matrix.
* OpenBLAS's order of summation for matrix-vector products with two or three rows
  (`ode45` on systems of two equations follows Octave step for step); LAPACK's scaled
  plane rotations (no underflow in `svd` of tiny entries); `fsolve`'s scaled norms.
* Functions of the same name in several added directories are found as the path is at
  the time of the call; `rmpath` of the program's own directory hides its functions.
* `x = []; x.f = ...`; a string option turned into a number by a `switch`; a temporary
  reused for values of different types in a loop.
* Special functions as Octave's MinGW libraries compute them: `gamma` and `gammaln`
  (Cephes), `erf` and `erfc` (fdlibm), `cbrt` and `nthroot`, `asinh`, `acosh`,
  `atanh`, `expm1`, `log1p`, `log2`; `mod` and `rem` as Octave's `lo-mappers.h`;
  `factorial` and `nchoosek` as Octave's m-files; `dot` of matrices by columns.
* `[V, D] = eig(A)` of a nonsymmetric matrix with real eigenvalues as LAPACK's
  `dgeevx` (balancing, Hessenberg form, Schur form and vectors, back-substitution);
  `eigs` of a nonsymmetric matrix whose results are used through their magnitudes;
  triangular solves in OpenBLAS's order; `svd` and `norm` of large or tiny matrices
  (LAPACK's rescaling in `dlarfg`, singular values without vectors).
* `spline` and `interp1(..., 'spline')` as Octave's `spline.m` and `ppval.m`; `interp1`
  gives NA (printed as `NA`) outside the data; linear `interp1` in `ppval`'s form.
* A complex value whose imaginary part is zero becomes real as in Octave (`sqrt` of a
  discriminant whose caller takes `imag` of the result); `ode45` with a real initial
  value and a complex derivative.
* A call of a function Octave lacks stops there, even through a package
  (`netcdf.open`) or with arguments that cannot be translated; anonymous functions in
  `[...]` and `{...}` with a space after their parameters; a function given different
  string literals as a function name by its callers is copied for each one; `x =
  sprintf(..., x)` and a `switch` that recodes an option start new variables.

Numerics

* `sin`, `cos`, `exp`, `log`, `atan2` and real powers `x^y` are computed in x87
  extended precision and rounded to double, as MinGW's library does for Octave 6.2 on
  Windows; `x^-k` is `(1/x)^k`.  These agree with Octave on every one of tens of
  thousands of test arguments, and 29 more programs of the MATLAB collection now give
  output identical to Octave's (844 in all).

Tools

* The runtime is compiled once per compiler and version; it builds with GCC 9, the
  `gfortran` that ships with Octave 6.2 on Windows, whose math library makes results
  agree with Octave's to the last bit.
* A value whose type cannot be determined is a translation error, not a compile error.
* `tools/burkardt_corpus.py` runs the MATLAB collection (`m_src`), compares with a
  newer Octave (`--octave-alt`) where the older lacks a function, and reports
  random output, Octave time-outs and errors separately.

## 0.1.0 (alpha)

First public version: a translator from Octave (and much MATLAB) code to Fortran 2008,
with a runtime module that reproduces Octave's behaviour and output.

Language

* Scripts, functions and function files, subfunctions and nested functions; functions
  are specialized for the types of their arguments (and for literal "option" values
  that select branches).
* Numbers, logicals, characters, complex numbers, structs, 1-D cell arrays (and
  `cell(n)` used through one subscript), 3-D arrays, globals, persistent variables,
  `varargin`/`varargout`, `nargin`/`nargout`, function handles and anonymous
  functions, `feval` and `str2func`.
* Control flow including `do`/`until`, `switch` on numbers and strings, and
  `try`/`catch` of `error(...)` raised in the `try` block.
* Command syntax (`hold on`, `format long`, `f a b`).
* Integer classes round and saturate in conversions and in arithmetic on variables
  that always hold one class.

Library

* Display (`disp`, unterminated statements, `format short/long/short e`), `printf`,
  `sprintf`, `num2str`, `mat2str` as Octave prints them.
* Linear algebra in the operation order of LAPACK and OpenBLAS as Octave calls them:
  LU, Cholesky, least squares and the fallback for matrices singular to machine
  precision, `svd` (`dgesvd`), `eig` (symmetric, nonsymmetric `dgeev`, Hermitian and
  complex), `roots`, `qr`, `pinv`, `expm`, `inv`, `det`, `cond`, `norm`.
* `fzero`, `fminsearch`, `fminbnd` and `fsolve` following Octave's own algorithms;
  `ode45`/`ode23` (with `odeset` and events), `integral`, `quad`, `quadgk`, `interp1`,
  `spline`, `polyfit`, `fft`, special functions (Bessel, gamma, beta, erf, expint, ...), sparse
  matrices (stored full), file input and output, date functions.
* Graphics calls are no-ops, and values computed only to be plotted are skipped.

Tools

* `o2f` command (`pip install .`): translate, compile and run, or compare with Octave.
* `tools/burkardt_corpus.py`: runs John Burkardt's Octave collection as a test suite,
  with saved results and regression comparison; `tools/octave_noplot` keeps Octave
  from drawing during reference runs.
* Tests on Ubuntu and Windows (GitHub Actions).

On John Burkardt's collection (1419 libraries, Octave 6.2): 1353 test drivers
translate and compile; 850 give output identical to Octave's and 79 more stop with the
same error after identical output.  See the README for the limitations.
