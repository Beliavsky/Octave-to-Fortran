% fsolve's norms are Octave's (scaled): no underflow when the residual falls below 1e-162, so the iteration ends where Octave's does
1;
function fx = f3(x)
  fx = x .* exp(-x);
end
x = fsolve(@f3, -1);
fprintf('%.17g %g\n', x, f3(x));
x = fsolve(@f3, -0.5);
fprintf('%.17g %g\n', x, f3(x));
