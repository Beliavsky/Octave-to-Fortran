% coverage of library functions
A = [4 1 2; 1 3 0; 2 0 5];
R = chol(A);
fprintf('chol residual small: %d\n', norm(R'*R - A) < 1e-12);
[V, D] = eig(A);
fprintf('eig residual small: %d\n', norm(A*V - V*D) < 1e-10);
fprintf('eigenvalues: %s\n', num2str(eig(A)', 6));
s = svd(A);
fprintf('cond = %.6f, rank = %d\n', cond(A), rank(A));
fprintf('norm 1 = %g, inf = %g, fro = %.6f\n', norm(A, 1), norm(A, Inf), norm(A, 'fro'));
K = kron([1 2], [1; 1])
U = triu(A)
L = tril(A, -1)
P = A^3;
fprintf('trace(A^3) = %d\n', trace(P));
c = circshift(1:5, 2)
B = A - mean(A)
x = [3 1 4 1 5 9 2 6];
cm = cummax(x)
q = quantile(x, 0.5)
pr = prctile(x, [25 75])
yi = interp1([1 2 3], [10 20 40], [1.5 2.5])
ls = logspace(0, 2, 3)
[X, Y] = meshgrid(1:3, 1:2)
k = strfind('abcabc', 'bc')
b = dec2bin(10)
fprintf('[%s]\n', blanks(3));
assert(abs(sin(pi)) < 1e-12)
rand('state', 42);
r = randi(6, 1, 1000);
fprintf('randi in range: %d\n', all(r >= 1 & r <= 6));
u = rand(100, 1);
fprintf('rand in (0,1): %d\n', all(u > 0 & u < 1));
fprintf('skewness of symmetric data: %.4f\n', skewness([1 2 3 4 5]));
fprintf('kurtosis: %.4f\n', kurtosis([1 2 3 4 5]));
w = 1:25
fprintf('isrow %d iscolumn %d isvector %d isscalar %d\n', isrow(w), iscolumn(w), isvector(w), isscalar(w));
fprintf('%d! = %d\n', 10, factorial(10));
fprintf('nchoosek(10, 3) = %d\n', nchoosek(10, 3));
fprintf('lcm(4, 6) = %d\n', lcm(4, 6));
h = hypot(3, 4)
ang = rad2deg(atan2(1, 1))
f = fix(-2.5)
rd = round(-2.5)
fl = floor(-2.5)
n1 = nthroot(-27, 3)
t = isprime(1:10)
