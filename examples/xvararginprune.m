% a function with varargin whose branches on nargin are decided per call (result a
% cell array in one call, a matrix in another); arrayfun with UniformOutput false;
% cell2mat of a row of columns and of a column of rows
function xvararginprune()
  P = uaf(@(j) j:3, (0:2));
  disp(P{2})
  X = uaf(@(k) [k; 2*k], (1:3), 1);
  disp(X)
  d = {[1 2 3]; [4 5 6]};
  disp(cell2mat(d))
  e = arrayfun(@(k) [k, k^2], (1:3)', 'UniformOutput', false);
  disp(cell2mat(e))
end
function result = uaf ( arg, dex, varargin )
  result = arrayfun(arg, dex, 'UniformOutput', false);
  if nargin > 2
    result = cell2mat(result);
  end
end
