% Gaussian elimination with partial pivoting written in Octave
1;
function x = gauss_solve(A, b)
  n = length(b);
  for k = 1:n-1
    [~, p] = max(abs(A(k:n, k)));
    p = p + k - 1;
    if p ~= k
      A([k p], :) = A([p k], :);
      b([k p]) = b([p k]);
    end
    for i = k+1:n
      m = A(i, k) / A(k, k);
      A(i, k:n) = A(i, k:n) - m * A(k, k:n);
      b(i) = b(i) - m * b(k);
    end
  end
  x = zeros(n, 1);
  for i = n:-1:1
    x(i) = (b(i) - A(i, i+1:n) * x(i+1:n)) / A(i, i);
  end
end

A = [2 1 -1; -3 -1 2; -2 1 2];
b = [8; -11; -3];
x = gauss_solve(A, b)
x2 = A \ b;
fprintf('max difference from backslash: %g\n', max(abs(x - x2)) < 1e-12);
H = zeros(4);
for i = 1:4
  for j = 1:4
    H(i, j) = 1 / (i + j - 1);
  end
end
H
fprintf('det(H) = %.6e\n', det(H));
Hi = inv(H);
fprintf('norm(H*inv(H) - I) small: %d\n', norm(H*Hi - eye(4)) < 1e-8);
