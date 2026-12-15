% a matrix of two or three rows times a vector, summed as OpenBLAS's dgemv does
% (columns in pairs, four at a time), as in ode45's stages for a system of two equations
A = [0.1 0.7 0.3 0.9 1.1 0.2 0.4; 0.3 0.5 0.2 0.8 0.6 0.1 0.9];
x = [1/3 2/7 3/11 5/13 7/17 11/19 13/23]';
fprintf('%.17g\n', A * x);
B = [A; 0.2 0.4 0.6 0.8 1.0 1.2 1.4];
fprintf('%.17g\n', B * x);
f = @(t, y) [y(2); 3 * (1 - y(1)^2) * y(2) - y(1)];
[t, y] = ode45(f, [0, 30], [0.05; 0.05]);
fprintf('%d %.15g %.15g\n', numel(t), y(end, 1), y(end, 2));
