# Changelog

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
