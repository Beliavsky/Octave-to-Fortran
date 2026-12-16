% inline('expr', 'x', ...) as an anonymous function; if true ... else ... end keeps
% the branch taken
g = inline('x.^2 + y', 'x', 'y');
disp(g(2, 5))
disp(feval(g, 3, 1))
if true
  f = @(t) t + 1;
else
  f = @(t) t - 1;
end
disp(f(1))
if 0
  disp('never')
end
