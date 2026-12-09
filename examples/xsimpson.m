% composite Simpson's rule and the trapezoid rule
1;
function s = simpson(f, a, b, n)
  h = (b - a) / n;
  x = a:h:b;
  y = f(x);
  s = h/3 * (y(1) + 4*sum(y(2:2:end-1)) + 2*sum(y(3:2:end-2)) + y(end));
end
f = @(x) exp(-x.^2);
for n = [4 8 16 32]
  fprintf('n = %2d  simpson = %.12f\n', n, simpson(f, 0, 1, n));
end
x = linspace(0, pi, 101);
fprintf('trapz sin on [0,pi] = %.8f\n', trapz(x, sin(x)));
fprintf('integral = %.12f\n', integral(f, 0, 1));
