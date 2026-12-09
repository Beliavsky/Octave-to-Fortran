% Newton's method for a scalar equation and for a 2x2 system
f = @(x) x^3 - 2*x - 5;
df = @(x) 3*x^2 - 2;
x = 2;
for iter = 1:20
  dx = f(x) / df(x);
  x = x - dx;
  if abs(dx) < 1e-12
    break
  end
end
fprintf('root %.12f after %d iterations\n', x, iter);

% system: x^2 + y^2 = 4, x*y = 1
F = @(v) [v(1)^2 + v(2)^2 - 4; v(1)*v(2) - 1];
J = @(v) [2*v(1), 2*v(2); v(2), v(1)];
v = [2; 0.5];
for k = 1:50
  step = J(v) \ F(v);
  v = v - step;
  if norm(step) < 1e-12, break; end
end
fprintf('solution (%.10f, %.10f) in %d steps\n', v(1), v(2), k);
fprintf('residual is small: %d\n', norm(F(v)) < 1e-10);
