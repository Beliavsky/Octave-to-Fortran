% optimization and root finding with function handles
x = fminsearch(@rosenbrock, [-1.2, 1]);
fprintf('fminsearch: (%.4f, %.4f)\n', x(1), x(2));
a = 2;
q = @(t) (t - a).^2 + 1;
[tmin, fmin] = fminbnd(q, 0, 5);
fprintf('fminbnd: t = %.6f, f = %.6f\n', tmin, fmin);
r = find_root(@(x) x.^2 - a, 1);
fprintf('sqrt(%d) = %.10f\n', a, r);
sq = arrayfun(@(k) k^2 + a, 1:5)
