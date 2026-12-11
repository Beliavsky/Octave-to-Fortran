% more features found by translating John Burkardt's Octave codes
1;
function dy = oscillator(t, y)
  dy = [y(2); -y(1)];
end
function r = newton(f_string, fp_string, x)
  % formulas built at run time
  f = str2func(['@(x)', f_string]);
  fp = str2func(['@(x)', fp_string]);
  for it = 1:20
    x = x - f(x) / fp(x);
  end
  r = x;
end
function s = day_name(w)
  names = [ 'Sunday   '; 'Monday   '; 'Tuesday  ' ];
  s = strtrim(names(w,:));
end
function [n, x] = rule()
  n = 2;
  x = [-1 1] / sqrt(3);
end
function q = quadrature(rule_handle, f)
  % a handle to a function with several outputs
  [n, x] = rule_handle();
  q = sum(f(x));
end

% ODE solver
[t, y] = ode45(@oscillator, [0, pi], [0; 1]);
fprintf('%d %.3f %.3f\n', size(y, 2), y(end, 1), y(end, 2));
% formulas
fprintf('%.10f\n', newton('cos(x)-x', '-sin(x)-1.0', 0.5));
% character matrices
fprintf('%s\n', day_name(2));
m = ['abc'; 'def'];
disp(size(m))
% histograms and sorting
[nb, xb] = hist([1 2 2 3 3 3 4 4 4 4], 4)
B = sortrows([3 1; 1 2; 3 0], [1 -2])
[u, i, j] = unique([3 1 3 2])
[r, c] = find([0 1; 2 0])
% sparse matrices are stored as full ones
S = full(sparse([1 2 2], [1 3 3], [5 1 1], 3, 3))
% strings
[tok, rest] = strtok('  alpha beta')
[v, count] = sscanf('12 34 56', '%d');
fprintf('%d %d\n', v(3), count);
b = strncmp('hello', 'help', 3)
% trigonometry in degrees, reciprocal functions and bits
fprintf('%g %g %g\n', sind(30), cosd(90), sec(0));
% factorizations
[L, U, P] = lu([4 3; 6 3]);
disp(L * U - P * [4 3; 6 3])
[Q, R] = qr([3 1; 4 2]);
fprintf('%.4f\n', abs(R(1, 1)));
q = quadrature(@rule, @(x) x.^2)
