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

Agreement with Octave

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

Tools

* The runtime is compiled once per compiler and version; it builds with GCC 9, the
  `gfortran` that ships with Octave 6.2 on Windows, whose math library makes results
  agree with Octave's to the last bit.
* A value whose type cannot be determined is a translation error, not a compile error.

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
