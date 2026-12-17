% pairwise distances by permute/bsxfun (no 3-D array); mat2cell blocks read as X{i};
% x(i) = [] of matrices (a row stays a row, else a column) and of logical matrices;
% a logical matrix as a subscript; a [] argument grown by recursion; a try whose call
% is undefined runs its catch; results copied back only after their part is assigned
function xpartsdelete()
  X = [0.1 0.2; 1.3 -0.7; 2.5 0.4];
  D = bsxfun(@minus, permute(X, [1 3 2]), permute(X, [3 1 2]));
  D = sqrt(sum(D.^2, 3));
  disp(D)
  disp(blocks(reshape(1:14, 7, 2), [3 4]))
  idx = 3 * ones(1, 4);
  idx(4) = [];
  disp(idx)
  A = magic(4);
  A([2 5]) = [];
  disp(A')
  c = magic(4) > 8;
  c(2, :) = [];
  c(:, [1 3]) = [];
  disp(c)
  M = magic(4);
  K = M(:, 2) * [1 1];
  disp(M(K(:, 1) > 6, :))
  [r, B] = grow(3, []);
  disp(r); disp(B)
  try
    Y = nosuchfunction_xyz(X);
    disp('not reached')
  catch
    disp('caught')
  end
  disp(pick([1 2; 3 4; 5 6], 2))
  disp(pick([1 2; 3 4; 5 6], 3))
end
function s = blocks(X, idx)
  X = mat2cell(X, idx, 2);
  s = 0;
  for i = 1:numel(X)
    B = X{i};
    s = s + sum(B(:)) * i;
  end
end
function [r, B] = grow(n, B)
  if size(B, 1) == 3 || n == 0
    r = size(B, 1);
    return
  end
  B = [[n, n + 1]; B];
  [r, B] = grow(n - 1, B);
end
function Xb = pick(X, mode)
  if mode == 1
    Xb = X;
    return
  end
  if mode == 2
    Xb = X(1:2, :);
    Xb = Xb(Xb(:, 1) > 1, :);
    return
  end
  Xb = sum(X(:));
  Xb = [Xb, Xb];
end
