1;  % script file with functions
function r = sq(x)
  r = x.^2;
end
function [s, p] = sum_prod(v)
  s = sum(v);
  p = prod(v);
end
function f = fact(n)
  if n <= 1
    f = 1;
  else
    f = n * fact(n - 1);
  end
end
function r = bisect(f, a, b, tol)
  if nargin < 4
    tol = 1e-10;
  end
  while b - a > tol
    m = (a + b) / 2;
    if f(a) * f(m) <= 0
      b = m;
    else
      a = m;
    end
  end
  r = (a + b) / 2;
end

disp(sq(3))
disp(sq([1 2 3]))
[s, p] = sum_prod([1 2 3 4]);
fprintf('sum = %d, product = %d\n', s, p);
fprintf('5! = %d\n', fact(5));
g = @(x) x.^2 - 2;
root = bisect(g, 0, 2);
fprintf('sqrt(2) by bisection: %.8f\n', root);
c = 3;
h = @(x) cos(x) - c*x;
fprintf('fzero: %.6f\n', fzero(h, 0.5));
fprintf('integral of exp on [0,1]: %.10f\n', integral(@exp, 0, 1));
x = [];
for k = 1:5
  x(end+1) = k^2;
end
disp(x)
y = x(x > 5)
x(x > 10) = 0
idx = find(x == 0)
z = x(end:-1:1)
names = 'abc';
fprintf('%s has %d chars\n', names, length(names));
