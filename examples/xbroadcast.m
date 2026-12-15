% a vector and a matrix in + - .* ./ broadcast by their shapes at run time;
% v(1, :) of a row vector (v(:, 1) of a column) is the vector itself
function xbroadcast()
  M = magic(4);
  y = [1; 2; 3; 4];
  x = 1:4;
  disp(M - y); disp(M .* x); disp(x ./ M(1:2, :)); disp(y + M(:, 1:3));
  disp(size(f([1 2 3]))); disp(size(f([1 2 3; 4 5 6])));
  g([1 2 3]);
end
function r = f(x)
  x = x(:)';
  r = x(1, :);
end
function g(x)
  y = x(:)';
  r = y(1, :);
  c = x(:);
  s = c(:, 1);
  disp(size(r)); disp(size(s));
end
