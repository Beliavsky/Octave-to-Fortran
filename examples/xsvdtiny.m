% singular values of matrices with tiny (and huge) entries: the plane rotations
% scale as LAPACK's dlartg does, so that squares do not underflow or overflow
x = linspace(0, 1, 12)';
A = 1e-200 * (x - x' + 0.25 * (x * x'));
fprintf('%.10g\n', norm(A) / 1e-200);
s = svd(A); fprintf('%.10g ', s(1:2) / 1e-200); fprintf('\n');
B = 1e200 * (x - x' + 0.25 * (x * x'));
fprintf('%.10g\n', norm(B) / 1e200);
C = [2 + eps * (1:16)' / 16] - 2 * ones(1, 16);
fprintf('%.6g\n', norm(C) / eps);
